# P11 — Arena backend

| Field | Value |
|-------|-------|
| ID | P11 |
| Title | Arena backend |
| Status | TODO |
| Depends on | P10 (APPROVED/DONE) |
| PRD section | docs/PRD.md §4 P11, §2 (Arena, .asso, worker isolato, CLI serve), §5 (budget) |

## Prompt (agent)

```
Read the PRD, AGENTS.md, ADR and backlog; verify dependencies and commits;
implement only the assigned step; add positive, negative and regression
tests; run the test suite, lint and type check; record commands, outcomes,
hashes and limits in reports/<step>.md; update the backlog; do not declare
PASS without evidence; stop in WAITING_INDEPENDENT_REVIEW.

Implementa registry privato, upload, worker isolati, scheduler, tornei
clone/mixed, audit e gestione errori.
```

## What is implemented (planned)

### 1. Package structure

New sub-package `src/asso/arena/` (already exists as empty scaffold).

| Module | Responsibility |
|--------|---------------|
| `src/asso/arena/__init__.py` | Package marker, version |
| `src/asso/arena/models.py` | SQLAlchemy (or plain SQLite) schemas: `Entrant`, `Tournament`, `Match`, `Play`, `Job`, `AuditLog` |
| `src/asso/arena/registry.py` | Private entrant registry: CRUD, hash verification, `.asso` unpack and validate |
| `src/asso/arena/upload.py` | File upload handler: size limits, extension, ZIP bomb detection, atomic save |
| `src/asso/arena/worker.py` | Isolated job worker: reuses P05 `IsolatedScorer`, enforces budgets, collects logs |
| `src/asso/arena/scheduler.py` | Tournament scheduler: clone round-robin and balanced mixed tables, job queue, idempotency |
| `src/asso/arena/tournament.py` | Tournament orchestration: run a full tournament, rotate seats/dealers, collect results |
| `src/asso/arena/api.py` | FastAPI application: routes, auth, quotas, error handling |
| `src/asso/arena/audit.py` | Audit trail: every state mutation logged with timestamp, actor, action, entity, result |
| `src/asso/arena/recovery.py` | Job recovery: resume interrupted tournaments, idempotent job execution |
| `src/asso/arena/__main__.py` | CLI entry: `python -m asso.arena serve|register|list|tournaments|jobs` |

### 2. Dependencies

P11 introduces **FastAPI** and **uvicorn** for the REST API, and **SQLAlchemy** + **SQLite** for persistence.

```toml
# pyproject.toml — new "arena" extra
arena = [
    "fastapi==0.115.0",          # exact pin
    "uvicorn==0.30.0",           # exact pin
    "sqlalchemy==2.0.30",        # exact pin
    "aiosqlite==0.20.0",         # async SQLite driver
    "pydantic==2.9.0",           # exact pin (FastAPI dep, pin explicitly)
    "pydantic-core==2.23.0",     # exact pin (pin transitive)
    "annotated-types==0.7.0",    # exact pin (pin transitive)
    "anyio==4.6.0",              # exact pin (FastAPI dep)
    "httpx==0.27.0",             # exact pin (test client)
    "starlette==0.38.0",         # exact pin (FastAPI dep)
    "sniffio==1.3.0",            # exact pin (anyio dep)
    "typing_extensions==4.12.0", # exact pin
    "exceptiongroup==1.2.0",     # exact pin (Python 3.11 compat)
]
```

All transitive dependencies must be pinned. The `dev` extra must include `arena` to keep the test suite green.

**Layering**: `asso.arena` imports `asso.engine`, `asso.protocol`, `asso.sdk`, `asso.runtime`, `asso.bench`. No other package imports `asso.arena` (it is the top layer).

### 3. Entrant registry

The registry is a private store of model entrants. Each entrant has:

- `id`: UUID (primary key)
- `name`: string, `[A-Za-z0-9._-]{1,64}`, unique
- `archive_hash`: SHA-256 of the `.asso` file bytes
- `manifest`: parsed `manifest.json` (validated against P05 contract)
- `registered_at`: ISO 8601 timestamp
- `registered_by`: string (actor/username)
- `status`: `active` | `suspended` | `archived`
- `metadata`: freeform dict (declared, not certified)

**Upload flow**:
1. Client POSTs `.asso` file (multipart/form-data) to `POST /api/v1/entrants`.
2. Server validates: file extension `.asso`, size ≤ 21 MiB, ZIP bomb check (ratio ≤ 100, total uncompressed ≤ 21 MiB, ≤ 5 entries).
3. Server computes SHA-256 of the raw file bytes → `archive_hash`.
4. Server unpacks the ZIP in memory (no disk extraction), validates manifest against P05 `asso-format-0.1.0` contract.
5. Server validates ONNX graph conformance (operators, opset, shape inference, static cost bound) via P05 loader.
6. Server stores entrant in the database with `status=active`.
7. Response: `201 Created` with entrant metadata (not the file).

**Error cases**:
- `400 bad_request`: invalid file type, oversized file, malformed ZIP, manifest validation failure, graph non-conformance.
- `409 conflict`: duplicate `name` or duplicate `archive_hash`.
- `413 payload_too_large`: file exceeds 21 MiB.
- `401/403`: authentication/authorization failure.

### 4. Isolated worker pool

Tournament decisions must run in the P05 `IsolatedScorer` container. The arena manages a **worker pool**:

- Each worker is a separate `IsolatedScorer` instance (spawned child process).
- Workers are assigned to jobs by the scheduler.
- Workers enforce the protocol budgets: 1 core, 512 MiB, 100 ms per decision, model ≤ 20 MiB.
- A worker processes one decision at a time (serialized IPC, as per P06).
- Workers are stateless: each job sends the full observation + candidate actions, receives scores.
- Worker lifecycle: spawn → ready → process jobs → idle → recycle (after N jobs or timeout).
- Worker failure (timeout, crash, OOM) → job marked `failed`, audit logged, scheduler retries up to 3 times then marks `forfeit`.

**Worker interface** (internal, not HTTP):

```python
@dataclass
class WorkerRequest:
    model_path: Path          # in-memory temp dir (owned by worker parent)
    observations: list[bytes] # encoded protocol observations (one row each)
    decision_budget_ms: int = 100
    memory_mib: int = 512
    isolation_mode: str = "strict"  # "strict" | "diagnostic"

@dataclass
class WorkerResponse:
    scores: list[list[float]]  # one row of scores per observation
    facts: ExecutionFacts      # backend, isolation, certification, timing
```

Workers use the same pickle-free IPC as P05 (`<u32 len><JSON header><raw LE float32>`).

### 5. Tournament scheduler

The scheduler orchestrates tournaments using the P10 schedule logic.

**Tournament types**:
- **Clone**: A+A vs B+B for every unordered pair. Each pair plays every distribution (8 plays per distribution).
- **Mixed**: balanced rotation tables where each entrant plays with every other as partner and against every other as opponent.

**Scheduler algorithm**:
1. Load the list of active entrants from the registry.
2. Build the schedule:
   - For clone: every unordered pair (N*(N-1)/2 pairs), each with the P10 schedule (8 plays per distribution).
   - For mixed: cycle through every 4-subset × 3 team splits in seeded order.
3. For each play, create a `Job` with:
   - Tournament ID
   - Entrant A hash, Entrant B hash
   - Distribution seed
   - Seat/dealer rotation
   - Team swap flag
4. Submit jobs to the worker pool.
5. Collect results as they complete.
6. When all jobs for a tournament are done, compute results using P10 `asso.bench.stats` functions.

**Idempotency**: Each job has a deterministic ID (SHA-256 of `{tournament_id, entrant_a_hash, entrant_b_hash, distribution_seed, rotation, team_swap}`). If a job with the same ID already has a completed result, the scheduler skips re-execution and returns the stored result.

**Recovery**: If the server crashes mid-tournament:
- On restart, the scheduler scans for tournaments with `status=running` and `jobs_pending > 0`.
- For each pending job, checks if the result exists (idempotency key).
- If result exists, marks job `completed`.
- If result missing, re-submits the job.
- Tournament resumes when all jobs are done.

### 6. REST API (FastAPI)

#### Authentication

- JWT-based auth (library: `python-jose` + `passlib[bcrypt]`, both exact-pinned).
- Roles: `admin` (full access), `coach` (upload, view results), `student` (view results only).
- Token issued on `POST /auth/login` with username/password (hashed with bcrypt).
- All API routes except `/health` and `/auth/login` require `Authorization: Bearer <token>`.

#### Routes

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `GET` | `/health` | none | Liveness: `{"status": "ok", "version": "arena-0.1.0"}` |
| `POST` | `/auth/login` | none | Login: returns JWT |
| `POST` | `/api/v1/entrants` | admin/coach | Register a new entrant (multipart `.asso` upload) |
| `GET` | `/api/v1/entrants` | admin/coach/student | List entrants (paginated) |
| `GET` | `/api/v1/entrants/{id}` | admin/coach/student | Get entrant details |
| `DELETE` | `/api/v1/entrants/{id}` | admin | Suspend/archive an entrant |
| `POST` | `/api/v1/tournaments` | admin | Create a new tournament |
| `GET` | `/api/v1/tournaments` | admin/coach/student | List tournaments (paginated) |
| `GET` | `/api/v1/tournaments/{id}` | admin/coach/student | Get tournament details + status |
| `POST` | `/api/v1/tournaments/{id}/start` | admin | Start a tournament (transitions to `running`) |
| `POST` | `/api/v1/tournaments/{id}/stop` | admin | Stop a tournament (transitions to `stopped`) |
| `GET` | `/api/v1/tournaments/{id}/results` | admin/coach/student | Get tournament results (computed from plays) |
| `GET` | `/api/v1/jobs` | admin | List jobs (paginated, filterable by status) |
| `GET` | `/api/v1/jobs/{id}` | admin | Get job details + logs |
| `GET` | `/api/v1/audit` | admin | Audit log (paginated, filterable) |
| `GET` | `/api/v1/leaderboard` | admin/coach/student | Current leaderboard (clone + mixed pools) |

#### Error handling

All errors follow the P06 pattern:

```json
{"error": {"code": "<stable_code>", "message": "<human text>"}}
```

Error codes:
- `authentication_failed` (401)
- `forbidden` (403)
- `not_found` (404)
- `bad_request` (400)
- `conflict` (409)
- `payload_too_large` (413)
- `tournament_already_started` (409)
- `tournament_already_finished` (409)
- `job_not_found` (404)
- `job_failed` (400)
- `internal_error` (500)

### 7. Audit trail

Every state mutation is logged to an `AuditLog` table:

| Field | Type | Description |
|-------|------|-------------|
| `id` | UUID | Primary key |
| `timestamp` | datetime | UTC, ISO 8601 |
| `actor` | string | Username or "system" |
| `action` | string | `entrant_register`, `entrant_suspend`, `tournament_create`, `tournament_start`, `tournament_stop`, `job_submit`, `job_complete`, `job_fail`, `job_forfeit` |
| `entity_type` | string | `entrant`, `tournament`, `job` |
| `entity_id` | UUID | Referenced entity |
| `details` | JSON | Extra context (hash, name, error message) |
| `ip_address` | string | Client IP (from request) |

Audit logs are append-only. Deletions are not allowed; entries can be `archived` (soft delete).

### 8. Error handling and resilience

- **Worker crash**: job marked `failed`, audit logged, scheduler retries up to 3 times. After 3 failures → `forfeit` (team difference: -4/+4, per P10).
- **Database error**: API returns `500 internal_error` with a generic message (no DB details exposed). Audit log records the failure.
- **Disk full**: upload handler checks available space before writing; returns `507 insufficient_storage`.
- **Race conditions**: all schedule/job mutations protected by database-level row locks (`SELECT FOR UPDATE`).
- **Circuit breaker**: if > 50% of worker jobs fail in a 5-minute window, the scheduler pauses and alerts (sets tournament to `paused`).

### 9. CLI

```bash
python -m asso.arena serve [--port PORT] [--db PATH] [--token TOKEN]
python -m asso.arena register <file.asso> [--name NAME]
python -m asso.arena list [--status active|suspended|archived]
python -m asso.arena tournaments [--status created|running|finished|paused|stopped]
python -m asso.arena jobs [--status pending|running|completed|failed|forfeit]
python -m asso.arena audit [--limit N] [--offset N]
```

### 10. Tests

**Positive tests**:
- Upload a valid `.asso` → entrant created with correct hash.
- Create a clone tournament with 4 entrants → schedule built correctly.
- Create a mixed tournament with 6 entrants → balanced rotation.
- Run a tournament to completion → all jobs completed or forfeited, results computed.
- Idempotent job execution → re-running a tournament with same results returns cached results.
- Recovery after simulated crash → pending jobs re-submitted, completed jobs preserved.

**Negative tests**:
- Upload a non-ZIP file → `400 bad_request`.
- Upload a ZIP bomb (> 100x ratio) → `400 bad_request`.
- Upload a `.asso` with invalid manifest → `400 bad_request`.
- Upload a `.asso` with disallowed ONNX operators → `400 bad_request`.
- Duplicate entrant name → `409 conflict`.
- Start an already-started tournament → `409 conflict`.
- Worker timeout → job `failed`, audit logged, retry.
- Worker crash 3 times → job `forfeit`.

**Regression tests**:
- P10 bench protocol unchanged: import `asso.bench` still works, all P10 tests pass.
- P05 isolation unchanged: `IsolatedScorer` contract preserved.
- P06 server unchanged: stdlib server still works independently.
- No cross-package contamination: `asso.arena` does not import `asso.web` or `asso.academy`.

### 11. ADR

**ADR-0013 — Arena backend: FastAPI, SQLite, isolated workers, tournament scheduler.**

Key decisions to document:
1. FastAPI + uvicorn for the API (vs. P06 stdlib server).
2. SQLite for persistence (vs. PostgreSQL): sufficient for a single-instance deployment; PostgreSQL deferred to P13 for multi-instance/scalability.
3. Worker pool reuses P05 `IsolatedScorer` (no new isolation code).
4. Idempotent job execution via deterministic job IDs.
5. JWT auth with role-based access control.
6. Audit trail: append-only, soft archive.
7. Tournament results computed via P10 `asso.bench.stats` (no statistical code in arena).

## Acceptance / checkpoint (CP11)

- [ ] Registry: CRUD for entrants, hash verification, `.asso` validation against P05 contract.
- [ ] Upload: size limits, ZIP bomb detection, atomic save, ONNX conformance check.
- [ ] Isolated workers: reuse P05 `IsolatedScorer`, enforce budgets, pickle-free IPC.
- [ ] Scheduler: clone and mixed tournament types, seat/dealer rotation, team swap.
- [ ] Idempotency: deterministic job IDs, re-run safety, recovered state consistency.
- [ ] Recovery: resume interrupted tournaments, retry failed jobs (max 3), forfeit after max retries.
- [ ] Quotas: upload size, concurrent jobs per tournament, API rate limiting.
- [ ] Isolation tests: hostile uploads, worker crashes, disk full, race conditions.
- [ ] Complete tournament with 8 demo models: all jobs complete or forfeited, results verified.
- [ ] Audit trail: every mutation logged, queryable via API.
- [ ] Error handling: documented error codes, no sensitive data in responses.
- [ ] No scope drift: no UI (P12), no Docker (P13), no PostgreSQL (P13), no public hub (P01 deferred).

## Commands to run (must all be green to submit)

```bash
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m ruff format --check .
.venv/Scripts/python -m mypy
```

## Evidence & report

- `reports/P11-arena-backend.md` committed, containing: commands run with
  outcome, dependency inventory, secret-scan evidence, hash/commit references,
  limits, and a clear statement that PASS is NOT declared without review.

## Review

- Prepare `docs/review/TEMPLATE.md`-conform evidence; leave `Status`
  `WAITING_INDEPENDENT_REVIEW` in BACKLOG.md and do not merge.
