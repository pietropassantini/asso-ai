# P13 — Infrastruttura e laboratori · implementation report

Branch `p13-infra` (base `main` @ `29e3994`). Status
**WAITING_INDEPENDENT_REVIEW**. PASS is **not** declared: it needs an independent
review, the physical CP13 measurements below and a human sign-off on ADR-0015
(Proposed). The changes are in the working tree of the branch, uncommitted.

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

No change to `src/asso`, the API, protocol or any frozen contract.

## Commands and outcomes (Windows 11, Python 3.14.0)

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m pytest` (full) | **1272 passed, 12 skipped, 0 failed** (counted from the progress output: `-q` is set twice by `addopts`, so no summary line is printed) |
| `pytest tests/test_infra_*.py tests/test_arena/test_arena_pilot_class.py` | all pass; the pilot-class file repeated 3× with no flake |
| `ruff check .` | All checks passed |
| `ruff format --check .` | 190 files already formatted |
| `mypy` | no issues in 172 source files |
| Docker / compose | not run locally (`docker` not installed); run by CI, see "CI evidence" |
| PostgreSQL tests (`arena_postgres`) | skipped locally (no database); run by the CI `arena` job, which now also picks up the two PostgreSQL pilot-class tests |

Previous baseline (P12): 1182 passed / 10 skipped. This step adds **91 tests**
(budget 18, workspaces 16, health 10, backup 23, files 19, pilot class 5, of
which 2 are `arena_postgres` and deselected by the default `addopts`). The two
new skips are the Docker validation test (no `docker`) and the POSIX-only
bundle-mode test (Windows).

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

1. **Docker did not run on the implementer machine**; the CI job `infra` ran
   it (see "CI evidence"). It does **not** exercise strict isolation inside the
   container: no validation job or tournament is executed there, so the
   container runtime's seccomp behaviour with the runner is still unverified
   (first thing to check on the reference machine: upload a package and see it
   validated, not failed with "strict isolation unavailable").
2. **CP13 physical items are open**: clean install and memory measurement on a
   4-core / 8 GiB machine, and the deployed load run (`docs/install-cpu.md` §6).
3. The in-process load test measures the API/DB path, not network, nginx or the
   serial runner; its p95 budget (5 s) is a developer-machine bound, the
   deployed bound is 2 s in the guide.
4. Disk quota is checked, not kernel-enforced; TLS is the operator's; official
   holdout admission needs git-resolved freeze provenance the image lacks
   (operator step, P16/P18); the PGDG signing key is fetched at build time
   without a pinned hash.
5. A backup racing an official run can capture the ledger one entry ahead of
   the DB anchor; the ADR-0013 divergence check blocks automatic starts until
   reconciled (ADR-0015 §6).

## File hashes (SHA-256 prefix, LF-normalised)

`infra/compose.yml` `390de057c3a1d833` · `arena.Dockerfile` `362d9c0fe453c1a8` ·
`web.Dockerfile` `343bef2fe822ac31` · `lab.Dockerfile` `c614368270f5b733` ·
`nginx/default.conf` `41e9cb1dd8232a7a` · `docs/install-cpu.md` `7c5cf9e4d3da9551`.

## Secret scan

No secret in the tree: `.env.example` holds `change-me`; the compose file
requires the secrets through `${VAR:?}`; the CI job generates throwaway values
for its own run. gitleaks was not run locally (the CI `secrets` job covers the
full history).
