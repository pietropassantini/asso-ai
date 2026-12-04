# ADR-0015 — Infrastructure and laboratories (P13)

Status: Accepted (human sign-off 2026-12-04, after independent recheck PASS reported on `83bcad1`; resource caps remain provisional until measured on the 4-core / 8 GiB target)
Date: 2026-12-04

## Context

PRD §4 P13: Docker images, persistent workspaces, quotas, backup, monitoring and
a CPU installation guide; CP13: clean install on a 4-core / 8 GiB machine,
restore drill, concurrency test for the proposed pilot class of 12 learners.
ADR-0008 left TLS/ingress to P13, ADR-0014 left same-origin deployment to P13,
ADR-0013 requires strict isolation (Linux seccomp) for validation and plays and
treats holdout keys and ledgers as local secrets.

No Docker daemon was available where this step was implemented: images and the
compose stack are verified by static tests here and built/run by the CI job
`infra`, which (after the independent review FAIL) also runs the guide's
onboarding, a 12-package/12-student load, the lab persistence path and the
backup/restore recovery of database, storage and workspace files. The 4-core / 8 GiB acceptance run is a physical measurement that this
step prepares (guide §6) but cannot perform.

## Decision

1. **Three images, one compose file.** `asso-arena` (API, migrations, runner,
   admin, backup tools; Python 3.12-slim, `.[arena,runtime]`, pinned by
   `pyproject.toml`, non-root uid 10001, PostgreSQL 16 client from the signed
   PGDG repository so `pg_dump` is never older than the server), `asso-web`
   (Angular production build, `nginx-unprivileged`), `asso-lab` (`.[lab,runtime]`
   with the CPU-only torch wheel). Services: `db`, `migrate` (one-shot), `api`,
   `runner`, `web`; profile `ops` adds `backup`; profile `labs` adds learner
   workspaces. All resident services: `cap_drop: ALL`, `no-new-privileges`,
   read-only root (except `db`), finite memory without swap, CPU cap and pids
   limit, rotated logs.
2. **Network.** Only `web` publishes a port, on loopback by default
   (`WEB_BIND`). nginx serves the UI and proxies `/api/` and `/health` to
   `api`: same origin, no CORS (ADR-0014). `backend` is a Docker `internal`
   network: `db` and `runner` have no route out. **TLS is terminated by an
   operator-provided reverse proxy in front** (guide §2); the stack itself
   speaks HTTP and is documented as unsafe to expose directly. nginx caps the
   body at 22 MiB (21 MiB archive + overhead), rate-limits `/api/`, and sets
   security headers.
3. **The runner stays unprivileged.** Strict isolation installs its own seccomp
   filter and fails closed when it cannot (ADR-0007/0013); the compose file does
   not use `privileged` or `seccomp=unconfined`, and a test forbids both. If a
   container runtime blocks `seccomp(2)`, validation fails with "strict
   isolation unavailable" rather than degrading.
4. **Resource budget (proposed, to be measured).** `db` 512 MiB / 1 CPU, `api`
   384 MiB / 1, `runner` 1 GiB / 1.5 (parent plus one 512 MiB worker),
   `web` 64 MiB / 0.25, each workspace 384 MiB / 0.3 CPU / 256 pids / 2 GiB
   disk, 1 GiB reserved to the host. Memory limits are hard, so the sum must
   fit in RAM: 12 workspaces leave ~576 MiB of headroom, 24 do not (both
   asserted by `tests/test_infra_budget.py`). CPU limits are caps, so they may
   oversubscribe the cores up to 2x (the pilot configuration uses 1.84x).
5. **Persistent workspaces and quotas.** One container per learner generated
   from a roster; `/workspace` is a bind mount of `infra/workspaces/<id>`,
   no network, read-only root, `tmpfs` `/tmp`. Learner ids are validated
   (`^[a-z][a-z0-9-]{1,30}[a-z0-9]$`, at most 24) because they become container
   names and paths. The lab runs as `LAB_UID:LAB_GID` (10001) and must own its
   directory: `workspaces verify` is the gate (exit 1 with the `chown` to run).
   Docker has no portable volume size limit, so the **disk quota is only
   *detected* by an operator-run check** (`workspaces quota`, exit 1 when over,
   also reported by the health probe); *enforcing* it (cron plus action on the
   learner) is the operator's job, not the kernel's.
   Application quotas are the existing ADR-0013 ones; the compose file sets the
   validation queue to 12 for the class (the runner stays serial).
6. **Backup.** `infra/tools/backup.py` writes a bundle: `pg_dump -Fc` (or a
   SQLite online backup for local databases), `storage.tar.gz` (ledgers and
   holdout keys — secrets, so `0700`/`0600`), optional `workspaces.tar.gz`,
   `manifest.json` (per-part `taken_utc` and a `recovery_point` window) and
   `SHA256SUMS`. Passwords reach `pg_*` through `PGPASSWORD`, never argv. The
   tool refuses to run while a ledger lock is held and never leaves a partial
   bundle. **A dump plus a later filesystem archive is not a single recovery
   point**; the runner and every lab container (the writers of ledgers, job rows
   and workspace files) must be stopped for the backup and restarted after
   (guide §4), which the CI job does. Snapshots would remove the downtime and
   are left to operators whose filesystem offers them. Restore performs every guard
   (checksums, file list, non-empty database or directory without `--force`,
   hostile-archive rules of the `.asso` reader) *before* any destructive step,
   restores the database in one transaction (`--single-transaction`; `--clean
   --if-exists` only with `--force`) and the **drill** re-verifies every ledger
   hash chain. All of it runs in the container, so the bundle owner is
   consistently uid 10001. The CI job proves recovery of database rows and of
   workspace files, and that a populated database is refused without `--force`.
7. **Monitoring** is a probe, not a stack: `healthcheck.py` returns a JSON
   verdict with Nagios-style exit codes and optional Prometheus textfile
   output (API incl. DB-degraded, web, disk, backup age, workspace quotas,
   memory). No new daemon, no credentials, no secrets in the probe.
8. **Concurrency evidence.** `tests/test_arena/test_arena_pilot_class.py` runs
   12 `student` principals (repeated reads, forbidden upload/listing) and 12
   concurrent teacher uploads of **12 distinct packages** at once, on SQLite
   always and on PostgreSQL in the CI job: no 5xx, only documented statuses,
   every student refused on teacher-only endpoints, exactly one entrant and one
   validation job per accepted upload, 429 back-pressure with the stock quota.
   `loadtest.py` runs the same scenario against a deployed stack (requires 12
   students, distinct packages from `demo_packages.py`, reads counted in the
   p95), and `labstress.py` measures concurrent lab training (exit status,
   peak memory, OOM). The CI job waits for the 12 entrants to become `active`,
   which also demonstrates strict isolation (seccomp + TSYNC) on a standard
   Linux runner inside Compose.
9. **Amendments to `src/asso/arena` (review B1/B2).** The API refuses to start
   with an admin bootstrap token that does not start with `asso_` and carry at
   least 32 further characters (the authenticator could never accept it, and a
   short one is guessable); and concurrent identical uploads are idempotent via
   a savepoint around the unique SHA-256 constraint instead of a 500. Both are
   covered by tests; neither changes a public contract.
10. **First-admin bootstrap** is documented and tested as the supported path:
    API startup stores the verifier of `ARENA_ADMIN_BOOTSTRAP_TOKEN`; `onboard`
    drives `python -m asso.arena.admin` with it (guide §2, CI step).

## Alternatives considered

- **Kubernetes / Swarm**: out of proportion for one machine and a 12-learner
  class; compose is what an instructor can operate.
- **Prometheus + Grafana + cAdvisor in the stack**: ~500 MiB of RAM the budget
  does not have; a probe with a textfile output integrates with a monitoring
  system the organisation already runs.
- **JupyterLab in the lab image**: not pinned in `pyproject.toml` (AGENTS:
  no unpinned dependencies) and it would need network access; the lab is a CLI
  workspace until P14 decides the delivery of notebooks.
- **Docker volume quotas (`--storage-opt size`, XFS project quotas)**:
  filesystem- and driver-specific; documented as optional hardening, not relied on.
- **WAL archiving / PITR**: heavier than a class warrants; nightly dumps plus
  the restore drill meet the RPO the PRD implies. Revisit for P16.
- **Running the backup tool from the host only**: would require publishing the
  database port; the `ops` profile keeps it on the internal network.

## Consequences

- New directories/files: `infra/` content (not a Python package of `src/asso`),
  `docs/install-cpu.md`, CI job `infra`; the only `src/asso` changes are the two
  amendments of decision 9; no change to the protocol or any frozen contract.
  The structure test still passes.
- CP13 is **not** closed by this step: the 4-core / 8 GiB clean-install,
  measured memory and the deployed load run (guide §6) are the human gate. If
  the measurements contradict the budget, the numbers change, not the method.
- The resource caps stay **provisional** until measured on the target machine.
- Open limits: TLS is the operator's; official holdout admission needs
  `git`-resolved freeze provenance (`record-freeze`) which the image does not
  contain — an operator step for P16/P18; disk quotas are checked, not enforced
  by the kernel (only detected); certified isolation depends on the container
  runtime allowing `seccomp(2)` + `TSYNC` (exercised by the CI `infra` job's
  strict validation of 12 entrants on a standard GitHub runner, not on other
  runtimes); the PGDG key is fetched at build time and not pinned by hash.
