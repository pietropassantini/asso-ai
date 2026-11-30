# P06 — CLI e server

| Field | Value |
|-------|-------|
| ID | P06 |
| Title | CLI e server |
| Status | WAITING_INDEPENDENT_REVIEW (ADR-0008 Proposed; no self-approval, no merge) |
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
  lazy TTL), in-memory session store behind a lock, one fresh engine state
  per session, baseline opponents spawned per hand under
  `AgentLifetimeGuard`, deterministic reset, destroy, metrics (numbers only),
  and isolated-model `/v1/inference/score`.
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
      (400/401/404/405/409/413/422/429/502/503), plus CLI exit codes.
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

- ADR-0008 is **Proposed**: needs independent review PASS **and** human
  sign-off (stdlib-only server, static bearer token, in-memory sessions,
  baseline-only opponents, defaults/quotas).
- The implementer does not self-approve. Status stays
  `WAITING_INDEPENDENT_REVIEW`; no merge to `main`.
