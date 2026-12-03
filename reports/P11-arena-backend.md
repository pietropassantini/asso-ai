# P11 — Arena backend · implementation report (remediation of the FAIL review)

Branch `p11-arena-backend`. Status **DONE** — merged into `main` as
`351896b`; exact-merge CI run 131 (`46959454845`) green (Secret scan, Quality
3.12/3.14, Arena PostgreSQL integration, dependency inventory).

- Independent recheck **PASS** on `39f43fd` (review record `2293583`).
  CI run `46956424246` passed: Quality 3.12/3.14 (1,174 passed, 7 skipped,
  16 deselected each), PostgreSQL migrations and integration, Arena suite,
  strict CP11 demo, secret scan, dependency inventory.
- CP11 evidence (artifact `15646827299`, independently P10-verified):
  development clone 224/224 and mixed 1,680/1,680 replayed, eight distinct
  strict-isolation entrants, zero forfeits; test official holdout 224/224,
  certified.
- Human sign-off 2026-12-02: "P11 pass e ADR-0013 approvato". ADR-0013 is
  **Accepted**.

History before approval: scope PRD §2/§4 P11/§5, ADR-0007, ADR-0012,
ADR-0013; remediation rounds below.

The previous submission (`5d215d1`, recheck `64ee964`) was reviewed **FAIL**
with blocking findings R1–R7. The remediation on `c158c06` was rechecked
**FAIL** with five remaining blocks (CI YAML, CP11 demo certification
assertion, holdout anchor, upload/quotas, queue). This report maps every
finding — first and second round — to the code, the tests and the evidence,
and states what remains open.

## 0. Second-round blocks (recheck of `c158c06`)

| Block | Cause | Fix on this branch |
|---|---|---|
| CI: a YAML error stopped every job | `.github/workflows/ci.yml` had `- name: Install (arena extra only: no torch needed)`; the inner `: ` turned the step value into a mapping and the file stopped parsing. | Step renamed, workflow validated, and two regression tests (`test_structure.py`) parse the workflow and assert every job has steps and every step is a `{uses|run}` mapping. `PyYAML` + `types-PyYAML` pinned in `dev`. The `arena` job now also **retains the demo artifacts** (`actions/upload-artifact`, `var/cp11/*.json`, 30 days). |
| CP11 demo asserted certification for a development tournament | `test_arena_cp11_demo.py` asserted `outcome.certified is True` for the clone/mixed development runs. P10 reserves certification to the official holdout, and the demo also bypassed the queue (direct service calls and a direct executor call). | The demo now drives the **queued** pipeline end to end (8 persisted validation jobs executed by the runner, then tournament jobs claimed and completed by the runner, report read back through the API and independently re-verified). Development runs assert namespace `development`, no registration, `numerical=recomputed`, full replay, no forfeits, `certification.claimed is False`, `certified is False`; a separate official holdout run asserts `registration == "verified against the holdout ledger"`, full replay and `certified is True` (Linux strict isolation). |
| Holdout: a populated ledger was accepted with a missing/genesis anchor | `check_anchor` returned early on `anchor is None` and on `(GENESIS, 0)`, so the crash window (ledger written, DB anchor never committed) was accepted and a **second** holdout could start. The anchor was also read before the threaded execution and written only at completion, with nothing serializing official operations on an edition. | `create_edition` writes the `LedgerAnchor(GENESIS, 0)` row with the edition, so an edition is born anchored. `check_anchor` compares head **and** sequence in every case. `edition_operation_lock` (PostgreSQL `pg_try_advisory_lock` on a dedicated connection, in-process lock on SQLite) spans the anchor read, every ledger mutation and the finalize commit; a second official operation on the same edition is refused (`EditionBusy`, the job lands in `interrupted`). `LedgerDivergence` interrupts the job instead of re-running. Official admission is now checked **before** queueing: the `sizing_reference` must be the `results_digest` of a stored, numerically verified **development** report of the same edition, the same ordered roster and the frozen official protocol tag (`AdmissionRefused` otherwise). |
| Upload/quotas: cap applied after the parser had the file, shared quotas raceable | `request.form()` spools the file part to a temporary file before any size check, and the archive cap was only applied while copying afterwards. Shared quotas (concurrent validations, queued jobs, per-edition tournaments) were counted without a lock. | New `multipart_stream.read_archive_upload` feeds `request.stream()` into a `python_multipart` parser: the total body is capped per chunk, the archive part is capped **on the offending chunk** (no temp file, nothing buffered past the limit), and text fields are bounded. Shared quota checks first bump a `quota_locks` row (new migration `0002_quota_locks`), which takes a row lock on PostgreSQL and the write lock on SQLite and therefore serializes checks until commit; the principal row lock still covers actor-scoped counts. |
| Queue: concurrent start hit the unique constraint; the reaper could double-release | `start` inserted the job outside a savepoint, so the loser of the race propagated `IntegrityError`; `expire_stale` read rows and then mutated ORM objects. | `enqueue` inserts inside `session.begin_nested()` and, on `IntegrityError`, returns the winner's job (idempotent start, no exception escapes). `finalize`, `heartbeat` and `expire_stale` are single conditional `UPDATE … RETURNING` statements: the predicate carries status, lease token and lease validity, so a superseded or concurrent caller matches nothing. `_mark_running` is a conditional UPDATE too, so `tournament.start` is audited exactly once. |

## 1. What was wrong, what was built (first round R1–R7)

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
| `python -m pytest tests/test_arena` | **102 passed, 16 deselected** (`arena_postgres` + `arena_demo`) |
| `python -m pytest` (whole repository, default markers) | **1157 passed, 9 skipped, 16 deselected** |
| `python -m ruff check .` | **All checks passed** |
| `python -m ruff format --check .` | **171 files already formatted** |
| `python -m mypy` (strict) | **Success: no issues found in 162 source files** |
| `python -m pip check` | **No broken requirements found** |
| `python -m asso.arena.migrate upgrade` (SQLite) | applies `0001_arena_schema` then `0002_quota_locks`; `downgrade base` reverses both |
| `PYTHONPATH=. python experiments/p11/reference_run.py --isolation diagnostic` | full queued pipeline: 8 validation jobs completed, 8 active entrants, chunked clone **224 plays**, mixed **1680 plays**, official holdout **224 plays**, all `numerical=recomputed` + full replay (digests below) |
| workflow parse (`yaml.safe_load`) | 4 jobs (`quality`, `secrets`, `inventory`, `arena`), every step a `{uses|run}` mapping |

The 9 skips are the Linux-only strict-isolation assertions (P05/P10 contract
and the arena fail-closed test on non-Linux) plus the deselected PostgreSQL
and CP11-demo suites.

### 2.2 CP11 demo artifact (eight distinct models)

Generated by `experiments/p11/reference_run.py` (reproducible fixtures: the
eight packages come from `tests.runtime_support.demo_package(1000..1007)`).
Full JSON in `experiments/p11/cp11-*.json` (git-ignored; regenerate with the
command above). Recorded values:

| Mode | Class | Entrants | Distinct hashes | Distributions | Plays | Forfeits | Elapsed | `results_digest` | Registration | `certified` |
|---|---|---|---|---|---|---|---|---|---|---|
| clone | development | 8 | 8 | 1 | 224 | 0 | 34.073 s | `0f6fccb30d814e4bfe723dca4b906bff62614d64cdbdc27f8f1964fa36e0e2b2` | none (by contract) | `False` (P10: not an official holdout) |
| mixed | development | 8 | 8 | 210 (`C(8,4)·3`) | 1680 | 0 | 208.198 s | `f170f5a5dc152542577db1ec8a8c4f15f968a424d662a9ccd13e39dc701c6cf1` | none (by contract) | `False` (P10: not an official holdout) |
| official | official holdout | 8 | 8 | 1 | 224 | 0 | 37.692 s | `8cae51b28252fd2af61e8f493c71e14d99a8dbd69f332916d77ac0d70c61fe82` | `verified against the holdout ledger`, plan `3874b135d98e0154…` | `False` here (diagnostic entrants on Windows); `True` on Linux strict isolation |

The demo now runs the **queued** pipeline, not the executor directly: 8
uploads create 8 persisted validation jobs, the runner completes all 8 (8
entrants `active`, 8 distinct archive hashes), the tournament job is claimed
and completed by the runner, and the report is read back from PostgreSQL
through the service and the HTTP endpoints.

Every run: `numerical=recomputed`, `replay=replayed`, `forfeits_not_replayed=0`,
`replay_coverage=full`.

Roster hashes (clone and mixed use the same eight packages):
`4246a33f…d8659`, `629ba2e5…671b`, `64fb9ec6…228`, `7ebafc7f…aab`,
`bce172a7…43e`, `c8ef7bbd…f2`, `cd2325ff…021`, `f697dd9f…1da` (full digests in
the artifact). Worker counts: 8 isolated scorers (one per model, reused for the
whole execution), runner concurrency 1, 0 technical forfeits, mixed blocks =
210, so the P10 balance check (`plays_per_distribution = 8` per block) holds
for every distribution.

**Limit (blocking for CP11 sign-off, not for the design):** these runs used
`--isolation diagnostic` because the developer machine is Windows, where the
P05/P10 runtime cannot install a native no-egress boundary. Two consequences,
both correct by contract: the development tournaments are *never* certifiable,
and the official holdout is *verifiable* (registration verified, full replay)
but still `certified: false` because its entrants are not strict-isolated.
On Linux the same three runs use `isolation="strict"`, the entrants report
`certified: true`, and `verify_report` returns `certified: true` for the
official holdout — that is the CP11 certification evidence.
The identical code path with `isolation="strict"` runs in the CI `arena` job
on Ubuntu (`pytest tests/test_arena/test_arena_cp11_demo.py -m arena_demo`),
which is where the certified artifact must be produced and quoted before
APPROVAL. Every arena execution path defaults to strict and fails closed.

### 2.3 Test coverage added (positive, negative, regression)

`tests/test_arena/` (93 unit + 17 gated):

- `test_arena_auth.py` — fail closed (no header, malformed, unknown, expired,
  revoked, no fallback identity), role gates (student/coach/admin), edition
  separation (`404` for another edition), verifier-only storage, no raw token
  in audit, per-instance limiter.
- `test_arena_entrant.py` — 202 pending + validation job, idempotent hash,
  streaming oversize (413), tampered-bytes hash recheck, quotas (count and
  bytes), runner rejection of a broken archive, **fail closed when strict
  isolation is unavailable** (entrant stays pending, job failed), body limit
  before parsing (413), chunked upload without `Content-Length` (413), happy
  path 202, **acquisition cap** (an 8 MiB chunked body with a 1 KiB cap is
  never read past the cap plus one chunk — the assertion is on the bytes the
  request generator actually produced), **rejection of a second archive
  part**, and **two concurrent uploads with room for one: exactly one
  commits**.
- `test_arena_job.py` — idempotent enqueue (including the savepoint path),
  unique constraint present, claim/lease/token, concurrent claim single
  winner, expired lease, wrong token, **stale completion rejected**, double
  finalize, heartbeat, finite requeue then `interrupted`, rollback keeps the
  claim, no token in API.
- `test_arena_tournament.py` — ordered frozen roster, idempotent start,
  concurrent start → one job, enrollment rules (active only, unique label,
  other edition), too few entrants (clone/mixed), calendar cost checked
  **before** queueing, 202 start, 409 before results exist, coach ownership,
  **official admission**: refused without a reference, refused with an unknown
  reference (nothing queued, no claim), refused when the pilot is about
  another roster, accepted with a verified pilot of the same roster.
- `test_arena_execution.py` / `test_arena_execution_sync.py` — real clone
  plays (8 seatings, real points), verification `recomputed` + full replay,
  strict isolation fail-closed, holdout key outside the DB, anchor vs ledger
  head, official run consumes the plan (no second holdout), removed ledger
  file detected through the DB anchor, **a populated ledger with a missing or
  genesis anchor refused** (the crash window), **an empty ledger with a later
  anchor refused**, an official run after an uncommitted anchor failing
  closed, **an edition born with a genesis anchor**, **a second concurrent
  official operation refused** (`EditionBusy`) and the lock released
  afterwards, **an official run through the real runner persisting the anchor
  and the next official run resuming from it**, **the runner interrupting a
  diverged edition instead of re-running**, end-to-end
  upload→enroll→start→runner→report→API, audit without secrets.
- `test_arena_migrate.py` — URL rewriting for Alembic, `upgrade head` creates
  the schema, migrated schema accepts ORM writes, downgrade reversible, no
  implicit in-memory database, finite quotas, unknown DSN does not silently
  fall back.
- `test_arena_postgres.py` (marker `arena_postgres`, CI service) —
  DB-clock leases, 8-way concurrent claim, expired lease requeue + stale
  completion, 5-way concurrent start, **8-way concurrent start never raising
  `IntegrityError` and returning one job**, **three reapers releasing an
  expired lease exactly once**, **shared quota enforced under 3-way
  concurrency**, **concurrent-validation quota holding under 6-way
  concurrency**, restart before/after the official claim, no repeat of a
  consumed holdout, official job interrupted (never requeued), report+state
  rollback, snapshot uniqueness enforced by the DB.
- `test_arena_cp11_demo.py` (marker `arena_demo`, Linux CI) — the CP11
  eight-model run **through the queue**: 8 persisted validation jobs executed
  by the runner (all entrants `active`, 8 distinct hashes), then clone and
  mixed tournaments started and completed by the runner with the report read
  back through the API (clone) and independently re-verified with
  `verify_report`; development runs assert verified-and-not-certified, the
  separate official holdout asserts a verified registration and certification.
  Artifacts are retained by the CI `arena` job (`upload-artifact`).
- `test_structure.py` — the CI workflow parses as YAML, every job has steps,
  every step is a `{uses|run}` mapping (regression for the YAML error that
  disabled every CI job).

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
5. The upload path no longer uses Starlette's form parser: `read_archive_upload`
   bounds the body and the archive part on arrival, and no temporary file is
   written. The acquisition test asserts on the bytes the request generator
   produced, not only on the status code.
6. Shared quotas are serialized by the `quota_locks` row (row lock on
   PostgreSQL, write lock on SQLite). The lock is coarse — one shared key, so
   quota checks are serialized globally — which is documented and acceptable
   for the arena volume; per-actor counts additionally lock the principal row.
7. The Windows `IsolatedScorer` containment cannot deny native egress, so
   strict mode is unavailable there by design (P05 contract). All arena
   strict-mode tests are Linux-gated rather than weakened.

No PASS is claimed. The step stops in `WAITING_INDEPENDENT_REVIEW`.

## Fourth recheck remediation (independent recheck of `5218536`)

Implementation commit: `37ba9cc` (on top of the reviewed `5218536`).
The recheck kept four blocks open. Fixed on this branch:

1. **PostgreSQL downgrade left native enum types (R1).**
   `alembic/versions/0001_arena_schema.py` now owns the eight enum type names
   (`_ENUM_TYPES`) and, after dropping every table, runs
   `DROP TYPE IF EXISTS` for each on PostgreSQL only. The committed PG fixture
   (`tests/test_arena/test_arena_postgres.py`) already runs
   `downgrade base → upgrade head`; that is the round-trip proof. A local unit
   test (`test_base_downgrade_drops_the_native_enum_types`) loads the revision,
   swaps `alembic.op` for a recording stub and asserts the exact DROP TYPE
   statements (and that non-PostgreSQL binds emit none).
2. **The official-run certification assertion was platform-dependent (R2).**
   The `diagnostic_isolation` fixture now reports the effective mode
   (`strict` on Linux, `diagnostic` elsewhere) and the real-runner test asserts
   `certified is (mode == "strict")` for **both** official runs, plus the
   advancing anchor (`second_anchor[1] > anchor[1]`). This matches the P10
   contract: strict isolation certifies, diagnostic isolation only verifies.
3. **Queued validation lost the model metadata (R3).**
   `arena/execution.py::normalized_manifest` maps the P05 summary
   (`name`, nested `model.input.shape[-1]`, `model.output` rank, `model.opset`)
   to the registry's flat columns instead of reading the nonexistent
   `manifest` key. The CP11 demo now asserts the metadata after the real
   validation jobs both in the database and over `GET /api/v1/entrants`
   (`manifest_name`, `input_dim == 257`, `output_rank == 1`, `opset == 17`).
   New tests cover the mapping directly and, on Linux, the strict validation
   worker (`test_strict_validation_worker_reports_the_metadata`).
4. **Official admission lacked freeze provenance (R4).**
   New `protocol_freezes` table (model `ProtocolFreeze`, migration
   `0003_protocol_freezes`) records the ADR-0012 signed-off tag, commit,
   digest, approver and `frozen_at`. The operator writes it with
   `python -m asso.arena.admin record-freeze --tag … --commit … --approved-by …`.
   `arena/freeze.py` validates the evidence, makes recording idempotent by tag
   and refuses a conflicting re-record. `TournamentService._check_official_admission`
   now requires `tag == asso-bench-protocol-0.1.0` **and**
   `protocol_digest == OFFICIAL_PROTOCOL_DIGEST`, and enforces the ADR-0012
   freeze chronology: the sizing pilot report and the tournament must both be
   created after `frozen_at`. Tests refuse admission when the freeze is absent,
   when only a mismatched tag/digest is recorded, and when the pilot predates
   the freeze; the accepted case keeps working with the fixture freeze. The
   PostgreSQL edition fixture records the same evidence.

### Commands and outcomes (this machine: Windows, CPython 3.14, SQLite)

```bash
.venv/Scripts/python.exe -m pytest tests/test_arena
# 113 passed, 1 skipped, 16 deselected (75–220 s)

.venv/Scripts/python.exe -m pytest
# 1168 passed, 10 skipped, 16 deselected (521 s)

.venv/Scripts/python.exe -m ruff check src tests alembic
# All checks passed!

.venv/Scripts/python.exe -m ruff format --check src tests alembic
# 168 files already formatted

.venv/Scripts/python.exe -m mypy
# Success: no issues found in 164 source files

git diff --check
# no whitespace errors (only CRLF normalisation notices)
```

The one skipped Arena test is the Linux-only strict validation worker; it runs
in the CI `arena` job together with the CP11 demo and the PostgreSQL round-trip
(`test_arena_postgres.py`, marker `arena_postgres`).

### Limits

- PostgreSQL itself is not available on this machine, so the actual
  `upgrade → downgrade → upgrade` round trip and the PG admission/concurrency
  tests are proven by the committed CI workflow, not locally. The enum-drop
  logic has a local recording-stub test in addition to the PG fixture.
- The CP11 clone/mixed and official demo remain Linux-strict-only and are
  executed by CI (`arena` job) with artifacts retained.
- Strict isolation on Windows is unavailable by design; local runs are
  diagnostic and never certified.

No PASS is claimed. The step stops in `WAITING_INDEPENDENT_REVIEW`; ADR-0013
remains Proposed.

## CI PostgreSQL job fix (`bf66c42`)

The fourth-remediation commit made the PostgreSQL job reach the tests for the
first time; it failed with ten `Event loop is closed` annotations. Reproduced
locally against a real PostgreSQL 16.2 instance (Zonky embedded Windows
binaries, database `postgres`) and fixed the causes:

1. **Async engine reused across per-test event loops.** `pg_config` now
   disposes the cached asyncpg engine inside each test's own loop, instead of
   leaking pooled connections bound to a closed loop into the next test.
2. **Shared test database was not reset between tests.** `pg_config` now runs
   `TRUNCATE … RESTART IDENTITY CASCADE` on the ORM tables (and re-seeds the
   `quota_locks` row) before each test. Leftover PENDING jobs and entrants
   were changing global quota counts and which job the next claim picked,
   which is why the reaper and validation-quota tests failed only in-suite.
3. **The `diagnose` fixture yielded only on Linux.** It now always yields, so
   the PostgreSQL tests also run on non-Linux developer machines (diagnostic
   isolation, as for the other real-play tests).
4. **`max_concurrent_validations` was never enforced.** `EntrantService.ingest`
   now calls `QuotaService.check_concurrent_validations()` in the same
   transaction as the entrant/job insert. The CP11 demo drains the validation
   job after each upload (as a real queue would), and test helpers that bypass
   the runner mark their bookkeeping validation jobs completed so the shared
   quota counts only real work.

Local evidence on PostgreSQL 16.2:

```bash
ARENA_TEST_POSTGRES_URL="postgresql+asyncpg://asso@localhost:55432/postgres" \
  .venv/Scripts/python.exe -m pytest tests/test_arena -m arena_postgres
# 14 passed, 116 deselected (including upgrade → downgrade → upgrade)

.venv/Scripts/python.exe -m pytest tests/test_arena
# 113 passed, 1 skipped, 16 deselected

.venv/Scripts/python.exe -m pytest
# 1168 passed, 10 skipped, 16 deselected

ruff check / ruff format --check / mypy (strict) — all green
```

The PostgreSQL run covers the enum-drop round trip, DB-clock leases,
concurrent starts, the guarded reaper, shared quotas, official claim recovery
and the freeze-provenance admission on real PostgreSQL.

## Fifth recheck follow-up (`bf66c42` review)

The independent recheck of `bf66c42` kept three items open. The first one was
already fixed by `f87c410` (CI PostgreSQL job success, run `46934655268`); the
remaining two are closed here.

1. **PostgreSQL test isolation and exact claim IDs.**
   `pg_config` disposes the cached asyncpg engine per test and truncates the
   ORM tables (`RESTART IDENTITY CASCADE`, re-seeding `quota_locks`) before
   every test, so the session-shared database no longer leaks jobs/entrants
   into later cases. Every claim-based PostgreSQL test now asserts the exact
   claimed job id before expiring its lease or finalizing it
   (`test_expired_lease_requeues_and_old_token_loses`,
   `test_official_job_is_interrupted_not_requeued`,
   `test_two_reapers_never_double_release`). The concurrent start/reaper/quota
   assertions remain and pass on real PostgreSQL.
2. **Approved tag and commit are now bound.**
   `arena/freeze.py::resolve_tag_commit` reads the commit from the **annotated
   tag** in the git object store (`git cat-file -t` must say `tag`, then
   `git rev-parse refs/tags/<tag>^{commit}`); lightweight/missing tags and
   non-checkout directories fail closed. `record_freeze` resolves the evidence
   by default (or takes an injected `trusted_commit` in tests) and refuses a
   recorded commit that differs from it, so the actual
   `asso-bench-protocol-0.1.0` name with commit `bf66c42` is rejected: the
   repository tag resolves to `63ad8387f5f70647db193661de9ee4e6d21a74d8`.
   `python -m asso.arena.admin record-freeze` resolves the tag before writing.
   Tests cover an annotated tag vs a lightweight/missing tag in a temporary
   git repository, and a correct-name/correct-digest/wrong-commit record.
3. **CI retains full development reports.**
   The CP11 demo now writes `var/cp11/clone-report.json` and
   `var/cp11/mixed-report.json` — the complete P10 reports with every play and
   its action log, in addition to the summary artifacts — and asserts the
   action logs are present before writing them. The official holdout report is
   deliberately not exported (only its summary), keeping private holdout data
   inside the authorised test/operator environment.

### Evidence after the fifth-recheck follow-up

```bash
.venv/Scripts/python.exe -m pytest
# 1171 passed, 10 skipped, 16 deselected

.venv/Scripts/python.exe -m pytest tests/test_arena
# 116 passed, 1 skipped, 16 deselected

ARENA_TEST_POSTGRES_URL="postgresql+asyncpg://asso@localhost:55432/postgres" \
  .venv/Scripts/python.exe -m pytest tests/test_arena -m arena_postgres
# 14 passed, 119 deselected (PostgreSQL 16.2, real server)

ruff check / ruff format --check / mypy (strict) — all green
```

CI on `f87c410`: secret scan, dependency inventory, both quality jobs and the
PostgreSQL integration job are green (run `46934655268`).

## Sixth recheck follow-up (`d59748e` review)

The independent recheck of `d59748e` closed the PostgreSQL integration and the
tag-to-commit binding findings (CI run `46936365165`: migrations and all 14
PostgreSQL tests green) and opened one CI blocker.

1. **Hermetic git in the tag-resolution tests.**
   `TestTagResolution` passed `-c user.name/-c user.email` to `git commit`
   only, so `git tag -a` had no identity on a bare CI runner
   (`Committer identity unknown`, exit 128). The `_git` helper now ignores the
   host's global and system configuration (`GIT_CONFIG_GLOBAL=os.devnull`,
   `GIT_CONFIG_NOSYSTEM=1`) and supplies a test author/committer identity via
   environment to every command, so the tests behave the same locally and in
   CI. The annotated-tag check is unchanged.
   Regression evidence: the previous test file, run with
   `GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1`, reproduces the
   reviewer's `Committer identity unknown` failure; the corrected file passes
   under the same isolated configuration.
2. **Mixed demo worker timeout (not changed in code).** The reviewer's local
   strict mixed run lost one worker to the 100 ms P10 budget, followed by 260
   worker-unavailable forfeits; the zero-forfeit assertion correctly failed
   before writing the reports. As requested, the P10 worker budget and the
   fail-closed behaviour are kept. A clean strict demo with both full
   development reports (`var/cp11/clone-report.json`,
   `var/cp11/mixed-report.json`) must be obtained from exact-commit CI on the
   corrected commit; it is not claimed here.

### Evidence after the sixth-recheck follow-up

```bash
GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 \
  .venv/Scripts/python.exe -m pytest tests/test_arena/test_arena_freeze.py -k TagResolution
# old file: FAIL (Committer identity unknown) · new file: 2 passed

ruff check / ruff format --check (174 files) / mypy strict (164 files) — green
.venv/Scripts/python.exe -m pytest              # exit 0, no failures
.venv/Scripts/python.exe -m pytest tests/test_arena  # exit 0, no failures
git diff --check — clean
```

Local platform: Windows, CPython 3.14 (SQLite; no local PostgreSQL service).
Exact-commit CI (quality jobs, PostgreSQL job, CP11 demo with full report
artifacts) is still required. No PASS is claimed; the step stays in
`WAITING_INDEPENDENT_REVIEW`.
