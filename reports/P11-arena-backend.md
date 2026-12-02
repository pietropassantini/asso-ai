# P11 — Arena backend · implementation report (remediation of the FAIL review)

Branch `p11-arena-backend`. Status **WAITING_INDEPENDENT_REVIEW**.
Scope: PRD §2/§4 P11/§5, ADR-0007, ADR-0012, proposed ADR-0013. ADR-0013 is
still **Proposed**: accepting it is a human decision, not taken here.

The previous submission (`5d215d1`, recheck `64ee964`) was reviewed **FAIL**
with blocking findings R1–R7. This report maps every finding to the code, the
tests and the evidence, and states what remains open.

## 1. What was wrong, what was built

| Finding | Root cause in the reviewed code | Remediation now on the branch |
|---|---|---|
| **R1** real execution / strict isolation | `runner.py` returned fixed `0.5,0.5` scores in both paths, passed the unsupported `limit_bytes` kwarg to `asyncio.create_subprocess_exec`, generated two directed jobs per pair with different seeds, and the API/app never started a durable runner. | The in-process/subprocess simulation is gone. `src/asso/arena/execution.py` opens every frozen entrant once with `open_package_entrant(..., isolation="strict")` inside an `ExitStack`, then runs the **real** P10 benchmark (engine + ONNX workers). `src/asso/arena/runner.py` is the dedicated process (`python -m asso.arena.runner`) with configurable concurrency, heartbeats and requeue; one job per tournament (unique on type+entity+snapshot). Every report goes through `verify_report`; `IsolationUnavailable` fails the job closed instead of degrading. |
| **R2** official holdout flow | No call to `BenchPlan`/`HoldoutLedger`/`run_holdout`/`verify_report`; no anchors, registration or certification. | Official tournaments: edition key file on local persistent storage (never DB/API/repo) → `BenchPlan` with the frozen protocol digest and ordered roster → `freeze_plan` → `run_holdout(logs=True)` → `verify_report(key=…, ledger=…)`. The DB stores the ledger head/seq (`ledger_anchors`) and `execution.py:check_anchor` refuses any run whose file head differs from the anchor (`LedgerDivergence`). The published `certified` flag is the verifier's value. |
| **R3** private access / audit | `auth.py` hashed arbitrary tokens in a fallback (accepting unverified credentials), no roles or edition policy, no authorization dependency, `finalizer_token` serialized in job responses, no audit table. | `auth.py`: opaque `asso_…` credentials, only SHA-256 verifiers stored, expiry + revocation enforced, no fallback. `AuthService.require_role` / `check_edition_access` run in the API dependencies **and** the services. Job claim/finalize are runner-only (no HTTP route); responses carry no tokens. `audit.py` writes sanitized append-only events in the caller's transaction; `GET /api/v1/audit` is admin-only and read-only. |
| **R4** registry persistence/validation | Metadata-only persistence, untracked `asyncio.create_task` on the request session, static `load_package`, file fully read before the size check, no quotas. | `Entrant.package_bytes` is a `LargeBinary` (BYTEA on PostgreSQL) column with SHA-256; `entrant_service.stream_to_hash` counts and hashes chunks; record + validation job + audit commit together; quota checks run in the same transaction (`SELECT … FOR UPDATE` on the principal row, `quota.py`). Validation is a **persisted job** executed by the runner with `validate_package(strict=True)`; `load_package` re-checks the stored hash before every race (`HashMismatch`). |
| **R5** queue durability/recovery | Raw session, flush-only claim/finalize, lease based on the application clock after a separate read, no heartbeat/requeue, immediate failure on a second start. | `job_service.py`: atomic conditional `UPDATE … RETURNING` claim with a one-time lease token, leases from the **database** clock (`db_clock`), commit before computation, conditional `heartbeat`, conditional `finalize` (token + live lease + not already finalized). Report, tournament state, ledger anchor, job state and audit commit in one transaction. Start is idempotent by snapshot; a different snapshot of a started tournament is 409 (`SnapshotConflict`). Expired leases requeue whole jobs up to `max_requeue_attempts`; official jobs become `interrupted` instead (the holdout claim is permanent). |
| **R6** HTTP and PostgreSQL entry points | Session-maker injected as a session dependency, 422 on a valid tournament body, 422 accepted in tests, `create_all` without the injected config, in-memory SQLite default, `postgresql://` without a driver, no Alembic, missing results/leaderboard/audit endpoints. | `database.py` requires an explicit async driver (`postgresql+asyncpg`), caches engines per URL, offers transaction-scoped `session_scope` and `db_clock`. `app.py` wires the session factory from the injected config, serves `/health` at the root, and installs the P06 envelope handlers. `api.py` uses `Annotated` dependencies with FastAPI defaults; uploads check `Content-Length` before parsing and stream the part. Alembic config + `0001_arena_schema` are committed and runnable through `python -m asso.arena.migrate` (sync `psycopg2` engine over the same URL). Results, leaderboard and audit endpoints are implemented. |
| **R7** installation / quality gates | No arena dependencies in `pyproject.toml`, `pytest_asyncio` missing, mixed `src.asso`/`asso` imports, Ruff/format/mypy failing. | `pyproject.toml` gains the `arena` extra and extends `dev` with the exact closure (FastAPI/Starlette/pydantic/SQLAlchemy/greenlet/alembic/asyncpg/psycopg2-binary/aiosqlite/python-multipart/httpx/uvicorn/anyio/…); `pytest-asyncio` is declared and `asyncio_mode=auto` set. Every import uses `asso.arena`. Ruff lint/format and strict mypy are green (evidence below) and CI gains an `arena` job (PostgreSQL service, migrations, integration tests, CP11 demo). |

## 2. Evidence

### 2.1 Commands and outcomes (developer machine, Windows, CPython 3.14.0)

| Command | Outcome |
|---|---|
| `python -m pip install -e ".[dev]"` | ok (`pip check`: no broken requirements) |
| `python -m pytest tests/test_arena` | **85 passed, 12 deselected** (`arena_postgres` + `arena_demo`) |
| `python -m pytest` (whole repository, default markers) | **1138 passed, 9 skipped, 12 deselected** |
| `python -m ruff check .` | **All checks passed** |
| `python -m ruff format --check .` | **168 files already formatted** |
| `python -m mypy` (strict) | **Success: no issues found in 160 source files** |
| `python -m asso.arena.migrate upgrade` (SQLite) | applies `0001_arena_schema`; `downgrade base` reverses it |
| `PYTHONPATH=. python experiments/p11/reference_run.py --isolation diagnostic` | eight distinct demo packages, clone **224 plays**, mixed **1680 plays**, both reports `numerical=recomputed` and `replay=full` (artifact digests below) |

The 9 skips are the Linux-only strict-isolation assertions (P05/P10 contract
and the arena fail-closed test on non-Linux) plus the deselected PostgreSQL
and CP11-demo suites.

### 2.2 CP11 demo artifact (eight distinct models)

Generated by `experiments/p11/reference_run.py` (reproducible fixtures: the
eight packages come from `tests.runtime_support.demo_package(1000..1007)`).
Full JSON in `experiments/p11/cp11-*.json` (git-ignored; regenerate with the
command above). Recorded values:

| Mode | Entrants | Distinct hashes | Distributions | Plays | Forfeits | Elapsed | `results_digest` | Verification |
|---|---|---|---|---|---|---|---|---|
| clone | 8 | 8 | 1 | 224 | 0 | 31.3 s | `1aea4b879030bc8a40fc1c1bb830852f5800373a78d25bbe49a542b77a654bd2` | `numerical=recomputed`, `replay=replayed` (224/224) |
| mixed | 8 | 8 | 210 (`C(8,4)·3` balanced tables) | 1680 | 0 | 194.7 s | `f2dc96a7fc2d3835a70e9709942702ea297c7b80f4d2cc3fe4fd23b5e8ad5b5f` | `numerical=recomputed`, `replay=replayed` (1680/1680) |

Roster hashes (clone and mixed use the same eight packages):
`4246a33f…d8659`, `629ba2e5…671b`, `64fb9ec6…228`, `7ebafc7f…aab`,
`bce172a7…43e`, `c8ef7bbd…f2`, `cd2325ff…021`, `f697dd9f…1da` (full digests in
the artifact). Worker counts: 8 isolated scorers (one per model, reused for the
whole execution), runner concurrency 1, 0 technical forfeits, mixed blocks =
210, so the P10 balance check (`plays_per_distribution = 8` per block) holds
for every distribution.

**Limit (blocking for CP11 sign-off, not for the design):** this run used
`--isolation diagnostic` because the developer machine is Windows, where the
P05/P10 runtime cannot install a native no-egress boundary; the artifacts are
therefore `"certified": false` and are **not** CP11 certification evidence.
The identical code path with `isolation="strict"` runs in the CI `arena` job
on Ubuntu (`pytest tests/test_arena/test_arena_cp11_demo.py -m arena_demo`),
which is where the certified artifact must be produced and quoted before
APPROVAL. Every arena execution path defaults to strict and fails closed.

### 2.3 Test coverage added (positive, negative, regression)

`tests/test_arena/` (85 unit + 12 gated):

- `test_arena_auth.py` — fail closed (no header, malformed, unknown, expired,
  revoked, no fallback identity), role gates (student/coach/admin), edition
  separation (`404` for another edition), verifier-only storage, no raw token
  in audit, per-instance limiter.
- `test_arena_entrant.py` — 202 pending + validation job, idempotent hash,
  streaming oversize (413), tampered-bytes hash recheck, quotas (count and
  bytes), runner rejection of a broken archive, **fail closed when strict
  isolation is unavailable** (entrant stays pending, job failed), body limit
  before parsing (413), chunked upload without `Content-Length` (413), happy
  path 202.
- `test_arena_job.py` — idempotent enqueue, unique constraint present,
  claim/lease/token, concurrent claim single winner, expired lease, wrong
  token, **stale completion rejected**, double finalize, heartbeat, finite
  requeue then `interrupted`, rollback keeps the claim, no token in API.
- `test_arena_tournament.py` — ordered frozen roster, idempotent start,
  concurrent start → one job, enrollment rules (active only, unique label,
  other edition), too few entrants (clone/mixed), calendar cost checked
  **before** queueing, 202 start, 409 before results exist, coach ownership.
- `test_arena_execution.py` / `test_arena_execution_sync.py` — real clone
  plays (8 seatings, real points), verification `recomputed` + full replay,
  strict isolation fail-closed, holdout key outside the DB, anchor vs ledger
  head, official run consumes the plan (no second holdout), removed ledger
  file detected through the DB anchor, end-to-end upload→enroll→start→runner
  →report→API, audit without secrets.
- `test_arena_migrate.py` — URL rewriting for Alembic, `upgrade head` creates
  the schema, migrated schema accepts ORM writes, downgrade reversible, no
  implicit in-memory database, finite quotas, unknown DSN does not silently
  fall back.
- `test_arena_postgres.py` (marker `arena_postgres`, CI service) —
  DB-clock leases, 8-way concurrent claim, expired lease requeue + stale
  completion, 5-way concurrent start, restart before/after the official
  claim, no repeat of a consumed holdout, official job interrupted (never
  requeued), report+state rollback, snapshot uniqueness enforced by the DB.
- `test_arena_cp11_demo.py` (marker `arena_demo`, Linux CI) — the CP11
  eight-model clone and mixed runs, writing the artifact.

## 3. Limits and open items

1. **Certified CP11 evidence** must come from the Linux CI `arena` job
   (strict isolation). The developer-machine artifacts above are diagnostic
   and uncertified. A reviewer must quote the CI artifact digests.
2. **PostgreSQL integration** was executed in CI configuration only; it was
   not run on this machine (no Docker/PostgreSQL available). The suite is
   committed and gated by `ARENA_TEST_POSTGRES_URL`.
3. **ADR-0013 remains Proposed.** Roles/editions, the 401/403/404 mapping and
   the operator provisioning tool (`python -m asso.arena.admin`) are the
   proposed contract and need the human gate before P12 depends on them.
4. **Operator reconciliation** for an orphaned ledger lock or a post-crash
   divergence is documented (ADR-0013) but intentionally manual: the arena
   refuses automatic starts and writes an audit trail; it does not "repair"
   the ledger.
5. Upload of a non-multipart body is rejected before any body read; the
   archive cap for file parts is enforced while streaming (Starlette's
   `max_part_size` only bounds non-file fields), which is covered by the
   chunked-upload test.
6. The Windows `IsolatedScorer` containment cannot deny native egress, so
   strict mode is unavailable there by design (P05 contract). All arena
   strict-mode tests are Linux-gated rather than weakened.

No PASS is claimed. The step stops in `WAITING_INDEPENDENT_REVIEW`.
