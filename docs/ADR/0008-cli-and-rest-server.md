# ADR-0008 — CLI commands and authenticated REST server

Status: Accepted (independent final re-check PASS on `bdccd43` / CI
`46470326194`; human sign-off 2026-11-30: "Ok review pass aggiungi questo e
approva ADR 0008" — deployment scope, inference lock-wait semantics,
`certified` meaning and success-only `isolation` wording below are approved)
Date: 2026-11-30
Step: P06 (CLI e server)

## Context

PRD §2 requires the CLI (`inspect`, `validate`, `play`, `match`, `bench`,
`serve`), REST inference and game sessions with authentication and quotas,
and the embedded benchmark without HTTP. PRD §4 P06 assigns exactly those
commands plus sessions, metrics, auth and quotas; CP06 asks for end-to-end
CLI/REST tests, session reset, no contamination between seats and documented
errors. P05 already ships `inspect`/`validate` (ADR-0007) and the isolated
worker; P04 ships the baseline agents.

Constraints inherited from the project:

- engine is the only authority on state and legal moves; the SDK adapter is
  the only orchestrator; the runtime never substitutes a fallback move;
- untrusted models run only in the P05 `IsolatedScorer`, strict isolation by
  default and Linux-only for certified runs (ADR-0007);
- no unpinned dependencies (AGENTS.md); `main` protected, one branch per step;
- no secrets in the repository or in any output/log.

The PRD mentions FastAPI only for the **Arena** (P11). P06 adds no database,
no browser UI and no public hub.

## Decision

### Dependencies and placement

- **Standard library only.** The CLI uses `argparse`; the server uses
  `http.server.ThreadingHTTPServer` + `http.client` in tests. P06 adds **no**
  third-party dependency, so the exact-pinned closure from ADR-0007 is
  unchanged. FastAPI/uvicorn belongs to the Arena backend (P11), which will
  introduce and pin it then.
- **No new top-level package.** The CLI stays at `asso.runtime.cli` and the
  server at `asso.runtime.server*`; PRD §3 lists only
  `src/asso/{engine,protocol,sdk,runtime,lab,bench,arena}` and the P00
  structure test rejects unexpected packages. Console script:
  `asso = asso.runtime.cli:main`.
- **Layering.** The server imports the engine/protocol/SDK and the P05
  runtime; `asso.bench`, `asso.lab` and `asso.arena` stay untouched (P10/P11).

### CLI contract (`asso`)

Exit codes: `0` success, `1` invalid package / failed run (including an agent
protocol error), `2` usage or configuration error. Commands:

| Command | Behaviour |
|---|---|
| `inspect P` | structural summary; declared metadata printed as "DECLARED, NOT CERTIFIED" (P05) |
| `validate P` | parity + isolated smoke hand; `--diagnostic` is never certified (P05) |
| `play` | one seeded hand; the client seat is driven by stdin, `--seat-agent SPEC` or `--actions FILE` (JSON list); opponents are baselines (`--opponents NAME`, `--opponent-seat POS=AGENT`) |
| `match` | complete match, team A on seats 1/3 and team B on 2/4; `--team-a/--team-b` accept a baseline name or a `.asso` path; `--target-score` (default 21), `--max-hands` |
| `bench` | encoder + isolated scoring latency over `--observations` seeded positions, `--repeats` passes; **timings only** |
| `serve` | REST server (below); `--port 0` binds an ephemeral port and prints it |

Versions: `asso-play-0.1.0`, `asso-match-dev-0.1.0`,
`asso-bench-0.1.0`. `match` is explicitly a development run, not the P10
statistical protocol, and `bench` makes no strength claim. Every agent is
created fresh per `(seat, hand)` through the SDK factories; agent/engine
errors abort the command (`AGENT ERROR`/`ENGINE ERROR`) instead of inventing
a move.

### REST contract

`ThreadingHTTPServer`, HTTP/1.1, `Connection: close`, no framework. Responses
are JSON with sorted keys; every error is
`{"error": {"code": "<stable_code>", "message": "<human text>"}}`.

| Method + path | Auth | Success | Purpose |
|---|---|---|---|
| `GET /health` | no | `200 {"status": "ok", "version": ...}` | liveness only |
| `GET /v1/metrics` | yes | `200` | counters and latency windows |
| `POST /v1/sessions` | yes | `201` | create session (seat, seed, opponents, target, hand cap) |
| `GET /v1/sessions` | yes | `200` | list session snapshots |
| `GET /v1/sessions/{id}` | yes | `200` | snapshot + current observation |
| `DELETE /v1/sessions/{id}` | yes | `200` | destroy (later access is `404`) |
| `POST /v1/sessions/{id}/decision` | yes | `200` | client action (`action_id`, canonical id) |
| `POST /v1/sessions/{id}/reset` | yes | `200` | deterministic restart from the same seed |
| `POST /v1/inference/score` | yes | `200` | score 1..`max_observations` protocol observations; every **successful** response carries `isolation` |

Every **successful** `/v1/inference/score` response (and `/health`,
`/v1/metrics`) includes
`"isolation": {"mode": "strict" | "diagnostic" | "none", "certified": bool}`.
Error responses keep the uniform error envelope and do not carry `isolation`
metadata. The mode is derived from the loaded package and the policy actually
enforced: `strict` only when the P05 worker reports every strict fact,
`diagnostic` whenever certification is not established (including
`--diagnostic`), `none` when no model is configured. A diagnostic result is
therefore never mistaken for a certified one by a REST client (review B4).

**What `certified` means.** `"certified": true` states only that the strict
isolation contract of ADR-0007 was verified for that worker (no-network,
memory cap, thread-group filter, one core). It is **not** a quality judgement
of the model, not a strategy/strength claim, and not a tournament
certification (the official tournament protocol and rating are P10/P11).
Conversely, `certified: false` does not imply the model is unsafe to study —
it means the isolation boundary was not verified, so the result must not be
used as if it were contained.

Status codes: `200/201` success, `400 invalid_request` (malformed JSON,
missing/invalid field, unparseable observation, invalid `Content-Length`),
`401 authentication_failed`, `404 not_found` (unknown endpoint or session),
`405 method_not_allowed`, `408 request_timeout` (an accepted body did not
arrive within `body_timeout_s`), `409 conflict` (decision on a finished
session), `413 payload_too_large`, `422 illegal_action` (illegal/malformed
action, failed hand or opponent agent failure), `429 quota_exceeded`, `502
inference_failed` (worker/model failure), `503 inference_unavailable` (no
model configured).

**Ingress order (review B3).** For every request the handler first parses
`Content-Length` (invalid/negative → immediate `400`) and then runs
`App.preflight`: authentication for everything except `GET /health`, and the
declared-size quota. These rejections (`401`/`413`) are sent **before any
body byte is read**, so a client that declares a body but never sends it
cannot hold a handler thread. Only an accepted body is read, exactly
`Content-Length` bytes, under **one monotonic total deadline** of
`body_timeout_s` (review re-check B3). Each iteration checks the remaining
wall-clock budget and uses a partial read (`read1`), so a client that keeps
trickling bytes faster than an idle timeout cannot extend the bound; an idle,
closed or expired body yields `408 request_timeout` and the connection is
closed before routing, so no session/decision side effect can occur. The
declared length was already bounded by `max_request_body_bytes`, so the read
buffer is bounded too. The same bound applies to bodies declared on the public
`GET /health` path. `body_timeout_s` must be finite and `> 0` (validated in
`Quotas` and via `serve --body-timeout`). Because the server is required to
close immediately after a `408`, a client that is still streaming request
bytes may observe a reset; a probe must read the response concurrently with
its send. All returned `4xx`/`5xx` responses, including `405` and `503`,
are counted once in `errors_by_code` (review N1).

Auth: one static bearer token from `--token` or `ASSO_API_TOKEN`; the server
refuses to start without it. Comparison is `hmac.compare_digest` over the raw
token; the scheme is case-insensitive. The token is never printed, logged or
returned. There is no CORS and no TLS: deployments terminate TLS in front of
`serve` (P13). `PUT`/`PATCH`/`HEAD`/`OPTIONS` are `405`.

Quotas (all configurable, validated at startup): `max_sessions`,
`max_decisions` **per session and counting only the client's decisions**
(opponent autoplay never consumes a client quota), `max_request_body_bytes`
(enforced on the declared `Content-Length` before reading; the body itself is
never buffered above it), `max_observations` per `/score` call,
`session_ttl_s` (lazy) and `body_timeout_s` (default 5 s, `--body-timeout`).
Quota and deadline violations are explicit `429`/`413`/`408`, never a silent
fallback.

Sessions: one `GameSession` per client seat holds the engine state, the
public history and the match; the store is in memory behind a lock.
**Every response is built from one detached snapshot under that lock**
(review B2): counters, legal actions and the observation of a `GET`, `create`,
`reset` or `decision` always describe the same game state. A mutable session
object is never handed to response rendering, so a concurrent decision can
only be observed entirely before or entirely after a snapshot, never mixed.
The
client's seat is played only through `/decision`; the other three seats are
baseline agents created fresh per hand under the session's
`AgentLifetimeGuard`. There is no shared game, agent or RNG object between
sessions or seats, and `reset` rebuilds state, RNG and opponents from the
seed. `target_score` defaults to the engine default (21); `max_hands` caps a
match that does not finish.

Inference: `InferenceService` loads the package once at startup and executes
it **only** in the P05 `IsolatedScorer` (strict policy by default);
`--diagnostic` is explicit and never certified. Scoring uses the official
pipeline and argmax with the P05 tie-break; a worker failure is `502`, a bad
observation is `400`, and there is never a fallback action.
**The shared worker pipe is serialized by one re-entrant lock in
`IsolatedScorer`** covering the complete send+receive exchange and lifecycle
operations (review B1). Concurrent HTTP handlers therefore cannot consume
another request's reply or interleave frames: each response carries the
scores of its own observation. The P05 deadlines remain unchanged and a
timeout still kills the worker (no silent restart).

Metrics are numbers only (request/error counters, session counters, decision
and batch latency p50/p95/max, observations scored, active sessions, quota,
isolation mode) — no scores, hands, seeds or tokens. Registry mutations and
snapshots are protected by one lock (review N1). Quantiles use the shared
**nearest-rank** convention `ceil(p * n) - 1` (clamped) in
`asso.runtime.quantiles`, used by both the bench and the metrics window
(review N2): `[1, 2]` at p50 is `1`, `1..20` at p95 is `19`. Timing reports
remain descriptive only.

## Deployment scope and inference timing

- **Local/didactic use only.** `serve` is intended for a developer machine, a
  classroom laptop or an isolated lab. It ships no TLS, no CORS policy and no
  header-read hardening. Exposing it on a network requires a reverse proxy
  that terminates TLS and enforces limits on concurrent connections and on
  request-header reading (slow-header protection); that proxy, not this
  stdlib server, owns production ingress. The P13 infrastructure step covers
  the deployment artifacts.
- **One worker, serialized inference.** All inference requests of one server
  share a single isolated worker and are serialized by its exchange lock, so
  concurrency is safe but throughput is bounded. The per-decision model
  budget (`decision_ms` from ADR-0007) covers the worker execution and the
  send/receive exchange; it does **not** include the time a request waits to
  acquire the lock behind other requests. Wait time is therefore not a model
  timeout and is not counted as one.

## Consequences

- Single-process, in-memory sessions: restarting the server loses sessions
  and there is no multi-instance coordination. Persistence, the registry,
  roles and scheduling are P11 (Arena) on PostgreSQL.
- Static bearer tokens identify a deployment, not a user. Per-user identity,
  OIDC/Kerberos integration and audit trails are deferred; the token is never
  stored in the repository.
- Certified isolation is Linux-only (ADR-0007); Windows/macOS runs are
  diagnostic and visibly labelled.
- Quotas are count/size limits, not wall-clock scheduling: time-bounded
  decisions are enforced per model call by the P05 worker budget.
- `play`/`match`/`bench` are teaching tools; only P10 defines the official
  paired statistical protocol and P11 the tournament scheduler.
- Text-mode `match`/`play` print the same isolation/certification label as
  the JSON report and the REST responses, so a diagnostic run is visibly
  "NOT CERTIFIED" everywhere it can be consumed.

## Review rework (P06 independent review FAIL)

The first independent review (`31c9dab`, HEAD `eb51250`) reported B1
(concurrent worker exchange could swap scores), B2 (non-atomic session
snapshots), B3 (body read before auth/size rejection, no read deadline) and
B4 (REST inference hid the diagnostic mode), plus N1 (returned `405`/`503`
not counted, unsynchronized registry) and N2 (off-by-one quantiles). The
decisions above — worker serialization, locked snapshots, ingress preflight
with `body_timeout_s`/`408`, client-visible isolation labels, centralized
error counting with a locked registry, and the shared nearest-rank helper —
are the corrections, each with deterministic regressions (see
`reports/P06-cli-server.md`).

The later re-check (`82def19`, HEAD `5b2df4a`) closed B1/B2/B4/N1/N2 but kept
B3 open for total elapsed body time: the socket inactivity timeout did not
bound a continuously trickling body. The ingress paragraph above now
specifies the monotonic total deadline, the partial-read loop, the
configuration validation and the `408` close; the regressions are a raw-socket
trickle test (progress faster than the old idle timeout, bounded `408`, no
session side effect), a health-body deadline test, and finite/positive
configuration tests.

## Alternatives considered

- **FastAPI + uvicorn now** — would add an unpinned-by-step dependency and
  duplicate the Arena backend contract before P11; rejected for P06.
- **A new `asso.cli` package** — conflicts with the PRD §3 layout and the P00
  structure test; rejected (the console script still points at
  `asso.runtime.cli:main`).
- **Durable sessions on disk** — persistence without a schema/ownership model
  would create a second source of truth; deferred to P11.

## Sign-off

**Human sign-off 2026-11-30 ("Ok review pass aggiungi questo e approva ADR
0008"): Accepted.** Approved scope: the stdlib-only choice for P06, the
static deployment bearer token, in-memory non-persistent sessions,
baseline-only opponents, documented defaults/quotas and the total-body
deadline/error contract, plus the four clarifications added at sign-off
(deployment scope + reverse proxy, inference lock-wait excluded from the
model budget, the precise meaning of `certified`, and `isolation` on
successful `/score` responses only).
