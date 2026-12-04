# P13 — Infrastruttura e laboratori · implementation report

Branch `p13-infra` (base `main` @ `29e3994`). Status
**APPROVED** (2026-12-04): independent recheck PASS reported by the human after
`83bcad1` (CI run 145 green; no review record is committed for it) and human
sign-off, ADR-0015 **Accepted**. The physical CP13 measurements below stay open
and the resource caps provisional. Earlier independent review of `4dcf341` (`docs/review/P13-infra.md`) was
**FAIL**; see "Review FAIL rework" below.

## Scope delivered

| Area | Deliverable |
|---|---|
| Images | `infra/docker/{arena,web,lab}.Dockerfile`: non-root, pinned base tags, exact `pyproject.toml` pins, CPU-only torch, PostgreSQL 16 client (matches the `db` service) |
| Stack | `infra/compose.yml`: `db`, `migrate`, `api`, `runner`, `web`; profile `ops` (`backup`), profile `labs` (workspaces) |
| Ingress | `infra/nginx/default.conf`: same origin, 22 MiB body cap, rate/conn limits, security headers; TLS delegated to the operator (ADR-0015) |
| Workspaces | `infra/tools/workspaces.py`: roster → hardened per-learner service, persistent `/workspace`, no network; disk quota check |
| Quotas | memory/CPU/pids per container (`budget.py` model + tests); disk via `workspaces quota`; application quotas unchanged (ADR-0013), validation queue 12 for the class |
| Backup | `infra/tools/backup.py`: create / verify / restore / drill (SQLite and PostgreSQL), hostile-archive refusal, checksums, private modes |
| Monitoring | `infra/tools/healthcheck.py`: JSON verdict, exit 0/1/2, Prometheus textfile |
| Load | `infra/tools/loadtest.py` + `tests/test_arena/test_arena_pilot_class.py`: 12 students + 12 concurrent teacher uploads |
| Docs/CI | `docs/install-cpu.md`, ADR-0015, `docs/steps/P13-infra.md`, CI job `infra` |

Only `src/asso` changes: the two review amendments below (token validation,
idempotent duplicate ingest). No protocol or frozen-contract change.

## Commands and outcomes (Windows 11, Python 3.14.0)

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m pytest` (full) | **1304 passed, 16 skipped, 18 deselected, 0 failed** in 961 s (after the review rework; the 18 deselected are `arena_postgres` tests run by the CI `arena` job) |
| `pytest tests/test_infra_*.py tests/test_arena/test_arena_pilot_class.py` | all pass; the pilot-class file repeated 3× with no flake |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 196 files already formatted |
| `mypy` | no issues in 175 source files |
| Docker / compose | not run locally (`docker` not installed); run by CI, see "CI evidence" |
| PostgreSQL tests (`arena_postgres`) | skipped locally (no database); run by the CI `arena` job, which now also picks up the two PostgreSQL pilot-class tests |

Previous baseline (P12): 1182 passed / 10 skipped. This step adds **91 tests**
(budget 18, workspaces 16, health 10, backup 23, files 19, pilot class 5, of
which 2 are `arena_postgres` and deselected by the default `addopts`). The two
new skips are the Docker validation test (no `docker`) and the POSIX-only
bundle-mode test (Windows).

## Review FAIL rework (blocking findings B1-B4)

| Finding | Fix | Evidence |
|---|---|---|
| B1 first admin unusable (token needs `asso_`) | `bootstrap_admin` refuses a token that is not `asso_` + >= 32 chars; `.env.example`, guide §1-2 and `infra/tools/onboard.py` document/drive the supported sequence; the CI job generates `asso_`+token_urlsafe and runs onboarding on the real stack | `tests/test_arena/test_arena_onboarding.py` (guide sequence through `bootstrap_admin` + `admin.main`; unprefixed, placeholder and short tokens refused), `tests/test_infra_onboard.py`, CI step "Guide onboarding" |
| B2 load test not the pilot class; concurrent duplicate upload gave 500 | savepoint around the unique SHA-256 insert, loser returns the winner idempotently; `loadtest.py` needs 12 students and 12 distinct packages (`demo_packages.py`), counts reads in p95, audits distinct ingests and validation jobs | `test_arena_pilot_class.py`, `tests/test_infra_labstress.py` (distinct valid packages), CI "Pilot-class load test" and "Every entrant validated under strict isolation" |
| B3 lab UID cannot write bind mounts | lab user `LAB_UID:LAB_GID` 10001; `workspaces verify` gates ownership; guide and CI chown; `labstress.py` measures concurrent training, memory, OOM | `tests/test_infra_workspaces.py`, `tests/test_infra_labstress.py`, CI "Laboratories - write, recreate, persistence" and "Laboratory stress" |
| B4 restore/backup recoverability | all guards before any destructive step; single-transaction restore, `--clean --if-exists` only with `--force`; lock refusal; per-part `taken_utc` and `recovery_point`; no partial bundle; guide stops the runner and runs verify/drill/restore in the container | `tests/test_infra_backup.py`, CI "Quiesced backup", "Restore ... recovers rows and workspace files", "Restore refuses a populated database" |
| ADR/doc items | ADR-0015 aligned (quota detected not enforced, seccomp claim bound to the CI evidence, quiescence, arena amendments, caps provisional); nginx limits raised to 100 r/s burst 200 with 429 so a 12-student class is not throttled | ADR-0015, `tests/test_infra_files.py` (`test_ci_infra_job_exercises_the_review_acceptance_paths`) |

None of the CI steps above has run yet on this rework: the new CI run is the
evidence still to collect (see "Limits").

## Tests added

- **Positive**: 12 learners fit 4 cores / 8 GiB; override has one hardened
  service per learner with distinct mounts; backup → restore round trip
  (database rows, ledger bytes, keys, workspace files); drill reverifies every
  ledger chain and the database; probe verdicts and Prometheus text; 12 students
  and 12 teacher uploads all succeed with the class settings.
- **Negative**: 24 learners or a 1 GiB workspace break the budget; CPU
  oversubscription and the host reserve are enforced; hostile learner ids
  (`../etc`, uppercase, `a/b`, 40 chars…), duplicates, empty and oversized
  rosters; tampered, missing, extra and path-escaping bundle parts; tampered
  ledger fails the drill; `..`/absolute/drive/backslash member names, symlinks,
  hardlinks, devices, FIFOs and an oversized archive refused on restore; symlink
  in storage refused at backup; non-empty target and DB-kind mismatch refused;
  PostgreSQL password never in argv; `degraded` API health and unreachable API
  are critical; students refused (403) on upload and entrant listing; leaking
  verdicts flagged.
- **Regression**: pg client major equals the `db` image major; nginx locations
  never reset server-level security headers (`add_header` inheritance); no
  `privileged`, `docker.sock`, `network_mode: host` or `seccomp=unconfined`
  in the compose file; stale `.lock` files not archived; quota walk does not
  follow symlinks; default validation quota degrades to 429, never 5xx.

## CI evidence

| Run | Commit | Result |
|---|---|---|
| 140 (`47304618472`) | `5286b1a` | `Infrastructure (P13)` success (config, 12-learner override, build of the three images, start and health, probe, lab image imports torch/ORT offline, backup + verify + drill, PostgreSQL restore into a scratch DB); **`Quality` 3.12 and 3.14 FAILED** at the Tests step |
| 141 (`47306681818`) | `1f7f2ea` | **all seven jobs success**: Quality 3.12/3.14, Infrastructure (P13), Arena PostgreSQL integration (including the two PostgreSQL pilot-class tests), Arena UI, dependency inventory, secret scan |

The run-140 failure was a bug of mine, reproduced on Linux (WSL, stdlib probe;
the CI log needs a login, so the exact failing test was not read): an absolute
POSIX SQLite URL (`sqlite+aiosqlite:////tmp/x.db`) produced an invalid
read-only URI in `backup.py`. Fixed in `1f7f2ea` (`sqlite_path` follows the
SQLAlchemy convention; `file:` URI built with `Path.as_uri()`), regression
`test_sqlite_url_forms`. It had been invisible on Windows, where the POSIX
cases skip or take another path. A full suite on Linux was not run locally.

## Findings made during the work

- The first budget run **failed** on CPU caps (2.44x with 0.5 CPU workspaces):
  workspaces were lowered to 0.3 CPU (1.84x). The test now guards it.
- The first load scenario modelled learners as `coach`; the 66 "foreign
  entrants" it reported were by design (coaches list the edition). The scenario
  was rewritten to the ADR-0013 roles: students read and are refused on
  teacher-only endpoints, the teacher uploads.

## Proposed limits (to be measured at CP13, not measurements)

`db` 512 MiB / 1 CPU · `api` 384 MiB / 1 · `runner` 1 GiB / 1.5 · `web` 64 MiB /
0.25 · workspace 384 MiB / 0.3 CPU / 256 pids / 2 GiB disk · host reserve 1 GiB.
Resident stack 1984 MiB + 12 workspaces 4608 MiB = 6592 MiB of 7168 MiB
available (576 MiB headroom); CPU caps 7.35 over 4 cores (1.84x).
A 384 MiB workspace running PyTorch training may be too small: this is the
first number to check on the real machine.

## Limits and open points

1. **Docker did not run on the implementer machine.** The CI evidence table
   covers `5286b1a`/`1f7f2ea` only; the reworked job (onboarding, 12 distinct
   packages validated to `active` under strict isolation in Compose, load, lab
   persistence, quiesced backup/restore) is **unrun** until the next CI run. If
   the 12 entrants do not become active there, the runtime blocks seccomp.
2. **CP13 physical items are open**: clean install and memory measurement on a
   4-core / 8 GiB machine, and the deployed load run (`docs/install-cpu.md` §6).
3. The in-process load test measures the API/DB path, not network, nginx or the
   serial runner; its p95 budget (5 s) is a developer-machine bound, the
   deployed bound is 2 s in the guide.
4. Disk quota is detected (`workspaces quota`), not enforced; TLS is the operator's; official
   holdout admission needs git-resolved freeze provenance the image lacks
   (operator step, P16/P18); the PGDG signing key is fetched at build time
   without a pinned hash.
5. A dump plus a later archive is not one recovery point: the guide stops the
   runner for the backup; an unquiesced backup can capture the ledger ahead of
   the DB anchor and the ADR-0013 divergence check then blocks automatic starts
   (ADR-0015 §6).
6. Workspaces were tested with `numpy`-backend stress in CI; the torch memory
   footprint of a 384 MiB lab is still the first measurement on the target.

## File hashes (SHA-256 prefix, LF-normalised)

`infra/compose.yml` `390de057c3a1d833` · `arena.Dockerfile` `362d9c0fe453c1a8` ·
`web.Dockerfile` `343bef2fe822ac31` · `lab.Dockerfile` `c614368270f5b733` ·
`nginx/default.conf` `41e9cb1dd8232a7a` · `docs/install-cpu.md` `7c5cf9e4d3da9551`.

## Secret scan

No secret in the tree: `.env.example` holds `change-me`; the compose file
requires the secrets through `${VAR:?}`; the CI job generates throwaway values
for its own run. gitleaks was not run locally (the CI `secrets` job covers the
full history).

## Recheck FAIL on `1420063` (CI run 144) - rework

CI run 144 stopped at the Docker build: the workflow made `infra/backups`
0700 for uid 10001 before BuildKit read the context (`permission denied`).
Fixes: `.dockerignore` now excludes `infra/backups`, `infra/workspaces`,
`infra/.env`, `tokens.json`, `packages`, `roster.txt`; CI and the guide create
the private backup directory only after the build. The guide now creates one
12-learner `roster.txt` in §1, reused by onboarding, workspaces and packages
(the 3-learner example is gone). Backup consistency: the guide and CI stop the
runner **and the lab containers** for the backup and restart them after
(ADR-0015 §6; snapshots left to operators). New static tests cover the
dockerignore entries, guide ordering and lab stop. Still unrun: the CI job
past the build (strict isolation in Compose, load, restore) and the 4-core /
8 GiB measurements.

### CI evidence after the rework

| Run | Commit | Result |
|---|---|---|
| 144 (`47358060019`) | `1420063` | Infrastructure failed at the Docker build (0700 backups dir in the context) |
| 145 (`47362785173`) | `83bcad1` | **all seven jobs success.** Infrastructure (P13): build, start and health, onboarding of 12 students, 12 distinct packages, 12-student load, all 12 entrants `active` (strict validation inside Compose), lab write/recreate/persistence, labstress with 3 labs, backup with runner and labs stopped, verify + drill, restore of rows and workspace files, populated database refused without `--force` |

This supersedes the "unrun" note on the reworked job. Still not measured: the
4-core / 8 GiB machine (memory, torch training in a 384 MiB lab, p95 on the
target). Step status unchanged: WAITING_INDEPENDENT_REVIEW.
