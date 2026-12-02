# P11 Arena Backend — Independent Review

**Reviewer**: AI Agent (independent verifier)  
**Branch**: `p11-arena-backend`  
**Reviewed commit**: `5d215d1564d6a938956d7412e6060f485f1b7d6b`  
**Plan commit**: `a0813c5`  
**Date**: 2026-01-02  
**Status**: **FAIL — BLOCKING**

---

## Executive Summary

The branch contains useful scaffolding (models, schemas, basic CRUD, test fixtures) but **fails to deliver the CP11 requirements**. Seven critical findings prevent merge. The core execution path produces hardcoded `0.5, 0.5` scores, the holdout ledger is never invoked, authentication has a dangerous fallback, the registry does not persist original bytes, queue durability is absent, the HTTP/PostgreSQL entry point does not work, and quality gates (Ruff, mypy, dependencies) all fail.

**Verdict: BLOCKED — Must correct the end-to-end vertical slice (upload → validate → PostgreSQL → job → verified P10 report) before re-review.**

---

## Test Execution

```bash
python -m pytest tests/test_arena/ -v
```

**Result**: 102 passed, 0 failed, 108 warnings in 29.16s

> **Note**: Tests pass with SQLite fallback and auth disabled. This masks the PostgreSQL and auth issues identified in the review. The test suite does not exercise the end-to-end vertical slice or any P10 integration.

---

## Detailed Findings

### P11-R1 · Real execution and strict isolation missing — **BLOCKING**

| Evidence | Location |
|---|---|
| `_execute_in_process()` returns hardcoded `0.5, 0.5` | `runner.py:165` |
| `IsolatedWorker.main()` prints hardcoded `"0.5,0.5"` | `runner.py:208` |
| `asyncio.create_subprocess_exec()` receives unsupported `limit_bytes` kwarg | `runner.py:139` |
| Server and app never start a durable tournament runner | `app.py`, `server.py` |
| Tournament service generates two directed jobs per pair | `tournament_service.py:231` |

**Required corrections**:
1. Remove the `limit_bytes` kwarg from `asyncio.create_subprocess_exec()` — it is not a valid parameter.
2. Implement real model loading and inference in `_execute_in_process()` using `open_package_entrant()` from the P10 runtime.
3. Implement real model loading and inference in `IsolatedWorker.main()`.
4. Start a durable `TournamentRunner` instance in the app lifespan.
5. Generate one job per tournament (P10 scheduling), not two per pair.
6. Implement clone and mixed modes with a frozen ordered roster.
7. Fail closed if strict isolation is unavailable (`raise IsolationUnavailable`).

**Severity**: CRITICAL — The entire tournament execution produces meaningless results.

---

### P11-R2 · Official holdout flow absent — **BLOCKING**

| Evidence | Location |
|---|---|
| `HoldoutLedgerEntry` model defined but never invoked | `models.py:258` |
| No import of `BenchPlan`, `HoldoutLedger`, `run_holdout`, `verify_report` | All arena files |
| No claims, edition anchors, registration verification | All arena files |
| No certification evidence produced | All arena files |

**Required corrections**:
1. Implement the P10 official lifecycle: `BenchPlan` → `HoldoutLedger` → `run_holdout()` → `verify_report()`.
2. Implement the PostgreSQL ledger anchor for edition-protected holdout execution.
3. Test crash before claim, after claim, and after ledger result before DB report commit.
4. Ensure a consumed `holdout_claimed` attempt stays consumed even if the process crashes.
5. Use the independent verifier's result for certification.
6. Store the private key outside DB, API, and repo.

**Severity**: CRITICAL — No official holdout capability means no certification path.

---

### P11-R3 · Private access and audit incomplete — **BLOCKING**

| Evidence | Location |
|---|---|
| Auth fallback accepts unverified credentials via hash | `auth.py:65` |
| No effective role and edition policy | All arena files |
| Tournament start lacks authorization dependency | `api.py` |
| Job operations lack authorization dependency | `api.py` |
| Job responses serialize worker finalization token | `api.py:571` |
| No audit table | `models.py` |
| No atomic mutation audit | All arena files |

**Required corrections**:
1. Enforce the proposed provisioned identity and authorization model with expiry and revocation.
2. Remove the unverified credential fallback — reject all tokens when auth is enabled and no valid token is provided.
3. Add authorization checks to tournament start and job operations.
4. Remove the `finalizer_token` from job response schemas (`JobResponse`, `JobClaimResponse`).
5. Add an `AuditLog` model to `models.py`.
6. Persist sanitized audit events in the same transaction as the business operation.
7. Add authorization and edition separation tests.

**Severity**: CRITICAL — Security issue: worker credentials exposed in API responses, unverified auth bypass.

---

### P11-R4 · Registry cannot persist or strictly validate an uploaded model — **HIGH**

| Evidence | Location |
|---|---|
| `create_entrant()` persists archive metadata only | `entrant_service.py:113` |
| Schedules untracked validation task with request session | `entrant_service.py:120` |
| Calls static `load_package` rather than strict smoke path | `entrant_service.py:125` |
| API reads entire file after multipart parsing | `api.py:156` |
| Quotas do not cover resource limits | `quota.py` |

**Required corrections**:
1. Store original bytes in a PostgreSQL BYTEA column alongside SHA-256, metadata, and status.
2. Write bytes, record, validation job, and audit atomically in the same transaction.
3. Enforce body and archive limits **before** parsing the multipart body.
4. Run persistent validation with P05 strict mode (`validate_package(strict=True)`).
5. Recheck stored hashes before loading the model for a tournament.
6. Enforce quotas transactionally.
7. Cover byte limits, concurrent uploads, and validation limits in quotas.

**Severity**: HIGH — Model uploads are not strictly validated and original bytes are lost.

---

### P11-R5 · Queue durability and recovery missing — **HIGH**

| Evidence | Location |
|---|---|
| Runner opens a raw session | `runner.py:111` |
| Claim and finalize only flush, no commit | `job_service.py:111`, `runner.py:142` |
| Job service updates after separate read | `job_service.py:111` |
| Application-clock lease check (not DB-clock) | `job_service.py:120` |
| No heartbeat or requeue path | `runner.py` |
| Starting already-started tournament raises immediately | `tournament_service.py:200` |
| Generation not protected by atomic snapshot claim | `tournament_service.py:231` |

**Required corrections**:
1. Commit claim before execution (not just flush).
2. Use DB-clock leases (UPDATE with timestamp comparison) instead of application-clock.
3. Add heartbeat endpoint for workers to extend lease.
4. Add requeue path for expired leases.
5. Persist status, report, and audit atomically in a single transaction.
6. Enforce idempotent start: same start returns the existing job, second request with different snapshot returns 409.
7. Protect job generation with an atomic snapshot claim.

**Severity**: HIGH — Queue is not durable; crashes lose work.

---

### P11-R6 · HTTP and PostgreSQL entry points do not meet the deployment contract — **HIGH**

| Evidence | Location |
|---|---|
| API injects session maker as session | `api.py:87` |
| TestClient request with minimal valid tournament JSON returns 422 | Manual test |
| App calls table creation without injected database config | `app.py:22` |
| Database defaults to memory SQLite | `database.py:41` |
| PostgreSQL URL fails engine construction with missing `psycopg` | Manual test |
| No committed Alembic configuration | `src/asso/arena/alembic/` |
| Results, leaderboard, audit endpoints absent | `api.py` |

**Required corrections**:
1. Fix request injection: use `Depends(get_session)` properly, not `Depends(get_session_factory)`.
2. Remove table creation from `create_app()` — use Alembic migrations instead.
3. Configure explicit async PostgreSQL driver (`asyncpg`) in dependencies.
4. Commit Alembic configuration (`alembic.ini`, `alembic/`) with runnable migrations.
5. Implement missing endpoints: `/results`, `/leaderboard`, `/audit`.
6. Test successful HTTP responses with committed persisted data on PostgreSQL.

**Severity**: HIGH — Cannot deploy to production; no PostgreSQL support working.

---

### P11-R7 · Reproducible installation and quality gates fail — **HIGH**

| Evidence | Location |
|---|---|
| No dependency declarations in `pyproject.toml` | `pyproject.toml` |
| `pytest_asyncio` missing from dependencies | `pyproject.toml` |
| Ruff found 229 errors | Manual run |
| Format flagged 22 files | Manual run |
| Strict mypy stopped on missing JWT import | Manual run |
| Mixed `src.asso` and `asso` imports | Multiple files |

**Required corrections**:
1. Commit exact compatible Arena dependencies in `pyproject.toml` under `[project.optional-dependencies] arena`.
2. Include: `fastapi`, `uvicorn`, `sqlalchemy`, `alembic`, `httpx`, `pydantic`, `asyncpg`, `aiosqlite`, `greenlet`, `pytest`, `pytest-asyncio`, `ruff`, `mypy`.
3. Run `ruff check` and `ruff format` — fix all 229 errors and format 22 files.
4. Fix mypy strict mode: resolve missing JWT import (use optional import with fallback), fix duplicate module names by using consistent namespace (`src.asso.arena` everywhere).
5. Run migration and integration tests on PostgreSQL.
6. Restore all quality gates before requesting another review.

**Severity**: HIGH — Cannot reproduce installation; CI quality gates fail.

---

## Summary Table

| Finding | Severity | Status | Blocking |
|---|---|---|---|
| P11-R1 · Real execution and strict isolation missing | CRITICAL | OPEN | ✅ YES |
| P11-R2 · Official holdout flow absent | CRITICAL | OPEN | ✅ YES |
| P11-R3 · Private access and audit incomplete | CRITICAL | OPEN | ✅ YES |
| P11-R4 · Registry cannot persist or strictly validate | HIGH | OPEN | ✅ YES |
| P11-R5 · Queue durability and recovery missing | HIGH | OPEN | ✅ YES |
| P11-R6 · HTTP and PostgreSQL entry points broken | HIGH | OPEN | ✅ YES |
| P11-R7 · Reproducible installation and quality gates fail | HIGH | OPEN | ✅ YES |

**Total**: 7 findings, 3 CRITICAL, 4 HIGH — all OPEN.

---

## Recommended Priority Order

1. **P11-R7** (dependencies, lint, format, mypy) — Foundation for all other fixes
2. **P11-R6** (PostgreSQL, Alembic, session injection, missing endpoints) — Deployment readiness
3. **P11-R3** (auth, audit, credential exposure) — Security
4. **P11-R4** (byte storage, strict validation, quotas) — Registry integrity
5. **P11-R5** (queue durability, atomic claims, heartbeat) — Reliability
6. **P11-R1** (real execution, strict isolation, P10 integration) — Core functionality
7. **P11-R2** (official holdout, ledger, certification) — Certification path

---

## Prerequisites for Re-Review

Before requesting another review, the implementer must:

1. **Correct the end-to-end vertical slice**: upload → validate → PostgreSQL → job → verified P10 report with two distinct models (not hardcoded scores).
2. **Demonstrate clone and mixed modes** with eight distinct models and replayable reports.
3. **Pass all quality gates**: Ruff (0 errors), format (0 files), mypy strict (0 errors), full test suite on PostgreSQL.
4. **Document commands, outcomes, hashes, and limits** in `reports/P11-arena-backend.md`.
5. **Update the backlog** with resolved and remaining items.

---

## Reviewer Sign-off

**Reviewer**: AI Agent (independent verifier)  
**Date**: 2026-01-02  
**Verdict**: **FAIL — BLOCKING**

**Comments**: The branch contains useful scaffolding but fails to deliver the CP11 requirements. The core execution path produces hardcoded scores, the holdout ledger is never invoked, authentication has a dangerous fallback, the registry does not persist original bytes, queue durability is absent, the HTTP/PostgreSQL entry point does not work, and quality gates all fail. All seven findings are blocking.

The implementer should follow the recommended priority order: fix dependencies and quality gates first (P11-R7), then PostgreSQL and deployment (P11-R6), then security (P11-R3), then registry integrity (P11-R4), then queue durability (P11-R5), then real execution (P11-R1), and finally the official holdout flow (P11-R2).

A successful re-review requires a working end-to-end vertical slice with real model execution on PostgreSQL, not simulated scores.
