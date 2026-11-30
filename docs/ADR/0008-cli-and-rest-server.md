# ADR-0008 — CLI commands and authenticated REST server

Status: Proposed (needs independent review PASS **and** human sign-off)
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
| `POST /v1/inference/score` | yes | `200` | score 1..`max_observations` protocol observations |

Status codes: `200/201` success, `400 invalid_request` (malformed JSON,
missing/invalid field, unparseable observation), `401
authentication_failed`, `404 not_found` (unknown endpoint or session),
`405 method_not_allowed`, `409 conflict` (decision on a finished session),
`413 payload_too_large`, `422 illegal_action` (illegal/malformed action,
failed hand or opponent agent failure), `429 quota_exceeded`, `502
inference_failed` (worker/model failure), `503 inference_unavailable` (no
model configured).

Auth: one static bearer token from `--token` or `ASSO_API_TOKEN`; the server
refuses to start without it. Comparison is `hmac.compare_digest` over the raw
token; the scheme is case-insensitive. The token is never printed, logged or
returned. There is no CORS and no TLS: deployments terminate TLS in front of
`serve` (P13). `PUT`/`PATCH`/`HEAD`/`OPTIONS` are `405`.

Quotas (all configurable, validated at startup): `max_sessions`,
`max_decisions` **per session and counting only the client's decisions**
(opponent autoplay never consumes a client quota), `max_request_body_bytes`
(declared `Content-Length` and buffered bytes; at most 8 MiB of an oversize
body is drained without buffering to return a clean `413`), `max_observations`
per `/score` call, and a lazy per-session TTL. Quota violations are explicit
`429`/`413`, never a silent fallback.

Sessions: one `GameSession` per client seat holds the engine state, the
public history and the match; the store is in memory behind a lock. The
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

Metrics are numbers only (request/error counters, session counters, decision
and batch latency p50/p95/max, observations scored, active sessions, quota) —
no scores, hands, seeds or tokens.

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

## Alternatives considered

- **FastAPI + uvicorn now** — would add an unpinned-by-step dependency and
  duplicate the Arena backend contract before P11; rejected for P06.
- **A new `asso.cli` package** — conflicts with the PRD §3 layout and the P00
  structure test; rejected (the console script still points at
  `asso.runtime.cli:main`).
- **Durable sessions on disk** — persistence without a schema/ownership model
  would create a second source of truth; deferred to P11.

## Sign-off required

Human sign-off is required for: the stdlib-only choice for P06, the static
bearer token, in-memory non-persistent sessions, baseline-only opponents and
the documented defaults/quotas. Until then P06 stays
`WAITING_INDEPENDENT_REVIEW` and this ADR stays `Proposed`.
