# P06 — CLI e server: evidence report

Status: **APPROVED** — independent final re-check **PASS** on `bdccd43`
(CI `46470326194`), human sign-off 2026-11-30 ("Ok review pass aggiungi
questo e approva ADR 0008"), ADR-0008 **Accepted**. Branch `p06-cli-server`;
dependencies P04 and P05 are APPROVED and merged into `main` (P05 merge
`262c0ba`, ADR-0007 Accepted). The four sign-off clarifications are added to
the ADR: local/didactic deployment with a TLS reverse proxy, inference
lock-wait excluded from the model budget, the precise `certified` meaning,
and `isolation` on successful `/score` responses only. Merged into `main`
as `5aba5e5`; merge CI run `46474094552` success.

## Scope delivered

| Area | Files |
|---|---|
| CLI (`play`, `match`, `bench`, `serve`) | `src/asso/runtime/cli.py` |
| Interactive play + development match | `src/asso/runtime/play.py` |
| Embedded latency bench (no HTTP) | `src/asso/runtime/benchmark.py` |
| Shared nearest-rank quantiles | `src/asso/runtime/quantiles.py` |
| REST server (auth, errors, quotas, sessions, store, inference, metrics) | `src/asso/runtime/server.py`, `server_auth.py`, `server_errors.py`, `server_quota.py`, `server_sessions.py`, `server_store.py`, `server_inference.py`, `server_metrics.py` |
| Runtime errors (`ModelLoadError`, `InvalidObservationError`) | `src/asso/runtime/errors.py` |
| Tests | `tests/test_runtime_server.py` (50), `tests/test_runtime_cli_games.py` (37), `tests/test_runtime_quantiles.py` (3) |
| Contracts / usage | `docs/ADR/0008-cli-and-rest-server.md`, `docs/steps/P06-cli-server.md`, `README.md` |

`pyproject.toml` is unchanged: P06 adds **no dependency** (stdlib
`argparse` / `http.server`); the console script stays
`asso = "asso.runtime.cli:main"`. No code was added to `asso.bench`,
`asso.lab` or `asso.arena` (P10/P11), and no new top-level package was
created (PRD §3 layout, P00 structure test).

## Rework after the independent review FAIL

The independent review (`docs/review/P06-cli-server.md`, reviewed HEAD
`eb51250`, review commit `31c9dab`) confirmed the recorded suite/CI but
reported four blocking findings and two notes. Corrections:

| Finding | Correction | Regression evidence |
|---|---|---|
| **B1** shared worker exchange could swap scores between concurrent requests | `IsolatedScorer` serializes every complete send+receive exchange and lifecycle operation with one re-entrant lock; P05 deadlines and fail-closed behavior unchanged | `test_concurrent_inference_never_mixes_request_scores` (12 concurrent requests, 3 observations with two candidate counts, exact equality to serialized scores + healthy follow-up); `test_worker_exchanges_never_overlap` (deterministic counter: max in-flight exchange = 1) |
| **B2** `GET /sessions/{id}` mixed counters from one state with an observation from another | store `get`/`create`/`reset`/`decide` return one detached snapshot (`GameSession.snapshot()`) built while holding the store lock; mutable sessions never reach response rendering | `test_session_get_is_atomic_under_concurrent_decision` (pausing `info()` blocks the decision; snapshot counters + observation + legal actions coherent); `test_snapshots_stay_coherent_under_concurrency` (3 readers × 10 + 1 decider × 5: history length, move number, counters, legal ids) |
| **B3** body read/drain happened before auth or declared-size rejection, with no deadline | handler parses `Content-Length`, then preflight authenticates and enforces the declared quota **before any read**; accepted bodies are read exactly and under `body_timeout_s`; invalid framing → 400, closed/expired body → `408 request_timeout` | `test_preflight_rejects_before_body_without_waiting` (raw sockets, headers only: 401/413/400 with elapsed < 2 s); `test_incomplete_body_hits_a_finite_deadline` (2/32 bytes: bounded 408) |
| **B4** REST inference hid diagnostic/non-certified mode | `/v1/inference/score`, `/health` and `/v1/metrics` always include `isolation {mode, certified}` derived from the enforced policy; text `match`/`play` print the same label | `test_diagnostic_isolation_is_visible_to_clients`; `test_strict_isolation_is_visible_to_clients` (Linux only); CLI `test_match_text_labels_diagnostic_model` |
| **N1** returned 405/503 absent from error metrics; registry unsynchronized | one error-accounting point for every returned `>=400` response (including preflight rejections); `MetricsRegistry` and `LatencyWindow` guarded by locks | `test_returned_errors_are_counted`; `test_concurrent_errors_are_counted_exactly_once` (10 parallel 401 → exactly 10); `test_metrics_registry_is_thread_safe` (8 × 100 updates exact) |
| **N2** quantiles used the next order statistic | one shared nearest-rank helper (`ceil(p*n)-1`, clamped) used by bench and metrics | `tests/test_runtime_quantiles.py` boundary cases (`[1,2]` p50 = 1; `1..20` p95 = 19); `test_latency_window_uses_nearest_rank` |

The reviewer's B1/B2 probe scripts encode the old broken scheduling (B1
delays A until B consumed a reply; B2 pauses inside a lock-free snapshot).
With serialization and locked snapshots those schedules now **block by
design** instead of producing cross-assigned or mixed results, so the probe
scripts themselves are no longer a meaningful oracle; the deterministic
tests above replace them. A run of the B1 concurrency probe against this
rework produced 8/8 `200` responses, no errors, and a healthy sequential
follow-up (previously 5/8 success with a dead worker), and the B4 probe
showed `top_keys = ["count", "decisions", "isolation"]` with
`actual_mode = diagnostic`, `actual_certified = false`. The B3 probe showed
bounded `401`/`413` responses with headers only.

## Second rework — B3 total body deadline (re-check FAIL)

The re-check (`docs/review/P06-cli-server.md`, review `82def19`, submitted
HEAD `5b2df4a`) closed B1/B2/B4/N1/N2 and kept **B3** open: `settimeout`
bounds only *inactivity*, so a body trickled faster than the idle timeout
extended the handler past the advertised `body_timeout_s` and was executed
(the probe observed `1.247 s` elapsed with a `0.150 s` setting). Fixes:

- `_read_body` now computes **one monotonic deadline**
  (`time.monotonic() + body_timeout_s`), checks the remaining budget on every
  iteration, and uses `BufferedReader.read1` so partial progress cannot reset
  the bound; an expired/closed body raises before routing and yields
  `408 request_timeout` with no session/decision side effect.
- The bound applies to any accepted body, including a body declared on the
  public `GET /health` path.
- `Quotas` rejects non-finite (`nan`/`inf`) or non-positive
  `body_timeout_s`; `serve --body-timeout nan|inf|0` is a usage error.
- The connection is closed immediately after the `408` (as required); a
  client that keeps streaming may see a reset, so the regression probe reads
  concurrently with its trickle.

Regressions added (+8 tests): raw-socket trickle (1 byte/40 ms, 150 ms
deadline → `408`, elapsed < 1.5 s, zero sessions, counter
`request_timeout == 1`); health-body trickle → bounded `408` then a normal
`200`; four finite/positive configuration cases; two CLI configuration cases.

## Commands and outcomes (Windows, Python 3.14.0, dev venv)

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m pip check` | No broken requirements found. |
| `.venv/Scripts/python -m pip freeze --exclude-editable` | exact pins from `pyproject.toml` (numpy 2.5.5, onnx 1.23.2, onnxruntime 1.32.0, protobuf 7.36.2, ml_dtypes 0.7.0, flatbuffers 25.12.19, packaging 26.4, typing_extensions 4.16.0, pytest 9.0.2, ruff 0.15.15, mypy 2.4.1) — unchanged by P06 |
| `.venv/Scripts/python -m pytest` | **720 passed, 4 skipped in 201.92 s** (`PYTEST_EXIT=0`); skips are the two inherited POSIX-only P05 cases, P06's non-Linux strict-bench case and the Linux-only strict REST isolation check |
| `.venv/Scripts/python -m pytest tests/test_runtime_server.py` | **57 passed** |
| `.venv/Scripts/python -m pytest tests/test_runtime_cli_games.py` | **39 passed** |
| `.venv/Scripts/python -m pytest tests/test_runtime_quantiles.py` | **3 passed** |
| `.venv/Scripts/python -m ruff check .` | All checks passed! |
| `.venv/Scripts/python -m ruff format --check .` | 88 files already formatted |
| `.venv/Scripts/python -m mypy` | Success: no issues found in 88 source files |

Suite growth: 625 (P05 baseline on this platform) → 724 collected / 720
passed + 4 platform skips (17 tests added by the first rework, 8 by the
second, 1 for success-only `isolation`).

## CP06 mapping (evidence in the automated tests)

- **End-to-end CLI/REST.** `play`/`match`/`bench` run through
  `asso.runtime.cli:main`; `serve` is started as a real subprocess and probed
  over HTTP (`/health` 200, unauthenticated `/v1/metrics` 401, authenticated
  `/v1/metrics` 200 with quotas). REST tests use `http.client` against a
  threaded server on an ephemeral port; ingress tests use raw sockets.
- **Reset sessioni.** `test_reset_is_deterministic_and_counts_once`: reset
  reproduces a fresh session's observation from the same seed, zeroes client
  decisions, restarts at hand 1, and the metrics registry counts the reset
  exactly once.
- **Nessuna contaminazione tra posti.** `test_observations_never_leak_other_hands`
  (two seats, same seed: private hands disjoint and the other hand's cards
  never appear in the payload; history empty), `test_sessions_are_independent`,
  `test_concurrent_creates_respect_quota`, plus the SDK `AgentLifetimeGuard`
  path. A real end-to-end match completes with `winner` set and
  `moves_played == 40 × hand_count`.
- **Errori documentati.** Stable `{"error": {"code", "message"}}` envelope and
  status table (ADR-0008); tests cover 400, 401, 404, 405, 408, 409, 413,
  422, 429, 502/503, plus CLI exit codes. Returned errors are counted once.
- **Quotas/auth.** Client decisions only count towards `max_decisions`;
  the token is configurable only by `--token`/`ASSO_API_TOKEN`, compared with
  `hmac.compare_digest`, and asserted absent from responses, metrics and the
  startup banner.
- **Inference.** `/v1/inference/score` runs the model only in the P05
  `IsolatedScorer`; tests assert `telemetry_disabled`, decision ids inside the
  legal set, invalid/oversized batches rejected, no model → 503, and the
  isolation label on every result.
- **Determinism.** `play`/`match` produce identical final digests across
  runs; a scripted action list reproduces the agent run that generated it.

## Manual smoke commands (same session)

```bash
.venv/Scripts/python -m asso.runtime.cli play --seat-agent classic --opponents random --seed 3
# PLAYED hand 1 at pos1 (seed 3, 40 moves); hand points team_a 2 - team_b 3
# digest 5282771617f16d73909dad997229613c2937d917aa8cb6c7ba5d6142ccd11273
.venv/Scripts/python -m asso.runtime.cli match --team-a random --team-b classic --seed 1 --target-score 1 --json
# hand_count 1, winner team_b, game_points 1-8; repeat run: identical digests
.venv/Scripts/python -m asso.runtime.cli bench <demo.asso> --observations 8 --repeats 1 --diagnostic --json
# decision_ms p50 1.056, p95 3.204, max 3.204; certified false on Windows (diagnostic)
```

## File hashes (SHA-256 of the submitted sources)

Hashes are SHA-256 of the **committed blobs** (code `68b63c3`/`aa1d625`/`755021e`, tests `1107ce0`/`7a2fdaa`/`f8a84d0`/`6c2d0ae`); the Windows working tree keeps CRLF
line endings, so on-disk hashes differ only by line-ending normalisation.

```
f1c0304c32e501d6d52070b43749ee8dd26229336a1fe67db77d6227267a7498  src/asso/runtime/cli.py
526bbaf43415687962fe9822f3a8d0e22aa71a4b00cd25edb4475e7603153127  src/asso/runtime/play.py
ca6405110c3a5721ac2e09955dc3bda97750b58baaeeea7d6519c49e2a9916a9  src/asso/runtime/benchmark.py
ce1904a4aa612532f3556742f87e056545dc9c5923c6982d1c185232d9af885a  src/asso/runtime/quantiles.py
96a21756830abbe0bde565195abe263d9ef7727ccb784baa16f460c929294b25  src/asso/runtime/server.py
0265b6e0b68594a93af7f8004767fe07d727cdb4e126f435f155e9c337a68021  src/asso/runtime/server_auth.py
c165ba3b7ae62128d5b1bdf7a20bc4df36891144b74ed61c00431c35fd3730ae  src/asso/runtime/server_errors.py
c76d5ff79858a0c9adb2bcf752344d8fc194dcf31731e0178833b8c4903ca206  src/asso/runtime/server_inference.py
f394c96ff1229ccfcc2788efa41ba0ac6ee38234d99987df44e7afd7d83af170  src/asso/runtime/server_metrics.py
5b9c58ca7e329d9dbd908906dfe9314655e1afadcfc083cbe9f60ae4c418d51f  src/asso/runtime/server_quota.py
c41ca1e49cae58297749e6e546d8ef93eecee24203a63c71ff18bf1955357f55  src/asso/runtime/server_sessions.py
4c2cb60c646d555edfe543a00606100843f9f39d76f94d73b4ab2d5c4fb25693  src/asso/runtime/server_store.py
0c92aa0919090bd6780717cea9320cd6f4b46e6401439352ff2e8cab670a2cab  src/asso/runtime/errors.py
69e1e8caccb7f7294d645c905ee3de2229fb0882c5c29c1c3e010da72b1f716b  src/asso/runtime/worker.py
067638c7a5e695721a284f216b3f899141fc871a075793530f141031cc1c00a4  src/asso/runtime/__init__.py
a21d91572e5d75a8f00bd970d04cd565ff1af9eb6301204c76e8eaa0a2ebbb1b  tests/test_runtime_server.py
d097770ec4a1e992bdd68e7efcc78796854bd75a4480c1a8b9f19c4faa1ccffd  tests/test_runtime_cli_games.py
5bc16291ba5cacee601a45a21e38f54048c510800df071aabd3edc2b071f944b  tests/test_runtime_quantiles.py
cf83a6b82696fa4a92f2e67218a5d21d71fb6255621ed816b73d5d749195b673  README.md
```

## Secret scan

No secret was added. `ASSO_API_TOKEN` is read from the environment at runtime
and the value is never printed/logged/returned (asserted in tests). Test
fixtures use clearly fake, low-entropy literals (`fixture`) that grant
nothing. A first pushed revision failed the CI `gitleaks` job with two
`generic-api-key` **false positives** on earlier fake literals
(`p06-fixture-…`); the test commit was rewritten to the low-entropy value and
the branch re-pushed. Local gitleaks 8.28.0 on `6d8d1bb..HEAD` (8 commits,
rework included) reports **no leaks found**.
CI history: the first rework (`15d7b7c`/`7a2fdaa`, HEAD `5b2df4a`) passed
run `46444664616`. The total-body-deadline rework (`aa1d625`/`f8a84d0`/
`755021e`, submitted HEAD `bdccd43`) was published by the operator and its
exact-HEAD CI run `46470326194` is **green**: Quality 3.12/3.14 and
Dependency inventory succeeded on the first attempt; the Secret scan job hit
a GitHub-side rate-limit/account-lookup infrastructure failure before
scanning, and the reviewer's re-run of the failed job succeeded with no
finding (no code, credential or CI change was made). The independent review
verified that run and the report SHA-256 identities (19/19).

## Limits and residual risks (for the reviewer)

- The session store is **in memory and single process**: server restart loses
  sessions; no multi-instance coordination. Persistence/registry/scheduling
  belong to P11.
- The static bearer token identifies a **deployment**, not a user; no OIDC,
  roles or audit trail yet. No TLS/CORS in-process — deploy behind a TLS
  reverse proxy (P13).
- Certified isolation is Linux-only (ADR-0007). This report was produced on
  Windows, so strict-mode facts are exercised only by the Linux CI job; local
  runs are explicitly diagnostic and labelled "NOT CERTIFIED".
- Inference requests to one server are **serialized per model worker** by
  design (B1): concurrency is safe, but throughput is bounded by the
  per-decision cost. A worker pool is a later scaling decision, not P06.
- Snapshots hold the store lock while being rendered (short, in-memory);
  response building is O(history) and never touches untrusted code.
- Opponents in `/v1/sessions` are the P04 baselines only; uploading/selecting
  neural models per seat is Arena scope (P11).
- Bench timings are wall-clock and machine-dependent (not part of any pass
  criterion); `play`/`match` are development runs, not the P10 protocol.
- Quotas are count/size limits plus the body deadline; per-decision time is
  enforced by the P05 worker budget, not by an HTTP-level scheduler.
- Body reads have a finite deadline, but HTTP **header** reading still uses
  the stdlib server defaults (slow-header clients are out of P06 scope; a
  reverse proxy/LB in P13 covers production ingress).

No blocking issue is known to the implementer. The step stops here:
`WAITING_INDEPENDENT_REVIEW`, ADR-0008 Proposed, no merge to `main`.
