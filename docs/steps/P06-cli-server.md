# P06 — CLI e server

| Field | Value |
|-------|-------|
| ID | P06 |
| Title | CLI e server |
| Status | DONE (independent final re-check PASS on `bdccd43`; human sign-off 2026-11-30; ADR-0008 Accepted; merged into `main` as `5aba5e5`, CI `46474094552`) |
| Depends on | P04 (APPROVED, merged) and P05 (APPROVED, merged, ADR-0007 Accepted) |
| PRD section | docs/PRD.md §4 P06 |
| Branch | `p06-cli-server` |

## Prompt (agent)

```
Read the PRD, AGENTS.md, ADR and backlog; verify dependencies and commits;
implement only the assigned step; add positive, negative and regression
tests; run the test suite, lint and type check; record commands, outcomes,
hashes and limits in reports/<step>.md; update the backlog; do not declare
PASS without evidence; stop in WAITING_INDEPENDENT_REVIEW.

Implementa play/match/bench/serve, sessioni e metriche, auth e quote.
```

## What was implemented

- `src/asso/runtime/cli.py` — `play`, `match`, `bench`, `serve` added to the
  existing `inspect`/`validate`; exit codes `0/1/2`, `--json` output, all
  arguments validated before doing work.
- `src/asso/runtime/play.py` — one-hand `play` with an interactive client
  seat (stdin), a baseline `--seat-agent` or a scripted `--actions` file;
  `match` between two team specs (clone A+A vs B+B) through the SDK
  `MultiAgentAdapter`; `AgentSource` resolves baseline/`.asso` specs and owns
  the isolated model workers (shared read-only, fresh agent per seat/hand);
  `asso-play-0.1.0`, `asso-match-dev-0.1.0`.
- `src/asso/runtime/benchmark.py` — embedded latency bench
  (`asso-bench-0.1.0`): encoder + isolated ONNX scoring over seeded
  development positions, p50/p95/max per decision and per row, effective
  budget and isolation facts; timings only, no strength claim.
- `src/asso/runtime/server*.py` — stdlib HTTP/1.1 REST server: static bearer
  auth (`hmac.compare_digest`, `--token`/`ASSO_API_TOKEN`), quotas
  (sessions, **client-only** decisions, request body, batch observations,
  lazy TTL, finite body deadline), in-memory session store behind a lock,
  one fresh engine state per session, baseline opponents spawned per hand
  under `AgentLifetimeGuard`, deterministic reset, destroy, metrics (numbers
  only), and isolated-model `/v1/inference/score`.
- Rework after independent review FAIL (`docs/review/P06-cli-server.md`,
  B1–B4/N1–N2): worker pipe exchanges serialized by one re-entrant lock in
  `IsolatedScorer`; every response built from one detached session snapshot
  under the store lock; HTTP preflight (auth + declared size) before any body
  read with a finite `body_timeout_s` and `408 request_timeout`; isolation
  mode/certification delivered in `/score`, `/health`, `/metrics` and text
  `match`/`play`; all returned errors counted once in a locked metrics
  registry; shared nearest-rank quantiles (`runtime/quantiles.py`).
- `src/asso/runtime/errors.py` — `ModelLoadError` and
  `InvalidObservationError` are runtime errors (fail closed, mapped to
  `1`/`400`).
- `pyproject.toml` unchanged: **no new dependency** (ADR-0008).
- Tests: `tests/test_runtime_server.py` (real HTTP on an ephemeral port) and
  `tests/test_runtime_cli_games.py` (CLI end-to-end, `serve` subprocess).
- ADR-0008 (Proposed) and this step doc.

## Acceptance / checkpoint

- [x] CP06 — Test end-to-end CLI/REST: `play`/`match`/`bench`/`serve` through
      `asso.runtime.cli:main`; REST through `http.client` against a threaded
      server, and `serve` through a real subprocess health/metrics/401 probe.
- [x] CP06 — reset sessioni: `POST /v1/sessions/{id}/reset` is deterministic
      (same seed ⇒ same observation), zeroes client decisions, rebuilds
      opponents/RNG, and metrics count each reset once.
- [x] CP06 — nessuna contaminazione tra posti: a client observation contains
      only its own hand (other seats' private cards never appear), sessions
      are independent, opponents are fresh agents per hand under
      `AgentLifetimeGuard`, and parallel creates respect the session quota.
- [x] CP06 — errori documentati: stable `{"error": {code, message}}` envelope
      and status table in ADR-0008, exercised by positive/negative tests
      (400/401/404/405/408/409/413/422/429/502/503), plus CLI exit codes.
- [x] Review B1 — concurrent inference: each response equals its serialized
      reference (same and different candidate counts); deterministic
      regression asserts at most one in-flight worker exchange.
- [x] Review B2 — atomic snapshots: deterministic pause test proves a
      decision blocks while a snapshot is being built; concurrent
      GET/decision stress keeps counters, history, move number, legal actions
      and observation coherent.
- [x] Review B3 — raw-socket preflight: unauthenticated and declared-oversize
      requests get bounded 401/413 without a body; invalid framing is 400.
      The accepted body read uses **one monotonic total deadline** with
      partial reads: an incomplete body *and* a continuously trickling body
      get a bounded `408` with no side effect, including on the public
      `/health` body path; the configured deadline must be finite and > 0.
- [x] Re-check B3 (total deadline) — rework after the second review FAIL;
      raw-socket trickle regression, health-body bound and configuration
      validation added.
- [x] Review B4 — diagnostic/strict labels visible in `/score`, `/health`,
      `/v1/metrics` and text `match`/`play`; strict-only assertion runs on
      Linux.
- [x] Review N1/N2 — returned 405/503 counted once, registry locked, exact
      concurrent counts; nearest-rank quantiles shared by bench and metrics
      with boundary tests.
- [x] No scope drift: only `src/asso/runtime/` (CLI/play/bench/server),
      tests, P06 docs/report/backlog and a README usage section. No
      `asso.bench`/`asso.lab`/`asso.arena` code (P10/P11).

## Commands to run (must all be green to submit)

```bash
.venv/Scripts/python -m pip install -e ".[dev]"
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m ruff format --check .
.venv/Scripts/python -m mypy
```

## Review

- Independent review (`docs/review/P06-cli-server.md`, review commit
  `31c9dab`, reviewed HEAD `eb51250`): **FAIL** — B1 concurrent worker
  exchange could swap scores, B2 non-atomic session snapshots, B3 body read
  before auth/declared-size rejection without a deadline, B4 REST inference
  hid the diagnostic mode; notes N1 (returned 405/503 not counted, unlocked
  registry) and N2 (off-by-one nearest-rank quantiles).
- Rework `15d7b7c` + tests `7a2fdaa` addresses all six with deterministic
  regressions (see `reports/P06-cli-server.md`). Re-check pending.
- Final independent re-check **PASS** (`docs/review/P06-cli-server.md`,
  submitted HEAD `bdccd43`, CI run `46470326194`): B1–B4 and N1/N2 resolved.
- **Human sign-off 2026-11-30 ("Ok review pass aggiungi questo e approva ADR
  0008"):** ADR-0008 **Accepted** with four clarifications (local/didactic
  deployment with TLS reverse proxy and connection/header limits; inference
  lock wait excluded from the model budget; `certified` = verified strict
  isolation only, not model quality or tournament certification;
  `isolation` metadata on successful `/score` responses only). P06
  **APPROVED**; merge to `main` only after the branch is published and its
  CI is green.
