# P11 — Arena backend · implementation report (remediation of the FAIL review)

Branch `p11-arena-backend`. Status **WAITING_INDEPENDENT_REVIEW**.
Scope: PRD §2/§4 P11/§5, ADR-0007, ADR-0012, proposed ADR-0013. ADR-0013 is
still **Proposed**: accepting it is a human decision, not taken here.

The previous submission (`5d215d1`, recheck `64ee964`) was reviewed **FAIL**
with blocking findings R1–R7. The remediation on `c158c06` was rechecked
**FAIL** with five remaining blocks (CI YAML, CP11 demo certification
assertion, holdout anchor, upload/quotas, queue). This report maps every
finding — first and second round — to the code, the tests and the evidence,
and states what remains open.

## 0. Second-round blocks (recheck of `c158c06`)

| Block | Cause | Fix on this branch |
|---|---|---|
| CI: a YAML error stopped every job | `.github/workflows/ci.yml` had `- name: Install (arena extra only: no torch needed)`; the inner `: ` turned the step value into a mapping and the file stopped parsing. | Step renamed, workflow validated, and two regression tests (`test_structure.py`) parse the workflow and assert every job has steps and every step is a `{uses|run}` mapping. `PyYAML` + `types-PyYAML` pinned in `dev`. |
| CP11 demo asserted certification for a development tournament | `test_arena_cp11_demo.py` asserted `outcome.certified is True` for the clone/mixed development runs. P10 reserves certification to the official holdout (`_certification_claim` requires ``namespace == "holdout"`` **and** a ledger registration **and** certified entrants). | The development runs now assert the correct contract: namespace `development`, no registration, `numerical=recomputed`, full replay, no forfeits, `certification.claimed is False`, `certified is False`. A new **official holdout** demo run asserts `registration == "verified against the holdout ledger"`, full replay and `certified is True` (Linux strict isolation). |
| Holdout: a populated ledger was accepted with a missing/genesis anchor | `check_anchor` returned early on `anchor is None` and on `(GENESIS, 0)`, so the crash window (ledger written, DB anchor never committed) was accepted and a **second** holdout could start. | `check_anchor` now compares head and seq in every case: a populated ledger with a missing or genesis anchor is a `LedgerDivergence`, as is an empty ledger with a later anchor or any head/seq mismatch. The runner catches `LedgerDivergence` and moves the job to `interrupted`, marking the tournament for operator reconciliation — it never re-runs and never certifies automatically. |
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
| `python -m pytest tests/test_arena` | **93 passed, 17 deselected** (`arena_postgres` + `arena_demo`) |
| `python -m pytest` (whole repository, default markers) | **1148 passed, 9 skipped, 17 deselected** |
| `python -m ruff check .` | **All checks passed** |
| `python -m ruff format --check .` | **170 files already formatted** |
| `python -m mypy` (strict) | **Success: no issues found in 161 source files** |
| `python -m pip check` | **No broken requirements found** |
| `python -m asso.arena.migrate upgrade` (SQLite) | applies `0001_arena_schema` then `0002_quota_locks`; `downgrade base` reverses both |
| `PYTHONPATH=. python experiments/p11/reference_run.py --isolation diagnostic` | eight distinct demo packages: clone **224 plays**, mixed **1680 plays**, official holdout **224 plays**, all `numerical=recomputed` + full replay (digests below) |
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
| clone | development | 8 | 8 | 1 | 224 | 0 | 41.495 s | `1aea4b879030bc8a40fc1c1bb830852f5800373a78d25bbe49a542b77a654bd2` | none (by contract) | `False` (P10: not an official holdout) |
| mixed | development | 8 | 8 | 210 (`C(8,4)·3`) | 1680 | 0 | 230.914 s | `f2dc96a7fc2d3835a70e9709942702ea297c7b80f4d2cc3fe4fd23b5e8ad5b5f` | none (by contract) | `False` (P10: not an official holdout) |
| official | official holdout | 8 | 8 | 1 | 224 | 0 | 33.354 s | `38f5bd203135f07cfbb75d03946881dba61ed2ccdc7d24be19debaa2f6379d8f` | `verified against the holdout ledger`, plan `a7b388d4df0f37f4…`, anchor seq 2 | `False` here (entrants are diagnostic on Windows); `True` on Linux strict isolation |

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
  **before** queueing, 202 start, 409 before results exist, coach ownership.
- `test_arena_execution.py` / `test_arena_execution_sync.py` — real clone
  plays (8 seatings, real points), verification `recomputed` + full replay,
  strict isolation fail-closed, holdout key outside the DB, anchor vs ledger
  head, official run consumes the plan (no second holdout), removed ledger
  file detected through the DB anchor, **a populated ledger with a missing or
  genesis anchor refused** (the crash window), **an empty ledger with a later
  anchor refused**, an official run after an uncommitted anchor failing
  closed, end-to-end upload→enroll→start→runner→report→API, audit without
  secrets.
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
  eight-model clone and mixed runs (development: verified, explicitly **not**
  certified) plus the official holdout run (registration verified and
  certified), writing the artifacts.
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
