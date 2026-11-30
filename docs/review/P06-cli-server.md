# Independent review — P06 (CLI e server)

**Latest re-check (2026-11-30, HEAD `bdccd43`, fixes `aa1d625` / `755021e`): PASS.**
B1–B4 and N1/N2 are resolved within the documented P06 scope. A continuously
trickling body now receives 408 at the total deadline, including on the
public health path, with no session side effect. Full suite: **720 passed,
3 platform skips**. See the final re-check below; earlier FAIL verdicts and
probes are historical. ADR-0008 remains Proposed pending human sign-off.

| Field | Value |
|---|---|
| Reviewer | Codex, independent reviewer; authored none of the implementation |
| Step / checkpoint | P06 / CP06 |
| Branch | `p06-cli-server` |
| Reviewed HEAD | `eb512509149aa2a3a8c82e3c21d184e120d907fb` |
| Implementation | `68b63c3`; tests `1107ce0`; evidence `bf13457` / `eb51250` |
| Base main | `6d8d1bb` (P05 approved and merged) |
| Date | 2026-11-30 |

## Original verdict (see latest re-check below)

- [ ] PASS
- [x] **FAIL — B1–B4 require rework and independent re-check**
- [ ] WAITING_INDEPENDENT_REVIEW (re-check)

The submitted suite and exact-HEAD CI pass. Independent probes expose a
shared-worker request race that can return another request's scores with
HTTP 200, non-atomic session snapshots, body reads before authentication /
size rejection without a read deadline, and missing diagnostic labels in
REST inference results. These are P06 server integration issues; passing
the sequential endpoint tests does not establish concurrent correctness.

No implementation change, ADR acceptance, P06 approval or merge was made.
P06 remains WAITING_INDEPENDENT_REVIEW; ADR-0008 remains Proposed.

## Independently repeated evidence

- [x] Read AGENTS.md, PRD §2/§3/§4 P06, relevant accepted ADR-0005/0006/0007
  contracts and proposed ADR-0008, backlog, P06 step/report, implementation
  and added tests. Verified P04/P05 are merged into the base.
- [x] Scope checked: 21 changed paths, confined to runtime CLI/server/bench,
  tests, README, ignore rule and P06 documentation. No dependency change,
  engine change or implementation in the deferred lab/bench/arena packages.
- [x] Repeated checks in the existing exact-pinned Linux Python 3.12.14 venv:

  | Command / check | Result |
  |---|---|
  | `.venv/bin/python -m pytest` | **695 passed, 3 skipped in 91.82s** |
  | `.venv/bin/python -m ruff check .` | All checks passed! |
  | `.venv/bin/python -m ruff format --check .` | 86 files already formatted |
  | `.venv/bin/python -m mypy` | Success: no issues found in 86 source files |
  | `.venv/bin/python -m pip check` | No broken requirements found |
  | `git diff --check origin/main...HEAD` | Clean |
  | Report source SHA-256 identities | **15/15 match** committed files |

  Linux skips are the two inherited non-Linux strict-rejection cases and
  P06's non-Linux strict-bench rejection case. Strict isolation and the
  actual ONNX worker do execute here. The implementer's suite totals are
  reproducible; the report's Windows description of the skip reasons is
  confusing, but it does not change the observed Linux result.
- [x] Exact-HEAD CI verified via the GitHub Actions API:
  [run 46423995555](https://github.com/pietropassantini/asso-ai/actions/runs/46423995555),
  SHA `eb512509149aa2a3a8c82e3c21d184e120d907fb`, success. Quality Python
  3.12, Quality Python 3.14, Secret scan and Dependency inventory succeeded;
  every inspected job step succeeded. This is newer than the report's
  green evidence run `46423536522` on `bf13457`.
- [x] Independently re-scanned **132 tracked files** for private-key headers,
  GitHub/AWS/OpenAI/Slack credential patterns and credential-bearing HTTP
  URLs: no matches. Inspected added auth/configuration/test literals.
  This bounded pattern scan is not a local gitleaks execution; the full
  gitleaks job is the separately verified green exact-HEAD CI check.
- [x] Ran independent local-only probes below. No external socket connection
  was used; only loopback HTTP and the inherited P05 isolated worker.

## CP06 assessment

| Requirement | Assessment |
|---|---|
| CLI `play` / `match` / `bench` / `serve` | Implemented; submitted end-to-end tests pass. Embedded bench uses no HTTP. |
| REST inference, authentication and quotas | Sequential positive/negative paths pass; concurrent scoring and HTTP preflight are blocked by B1/B3. |
| Session reset and separation | Sequential deterministic reset/private observations pass; atomic snapshots under concurrent mutation fail B2. |
| Metrics | Numbers-only shape implemented; returned error responses are undercounted (N1). |
| Documented errors and isolation mode | Stable ordinary error envelope works; early rejection and diagnostic visibility require B3/B4. |
| Scope / governance | Scope contained; human sign-off on ADR-0008 still required after technical PASS. |

## Blocking findings

### B1 — P1: concurrent inference can exchange scores between requests or kill the shared worker

Locations: `src/asso/runtime/server_inference.py:99` (especially the shared
`self._scorer` at lines 121–126), `src/asso/runtime/server.py:257`;
inherited transport `src/asso/runtime/worker.py:293` / `:348`.

`ThreadingHTTPServer` calls one `InferenceService` concurrently. Every call
uses the same `IsolatedScorer` pipe without an exchange lock or request/reply
correlation. `score()` sends a frame and immediately receives the next
frame, so concurrent readers may consume another request's reply or corrupt
the framing. The P05 transport was used sequentially; P06 introduces this
unsynchronized shared access.

**Independent evidence:** an uninstrumented eight-request loopback run
returned five 200s and three 502s (`bad message length`, `Bad file descriptor`,
`malformed worker message header`); the following sequential request also
returned 502 because the worker was dead. Another run passed all eight,
consistent with a scheduling race.

More decisively, a controlled scheduling probe on a **strict, certified
worker** delays only A's receive until B has consumed a reply. It never
modifies a request, response, model or score. Two distinct valid first-move
observations (seeds 2 and 3, ten candidates each) are compared with their
serialized reference results:

```
certified: true
HTTP statuses: [200, 200]
A scores equal own reference: false
A scores equal B reference: true
B scores equal own reference: false
B scores equal A reference: true
A action: expected 8C:-, received 5S:-
B action: expected 2D:-, received 5C:-
```

This is a silent incorrect decision, not just a load-related timeout. The
score vector is associated with the wrong observation even though shape
checks pass and the chosen id remains legal for the receiving observation.

**Required correction:** serialize each complete worker exchange (including
send, receive and lifecycle operations), or give each concurrent operation
its own owned worker / correctly correlated transport. Preserve the P05
fail-closed deadlines. Add concurrent real-HTTP tests against distinct
observations with same and different candidate counts, exact comparison to
serialized scores/actions, and a healthy sequential follow-up. Include a
deterministic interleaving regression so success does not depend on luck.

### B2 — P2: session GET combines fields from different game states

Locations: `src/asso/runtime/server_store.py:105` and
`src/asso/runtime/server.py:204` (also create response at `:194`).

`SessionStore.get` releases its lock and returns a mutable `GameSession`.
`App._get_session` then calls `info()` and `observation()` outside the lock.
A concurrent `/decision` or `/reset` can run between those calls or while
an observation is being assembled. The lock protects writes but not the
complete snapshot returned to a client.

**Independent deterministic evidence:** invoke the actual `App.handle` routes
on controlled threads; pause GET after its actual `info()` result has been
computed, submit one legal decision, then resume GET. Both calls
return 200. The GET response reports **decisions=0, moves_played=0**, but its
observation reports **move_number=5** (the fresh response after the decision
reports decisions=1 and move_number=5). The initial observation was at move
1. The response cannot describe any single session state. The probe only
controls scheduling, and does not alter session data.

**Required correction:** build a complete immutable/detached snapshot
(info plus observation) while holding the same session/store lock used for
mutation. Do not expose the live mutable session for response rendering.
Apply the same ownership rule to create/get/reset/decision responses; test
concurrent GET/decision and GET/reset for coherent counters, legal actions,
history and observation. A completed GET may legitimately reflect either
side of a mutation, but never a mixture.

### B3 — P1: HTTP reads/drains a body before auth or declared-size rejection, with no read deadline

Locations: `src/asso/runtime/server.py:339` and `:380`.

`_Handler._handle` calls `_read_body` before `App.handle` can authenticate or
check the declared body size. `_read_body` blocks on `rfile.read(length)`;
for an oversized declaration it first drains up to 8 MiB. Neither the
connection nor that read/drain has a timeout. Bounding the byte count does
not bound how long a handler waits when those bytes never arrive.

**Independent bounded evidence:** on a loopback server with a 64-byte cap,
send only the complete HTTP headers, keep the connection open, then wait
400 ms. A request with **no token and Content-Length 32** receives no 401;
an authenticated request with **Content-Length 65** receives no 413. Both
remain blocked in the body read until the probe closes the socket. Source
inspection confirms no later deadline is configured. Only two local sockets
were used; no resource-exhaustion stress was performed.

Unauthenticated connections can therefore retain handler threads before
any auth or application quota applies, and a request already known to
exceed its declared-size quota does not get the documented early rejection.
The worker's inference deadline does not cover HTTP body reads.

**Required correction:** authenticate and validate framing / declared length
before consuming or draining a body; reject known invalid/oversized requests
without waiting indefinitely for their advertised payload. Give accepted
body reads a finite documented deadline and return a stable error on
incomplete/expired reads. Add raw-socket tests that withhold a body and
assert bounded early 401/413 and bounded incomplete-body handling. This is
HTTP ingress handling, not a request for the deferred P11 scheduler.

### B4 — P2: REST inference hides diagnostic/non-certified mode

Locations: `src/asso/runtime/server.py:266`,
`src/asso/runtime/server_inference.py:77` / `:131`;
related CLI rendering `src/asso/runtime/cli.py:187`.

`InferenceService.meta()` exposes `certified` and `isolation_mode`, but the
HTTP response never uses it. Under `--diagnostic`, a successful `/score`
response contains only `count` and `decisions`, each decision containing
`action_id/index/legal_actions/scores`. REST clients cannot distinguish
strict results from diagnostic results. Health and metrics do not expose
this mode either; the operator's startup banner is not visible to clients.

**Independent evidence:** actual diagnostic inference returns 200 with
exactly those response keys while `inference.certified` is false and
`inference.meta()['isolation_mode']` is `diagnostic`. ADR-0007's accepted
scope and ADR-0008 explicitly require diagnostic results to be visibly
labelled and never certified. Additionally, text-mode `match` drops the
isolation object that its JSON report already contains.

**Required correction:** include explicit, accurately derived isolation mode
and certification status in the REST inference result (or documented
response metadata always delivered with that result), without exposing
secrets or unnecessary local paths. Label diagnostic model use in text-mode
`match` too. Test actual strict and explicit diagnostic runs, checking both
positive and negative certification labels on the client-visible output.

## Non-blocking notes

### N1 — returned 405/503 errors are absent from error metrics; counters are unsynchronized

`App.handle` records errors only in exception branches. Routing returns
405 and no-model 503 normally, so neither increments `errors_by_code`.
Independent probe: authenticated PUT `/v1/metrics` -> 405, then POST `/score`
with no model -> 503; the following metrics response has
`errors_by_code={}`. Count all error responses consistently once. Also make
registry updates/snapshots safe under concurrent handlers; current compound
counter updates and dictionary iteration have no lock.

### N2 — reported nearest-rank percentiles use the next order statistic

`runtime/benchmark.py:33` calls itself nearest-rank but uses index
`int(p * n)`, rather than the zero-based `ceil(p*n)-1` (clamped at zero).
For `[1,2]`, p50 is reported as 2 instead of 1; for `1..20`, p95 is 20
instead of 19. `LatencyWindow.stats` repeats the same formula. Define one
consistent quantile convention and test exact-rank boundary examples.
Timings remain descriptive and do not establish model strength.

## Required re-check / merge gate

- [ ] B1 shared-worker concurrent exchange corrected and independently verified.
- [ ] B2 coherent session snapshots under concurrent mutation verified.
- [ ] B3 header preflight and bounded body handling verified with raw sockets.
- [ ] B4 diagnostic/strict labels visible to clients and correctly tested.
- [ ] N1/N2 addressed or explicitly dispositioned.
- [ ] Independent review PASS on the revised implementation SHA.
- [ ] Human sign-off on ADR-0008 contracts/defaults/scope.
- [ ] P06 APPROVED, then merge only after the gates above.

## Re-check — rework `15d7b7c`, submitted HEAD `5b2df4a` (2026-11-30)

| Field | Value |
|---|---|
| Reviewer | Codex, independent reviewer; no implementation changes authored |
| Submitted HEAD | `5b2df4a8294a999bf8093a46390e2758d947564c` |
| Code / regressions | `15d7b7c` / `7a2fdaa` |
| Verdict | **FAIL — B3 remains open for total elapsed body time** |

### Repeated checks

| Check (Linux, Python 3.12.14, pinned tools) | Result |
|---|---|
| `.venv/bin/python -m pytest` | **712 passed, 3 skipped in 115.19s** |
| `.venv/bin/python -m ruff check .` | All checks passed! |
| `.venv/bin/python -m ruff format --check .` | 88 files already formatted |
| `.venv/bin/python -m mypy` | Success: no issues found in 88 source files |
| `.venv/bin/python -m pip check` | No broken requirements found |
| `git diff --check 31c9dab..HEAD` | Clean |
| Report source SHA-256 identities | **19/19 match** |
| Independent credential-pattern re-scan | **135 tracked files, no matches** (same bounded patterns as original review) |

All 17 changed paths since the first independent review were inspected.
No dependency changes or implementation changes outside P06's runtime scope.
The three skips are the same non-Linux strict-rejection cases as the first
Linux review; the new strict REST test executes here.

Exact-HEAD CI was independently verified:
[run 46444664616](https://github.com/pietropassantini/asso-ai/actions/runs/46444664616),
SHA `5b2df4a8294a999bf8093a46390e2758d947564c`, success. Quality Python
3.12/3.14, Secret scan and Dependency inventory succeeded, with no failed
or skipped inspected steps. The report still says the operator must push
and obtain rework CI; the fetched branch and this run supersede that stale
note. There is no outstanding push/CI blocker on the submitted revision.

### Findings disposition

| Finding | Re-check result |
|---|---|
| B1 — shared-worker race | **Resolved.** One RLock guards the complete exchange and lifecycle operations. Independent strict and diagnostic real-HTTP runs each completed 12 concurrent requests across candidate counts `[10,9,10]`; every score vector/action exactly matched its own serialized reference, and the sequential follow-up stayed healthy. Deterministic serialization regression also passes. |
| B2 — mixed session snapshots | **Resolved.** Store create/get/reset/decide build detached snapshots under the same mutation lock. An independently paused GET now blocks the writer; it returns counters/move `[0,0,1]`, then the decision returns `[1,4,5]`. No mutable session reaches response rendering. |
| B3 — ingress handling | **Partially resolved, still blocking.** Headers-only unauthenticated request returns 401 in 3 ms; authenticated oversized declaration returns 413 in 1 ms; a completely silent accepted body returns 408 in 151 ms with a 150 ms setting. A trickling body still exceeds that setting and is executed successfully. |
| B4 — client-visible isolation | **Resolved.** Actual strict/diagnostic REST results carry the matching `isolation` mode and certification flag. Health/metrics and diagnostic text-mode match coverage also pass. |
| N1 — metrics | **Resolved.** Central counting covers returned 405/503 plus preflight errors once; registry/windows use locks. Concurrent exact-count regressions pass. |
| N2 — quantiles | **Resolved.** Shared nearest-rank helper used by bench/windows; boundary regressions pass. |

The previous fixed-order B1/B2 reproduction scripts intentionally require
the unsafe interleaving, so running them unchanged against the lock fix would
only deadlock/time out the probe. The independent re-check instead uses
concurrent exact reference comparisons and an event-controlled snapshot
probe that asserts the writer waits until snapshot release. No code or
transport bytes are changed to obtain the passing results.

### Remaining B3 — P1: a socket inactivity timeout is not the advertised body deadline

Location: `src/asso/runtime/server.py:399`, especially lines 410–414.

`_read_body` sets `socket.settimeout(body_timeout_s)` once and calls the
buffered `rfile.read(...)`. That timeout limits an underlying socket read
when **no bytes arrive**. Buffered reads can make repeated successful socket
reads as bytes trickle in, resetting the inactivity wait; neither the inner
buffered read nor the outer loop checks a monotonic total deadline.

The revised ADR says an accepted body that does not arrive within
`body_timeout_s` yields 408; the CLI calls the option a deadline. The actual
behavior does not enforce that contract:

```
Configured body_timeout_s: 0.150 s
Authenticated POST /v1/sessions, valid 31-byte JSON, one byte every 0.040 s:
  observed elapsed: 1.247 s
  HTTP status: 201
  session created: true
Unauthenticated GET /health, declared 12-byte body, one byte every 0.040 s:
  observed elapsed: 0.482 s
  HTTP status: 200
```

Both sends complete successfully well after the promised deadline. The
public health path also accepts bodies before responding, so the residual
thread-retention path is reachable without a token. These are two bounded
loopback probes, not a resource-exhaustion test. Header-read hardening is
explicitly deferred by the implementer and is not a new finding here.

**Required correction:** enforce one monotonic deadline across the entire
accepted body read, including progress/partial reads. Ensure buffered reads
cannot internally reset it; use an appropriate bounded single-read loop or
an equivalent watchdog, then return 408 and close the connection before
routing an expired request. Keep the working auth/declared-size preflight.
Reject invalid/non-finite deadline configuration as part of keeping the
configured bound meaningful. Add a raw-socket regression that continuously
sends bytes faster than the idle timeout but takes longer than the total
budget; assert 408 within a bounded tolerance and no session/decision side
effect. Cover the public health-body path by rejecting/ignoring such bodies
or enforcing the same bound. Re-run the suite and independent re-check.

### Current merge gate

- [x] B1/B2/B4 and N1/N2 corrected and independently verified.
- [x] B3 authentication/declared-size preflight and idle rejection verified.
- [ ] B3 total body deadline enforced despite continuous byte progress.
- [ ] Independent reviewer PASS on the revised implementation SHA.
- [ ] Human sign-off on ADR-0008, including ingress deadline/error contract.
- [ ] P06 APPROVED, followed by merge only after those gates.

No implementation change, ADR acceptance, approval or merge was performed.
P06 remains WAITING_INDEPENDENT_REVIEW; ADR-0008 remains Proposed.

### Independent total-deadline reproduction

Save outside the repository and execute with the dev venv from its root
(`PYTHONPATH=src`). The script starts only a loopback server and keeps the
slow sends bounded to roughly 1.3 s and 0.5 s, closing all resources.

```python
import http.client
import json
import socket
import threading
import time

from asso.runtime.server import build_server

server = build_server(port=0, token="fixture", body_timeout_s=0.15)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
try:
    for method, path, body, auth in [
        ("POST", "/v1/sessions", b'{"seat":1,"opponents":"random"}', True),
        ("GET", "/health", b" " * 12, False),
    ]:
        sock = socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=3)
        try:
            head = f"{method} {path} HTTP/1.1\r\nHost: localhost\r\n"
            head += f"Content-Length: {len(body)}\r\n"
            if auth:
                head += "Authorization: Bearer fixture\r\n"
            started = time.monotonic()
            sock.sendall((head + "\r\n").encode())
            for byte in body:
                sock.sendall(bytes([byte]))
                time.sleep(0.04)
            response = http.client.HTTPResponse(sock)
            response.begin()
            payload = json.loads(response.read())
            print(path, response.status, round(time.monotonic() - started, 3),
                  "session_created", bool(payload.get("session_id")))
        finally:
            sock.close()
finally:
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)
```

## Final re-check — submitted HEAD `bdccd43` (2026-11-30)

| Field | Value |
|---|---|
| Reviewer | Codex, independent reviewer; no implementation changes authored |
| Submitted HEAD | `bdccd434e8dbf98aff636152cc654e7bb3e21cd7` |
| Deadline fix / response-write hardening | `aa1d625` / `755021e` |
| Regressions | `f8a84d0` |
| Verdict | **PASS — B1–B4 and N1/N2 resolved in the reviewed scope** |

### Independently repeated checks

| Check (Linux, Python 3.12.14, pinned tools) | Result |
|---|---|
| `.venv/bin/python -m pytest` | **720 passed, 3 skipped in 101.65s** |
| `.venv/bin/python -m ruff check .` | All checks passed! |
| `.venv/bin/python -m ruff format --check .` | 88 files already formatted |
| `.venv/bin/python -m mypy` | Success: no issues found in 88 source files |
| `.venv/bin/python -m pip check` | No broken requirements found |
| `git diff --check 82def19..HEAD` | Clean |
| Report source SHA-256 identities | **19/19 match** |
| Independent credential-pattern re-scan | **135 tracked files, no matches** (same bounded scan as earlier reviews) |

All eight changed paths since `82def19` were inspected: the body reader,
finite timeout/TTL validation, raw-socket and CLI regressions, and P06
ADR/step/report/backlog. Dependencies are unchanged. The same three expected
Linux platform skips remain; strict REST isolation and inherited P05 worker
containment tests execute. B1/B2/B4/N1/N2 regressions remain green.

### B3 closure

The reader now computes one `time.monotonic()` deadline, recomputes the
remaining budget on every partial delivery and uses `rfile.read1` so a
buffered full-length read cannot hide continuous progress. Expired reads
raise before routing, return `408 request_timeout` and close the connection.
The configured response-write budget is restored on both completed and
expired reads, avoiding the last tiny remaining read timeout during response
serialization. Auth/declared-size preflight remains before body consumption.

Independent raw-socket probes used the same 150 ms setting and one byte
per 40 ms as the failing reproduction. Sending and reading were interleaved
so the early response was captured rather than continuing to write after
the server had already closed the connection:

| Probe | Result |
|---|---|
| Authenticated POST `/v1/sessions`, 31-byte valid JSON | **408 in 0.151 s**, after 4 bytes sent; **zero sessions** |
| Public GET `/health`, declared 12-byte body | **408 in 0.151 s**, after 4 bytes sent; zero sessions |
| Normal complete session body after both timeouts | **201**, healthy operation retained |
| Normal health after both timeouts | **200** |
| Timeout metrics | Exactly **2** `request_timeout` errors |
| Config values NaN, +Inf, -Inf, zero, negative | All **5 rejected** |

The previous behavior accepted the POST after 1.247 s and health after
0.482 s. The new deadline covers both silent and continuously progressing
accepted bodies. Submitted raw-socket regressions also verify the empty
session list and timeout counter; the full suite includes ingress preflight,
concurrent exact score comparisons, atomic snapshots, isolation labels and
quantile/metrics checks. No remaining blocking implementation finding was
identified in this re-check.

### CI evidence

Exact-HEAD [run 46470326194](https://github.com/pietropassantini/asso-ai/actions/runs/46470326194),
SHA `bdccd434e8dbf98aff636152cc654e7bb3e21cd7`, completed **success** on
attempt 2. Quality Python 3.12/3.14 and Dependency inventory succeeded on
the original attempt. Its Secret scan failed before scanning: the job log
records GitHub API rate limiting during account lookup, followed by a
missing-license gate. This was an action infrastructure failure, not a
reported secret finding. The reviewer re-ran failed jobs through GitHub;
the Secret scan retry succeeded and the overall run is now green. No code,
credential, scan configuration or CI requirement was changed to obtain that
result.

The implementation report's pending-push note is stale: this review fetched
the published `bdccd43` and checked its run. Historical FAIL gates and probe
expectations above describe their own revisions; this final gate supersedes
them.

### Final review / merge gate

- [x] B1–B4 and N1/N2 corrected and independently verified.
- [x] Independent technical review PASS on submitted implementation `bdccd43`.
- [ ] Human sign-off on ADR-0008: stdlib server, static deployment bearer,
  in-memory sessions, baseline opponents, quotas and total-body deadline/error
  contract.
- [ ] P06 APPROVED, followed by merge only after the human gate and required CI.

No implementation change, ADR acceptance, P06 approval or merge was
performed by the reviewer. P06 remains WAITING_INDEPENDENT_REVIEW pending
the human gate; ADR-0008 remains Proposed.

## Original reproducible independent probes

Save the following two files outside the repository, in the same directory.
From the repository root run them with the dev venv and
`PYTHONPATH=src:.:/absolute/path/to/probes`. Both scripts have a main guard
because the isolated scorer uses multiprocessing spawn. All HTTP calls are
to loopback, body-wait probes have a 400 ms client deadline, and servers /
workers / sockets / temporary packages are closed. The broad eight-request
probe is scheduling-dependent; the strict two-request scheduling probe
reproduces silent cross-assignment deterministically on this revision.

### `reviewer_p06_probes.py`

```python
from __future__ import annotations
import concurrent.futures
import http.client
import json
import socket
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch
from asso.runtime.server import build_server
from asso.runtime.server_sessions import GameSession
from asso.runtime.validate import smoke_observations
from tests.runtime_support import demo_package

TOKEN='fixture'

def request(server, method, path, payload=None):
    conn=http.client.HTTPConnection('127.0.0.1',server.server_address[1],timeout=8)
    try:
        conn.request(method,path,body=None if payload is None else json.dumps(payload),headers={'Authorization':f'Bearer {TOKEN}','Content-Type':'application/json'})
        response=conn.getresponse()
        return response.status,json.loads(response.read())
    finally: conn.close()

def stop(server):
    server.shutdown();server.server_close()
    if server._app.inference is not None:server._app.inference.close()

def start(**kwargs):
    server=build_server(port=0,token=TOKEN,**kwargs)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    return server

def main():
    with tempfile.TemporaryDirectory(prefix='review-p06-') as tmp:
        package=Path(tmp)/'demo.asso';package.write_bytes(demo_package(2))
        server=start(model=str(package),diagnostic=True)
        try:
            obs=smoke_observations(seed=2,hands=1)[0].to_dict()
            payload={'observations':[obs]}
            status,body=request(server,'POST','/v1/inference/score',payload)
            print('DIAGNOSTIC_REST',json.dumps({'status':status,'top_keys':list(body),'decision_keys':list(body['decisions'][0]),'actual_certified':server._app.inference.certified,'actual_mode':server._app.inference.meta()['isolation_mode']}),flush=True)
            barrier=threading.Barrier(8)
            def score(_):
                barrier.wait(timeout=3)
                return request(server,'POST','/v1/inference/score',payload)
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                results=list(pool.map(score,range(8)))
            followup=request(server,'POST','/v1/inference/score',payload)
            print('CONCURRENT_INFERENCE',json.dumps({'statuses':[r[0] for r in results],'errors':[r[1].get('error') for r in results if r[0]!=200],'followup':followup[0],'followup_error':followup[1].get('error')}),flush=True)
        finally:stop(server)
    server=start(max_body_bytes=64)
    try:
        for name,auth,length in [('unauthenticated',False,32),('oversize_authenticated',True,65)]:
            sock=socket.create_connection(('127.0.0.1',server.server_address[1]),timeout=1)
            sock.settimeout(0.4)
            raw=f'POST /v1/sessions HTTP/1.1\r\nHost: localhost\r\nContent-Length: {length}\r\n'
            if auth:raw+=f'Authorization: Bearer {TOKEN}\r\n'
            sock.sendall((raw+'\r\n').encode())
            try:result=sock.recv(256).decode().splitlines()[0]
            except socket.timeout:result='NO_RESPONSE_WITHIN_400_MS'
            print('BODY_PREFLIGHT',name,result,flush=True)
            sock.close()
        app=server._app
        headers={'authorization':f'Bearer {TOKEN}'}
        status,created=app.handle('POST','/v1/sessions',json.dumps({'seat':1,'seed':3,'opponents':'random'}).encode(),headers)
        assert status==201,created
        sid=created['session_id']
        captured=threading.Event();advance_done=threading.Event()
        original=GameSession.info
        def paused_info(session):
            result=original(session)
            if threading.current_thread().name=='review-get':
                captured.set();assert advance_done.wait(3)
            return result
        result={}
        def get():result['get']=app.handle('GET',f'/v1/sessions/{sid}',b'',headers)
        with patch.object(GameSession,'info',paused_info):
            reader=threading.Thread(target=get,name='review-get');reader.start();assert captured.wait(3)
            changed=app.handle('POST',f'/v1/sessions/{sid}/decision',json.dumps({'action_id':created['observation']['legal_actions'][0]}).encode(),headers)
            advance_done.set();reader.join(3)
        mixed=result['get'][1]
        print('NONATOMIC_SNAPSHOT',json.dumps({'get_status':result['get'][0],'decision_status':changed[0],'get_decisions':mixed['decisions'],'get_moves_played':mixed['moves_played'],'get_observation_move':mixed['observation']['hand']['move_number'],'before_observation_move':created['observation']['hand']['move_number'],'after_decisions':changed[1]['decisions'],'after_observation_move':changed[1]['observation']['hand']['move_number']}),flush=True)
    finally:stop(server)

if __name__=='__main__':main()
```

### `reviewer_p06_interleave.py`

```python
import concurrent.futures
import json
import threading
import tempfile
from pathlib import Path
from reviewer_p06_probes import start,stop,request
from asso.runtime.validate import smoke_observations
from tests.runtime_support import demo_package

class ScheduledConnection:
    """Delay A's receive until B consumed a reply; never alter bytes."""
    def __init__(self,conn):
        self.conn=conn;self.a_sent=threading.Event();self.b_received=threading.Event();self.a_tid=None
    def __getattr__(self,name):return getattr(self.conn,name)
    def send_bytes(self,data):
        if self.a_tid is None:
            self.a_tid=threading.get_ident()
            self.conn.send_bytes(data);self.a_sent.set()
            assert self.b_received.wait(3)
        else:self.conn.send_bytes(data)
    def recv_bytes(self,*args):
        reply=self.conn.recv_bytes(*args)
        if threading.get_ident()!=self.a_tid:self.b_received.set()
        return reply

def main():
    with tempfile.TemporaryDirectory(prefix='review-p06-') as tmp:
        package=Path(tmp)/'demo.asso';package.write_bytes(demo_package(2))
        server=start(model=str(package),diagnostic=False)
        scorer=server._app.inference._scorer
        original=scorer._conn
        try:
            payloads=[{'observations':[smoke_observations(seed=seed,hands=1)[0].to_dict()]} for seed in [2,3]]
            expected=[request(server,'POST','/v1/inference/score',p)[1]['decisions'][0] for p in payloads]
            assert expected[0]['scores']!=expected[1]['scores']
            assert len(expected[0]['scores'])==len(expected[1]['scores'])==10
            proxy=ScheduledConnection(original);scorer._conn=proxy
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                a=pool.submit(request,server,'POST','/v1/inference/score',payloads[0]);assert proxy.a_sent.wait(3)
                b=pool.submit(request,server,'POST','/v1/inference/score',payloads[1])
                got=[a.result(5),b.result(5)]
            print('STRICT_CONTROLLED_INTERLEAVE',json.dumps({'certified':server._app.inference.certified,'statuses':[s for s,_ in got],'A_scores_equal_own':got[0][1]['decisions'][0]['scores']==expected[0]['scores'],'A_scores_equal_B':got[0][1]['decisions'][0]['scores']==expected[1]['scores'],'B_scores_equal_own':got[1][1]['decisions'][0]['scores']==expected[1]['scores'],'B_scores_equal_A':got[1][1]['decisions'][0]['scores']==expected[0]['scores'],'A_action_expected':expected[0]['action_id'],'A_action_received':got[0][1]['decisions'][0]['action_id'],'B_action_expected':expected[1]['action_id'],'B_action_received':got[1][1]['decisions'][0]['action_id']}),flush=True)
        finally:
            scorer._conn=original;stop(server)

if __name__=='__main__':main()
```
