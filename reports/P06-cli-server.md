# P06 — CLI e server: evidence report

Status: **WAITING_INDEPENDENT_REVIEW** — the implementer declares **no PASS**.
ADR-0008 is **Proposed** and needs independent review PASS plus human
sign-off. Branch `p06-cli-server`; dependencies P04 and P05 are APPROVED and
merged into `main` (P05 merge `262c0ba`, ADR-0007 Accepted).

## Scope delivered

| Area | Files |
|---|---|
| CLI (`play`, `match`, `bench`, `serve`) | `src/asso/runtime/cli.py` |
| Interactive play + development match | `src/asso/runtime/play.py` |
| Embedded latency bench (no HTTP) | `src/asso/runtime/benchmark.py` |
| REST server (auth, errors, quotas, sessions, store, inference, metrics) | `src/asso/runtime/server.py`, `server_auth.py`, `server_errors.py`, `server_quota.py`, `server_sessions.py`, `server_store.py`, `server_inference.py`, `server_metrics.py` |
| Runtime errors (`ModelLoadError`, `InvalidObservationError`) | `src/asso/runtime/errors.py` |
| Tests | `tests/test_runtime_server.py` (38), `tests/test_runtime_cli_games.py` (35) |
| Contracts / usage | `docs/ADR/0008-cli-and-rest-server.md`, `docs/steps/P06-cli-server.md`, `README.md` |

`pyproject.toml` is unchanged: P06 adds **no dependency** (stdlib
`argparse` / `http.server`); the console script stays
`asso = "asso.runtime.cli:main"`. No code was added to `asso.bench`,
`asso.lab` or `asso.arena` (P10/P11), and no new top-level package was
created (PRD §3 layout, P00 structure test).

## Commands and outcomes (Windows, Python 3.14.0, dev venv)

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m pip check` | No broken requirements found. |
| `.venv/Scripts/python -m pip freeze --exclude-editable` | exact pins from `pyproject.toml` (numpy 2.5.5, onnx 1.23.2, onnxruntime 1.32.0, protobuf 7.36.2, ml_dtypes 0.7.0, flatbuffers 25.12.19, packaging 26.4, typing_extensions 4.16.0, pytest 9.0.2, ruff 0.15.15, mypy 2.4.1) — unchanged by P06 |
| `.venv/Scripts/python -m pytest` | **695 passed, 3 skipped in 172.88 s** (`PYTEST_EXIT=0`); skips are the two POSIX-only P05 tests plus the Windows-only "strict bench fails closed" case |
| `.venv/Scripts/python -m pytest tests/test_runtime_server.py` | **38 passed** |
| `.venv/Scripts/python -m pytest tests/test_runtime_cli_games.py` | **35 passed** |
| `.venv/Scripts/python -m ruff check .` | All checks passed! |
| `.venv/Scripts/python -m ruff format --check .` | 86 files already formatted |
| `.venv/Scripts/python -m mypy` | Success: no issues found in 86 source files |

Suite growth: 625 (P05 baseline on this platform) → 698 collected / 695 passed
+ 3 platform skips.

### CP06 mapping (evidence in the automated tests)

- **End-to-end CLI/REST.** `play`/`match`/`bench` run through
  `asso.runtime.cli:main`; `serve` is started as a real subprocess and probed
  over HTTP (`/health` 200, unauthenticated `/v1/metrics` 401, authenticated
  `/v1/metrics` 200 with quotas). REST tests use `http.client` against a
  threaded server on an ephemeral port.
- **Reset sessioni.** `test_reset_is_deterministic_and_counts_once`: reset
  reproduces a fresh session's observation from the same seed, zeroes client
  decisions, restarts at hand 1, and the metrics registry counts the reset
  exactly once (a double-count in the initial draft was fixed).
- **Nessuna contaminazione tra posti.**
  `test_observations_never_leak_other_hands` (two seats, same seed: private
  hands disjoint and the other hand's cards never appear in the payload;
  history empty), `test_sessions_are_independent` (playing one session leaves
  the other untouched), `test_concurrent_creates_respect_quota` (parallel
  creates never exceed the quota), plus the SDK `AgentLifetimeGuard` path.
  A real end-to-end match completes with `winner` set and
  `moves_played == 40 × hand_count`.
- **Errori documentati.** Stable `{"error": {"code", "message"}}` envelope and
  status table (ADR-0008); tests cover 400 (`invalid_request`, malformed
  JSON/non-object, bad fields, unparseable observation), 401
  (`authentication_failed`), 404 (`not_found`, unknown endpoint/session), 405
  (`method_not_allowed`, incl. PUT/PATCH/HEAD/OPTIONS), 409 (`conflict`,
  decision after completion), 413 (`payload_too_large`, declared oversize),
  422 (`illegal_action`, illegal/scripted/agent failure), 429
  (`quota_exceeded`, sessions/decisions/observations), 502/503 for inference
  unavailability/failure.
- **Quotas/auth.** Client decisions only count towards `max_decisions`
  (opponents' autoplay never consumes quota); the token is configurable only
  by `--token`/`ASSO_API_TOKEN`, compared with `hmac.compare_digest`, and
  asserted absent from responses, metrics and the startup banner.
- **Inference.** `/v1/inference/score` runs the model only in the P05
  `IsolatedScorer`; tests assert `telemetry_disabled`, decision ids inside the
  legal set, invalid/oversized batches rejected, and that no model is a 503.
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

```
5ec1577610e79d8f28e844a54e15dbecd4accc6dd59c72a20b9666ff0450cbe6  src/asso/runtime/cli.py
526bbaf43415687962fe9822f3a8d0e22aa71a4b00cd25edb4475e7603153127  src/asso/runtime/play.py
4ba242cd7e02c327fca95e2eaa940239f43016d39b219ed85dc2856b4aa45704  src/asso/runtime/benchmark.py
f1ec418977e532997731c3aa1913988d29e3c02f2b4e8e7f23b0d8ffd5cdc7ea  src/asso/runtime/server.py
0265b6e0b68594a93af7f8004767fe07d727cdb4e126f435f155e9c337a68021  src/asso/runtime/server_auth.py
c165ba3b7ae62128d5b1bdf7a20bc4df36891144b74ed61c00431c35fd3730ae  src/asso/runtime/server_errors.py
ed09a6330a3cf702d9f27d6824cb6a68424f835375a08163d80ca2e0eb567aa2  src/asso/runtime/server_inference.py
c9b906e1ebc605690fba43a08ae0f770dcce2551982c95e28bbe5c786f643b4c  src/asso/runtime/server_metrics.py
248e4589308446f8d40208c9aa648162a58d091853ac2e9a36baf57cf1654488  src/asso/runtime/server_quota.py
6901530bbe868a6d0abc37490d6c91c9641fdd510da3e8852e92af1360ccda4d  src/asso/runtime/server_sessions.py
bf11419a6a09fffad0d1696a019c976a13655b570c3d66c7f9e954bb68fb6cbf  src/asso/runtime/server_store.py
0c92aa0919090bd6780717cea9320cd6f4b46e6401439352ff2e8cab670a2cab  src/asso/runtime/errors.py
067638c7a5e695721a284f216b3f899141fc871a075793530f141031cc1c00a4  src/asso/runtime/__init__.py
b4eb5fa154de25204fd2b78b6fcd61cef9b4e8fe300c417e4a5e25adeb292e07  tests/test_runtime_server.py
c764e86aaf4229e8d96efb4bb494f305dd7f4d699fa9d8ce30e7bffbc8f77414  tests/test_runtime_cli_games.py
```

Hashes are SHA-256 of the **committed blobs** (code commit `68b63c3`, tests commit `1107ce0`); the Windows working tree keeps
CRLF line endings, so on-disk hashes differ only by line-ending normalisation.

## Secret scan

No secret was added. `ASSO_API_TOKEN` is read from the environment at runtime
and the value is never printed/logged/returned (asserted in tests). Test
fixtures use clearly fake, low-entropy literals (`fixture`) that grant
nothing. A first pushed revision failed the CI `gitleaks` job with two
`generic-api-key` **false positives** on the earlier fake literals
(`p06-fixture-…`); the test commit was rewritten to the low-entropy value and
the branch re-pushed. Local gitleaks 8.28.0 on the exact range
`6d8d1bb..HEAD` reports **no leaks found**; CI run `46423536522` on
`bf13457` (Quality 3.12/3.14, Secret scan, dependency inventory) is
**success**; the following note-only commit is docs-only.

## Limits and residual risks (for the reviewer)

- The session store is **in memory and single process**: server restart loses
  sessions; no multi-instance coordination. Persistence/registry/scheduling
  belong to P11.
- The static bearer token identifies a **deployment**, not a user; no OIDC,
  roles or audit trail yet. No TLS/CORS in-process — deploy behind a TLS
  reverse proxy (P13).
- Certified isolation is Linux-only (ADR-0007). This report was produced on
  Windows, so strict-mode facts are only exercised by the Linux CI job; the
  local runs are explicitly diagnostic and labelled "NOT CERTIFIED".
- Opponents in `/v1/sessions` are the P04 baselines only; uploading/selecting
  neural models per seat is Arena scope (P11).
- Bench timings are wall-clock and machine-dependent (not part of any pass
  criterion); `play`/`match` are development runs, not the P10 protocol.
- Quotas are count/size limits; per-decision time is enforced by the P05
  worker budget, not by an HTTP-level scheduler.

No blocking issue is known to the implementer. The step stops here:
`WAITING_INDEPENDENT_REVIEW`, ADR-0008 Proposed, no merge to `main`.
