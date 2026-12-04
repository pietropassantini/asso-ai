# P13 independent review — FAIL

Reviewed `4dcf341f0c84f6c41528d2f99561b1857b31b252` on 2026-12-04. Base `29e3994`, implementation `5286b1a`, SQLite fix `1f7f2ea`. P07, P11 and P12 are DONE in the base. ADR-0015 remains Proposed.

## Blocking findings

### B1 — The clean-install guide cannot provision the first class

[`docs/install-cpu.md:16–20,38–51`](../install-cpu.md#1-preparazione) generates an environment secret and passes it as `provision --admin-token`. [The CLI](../../src/asso/arena/admin.py#L50) authenticates that argument as an existing Arena principal. The value in the environment does not create one. On a fresh disposable SQLite database, this flow exited 1 with `AuthenticationRequired: malformed bearer credential`. Document the supported first-admin bootstrap and test the guide's onboarding sequence against the stack. The Compose job currently checks health and stops short of provisioning a class.

### B2 — The deployed load CLI submits one package identity twelve times

[`infra/tools/loadtest.py:194–206`](../../infra/tools/loadtest.py#L194) maps every learner to the bytes from one `--package`. Arena deduplicates on package SHA-256, whereas [the integration test](../../tests/test_arena/test_arena_pilot_class.py#L53) supplies a different package per learner. I ran the deployed CLI's package mapping against the real ASGI app with a disposable SQLite database, 12 student principals and a coach. The result was 1 accepted upload, 11 server errors, 1 entrant row and 1 validation job. Even idempotent 202 responses for an already-known hash cannot prove 12 distinct ingestions. Make the CLI require 12 distinct student identities and packages for CP13. Check successful reads, 12 distinct accepted ingestions and the corresponding jobs for the full-capacity case. Keep the 429 quota scenario as a separate test.

### B3 — Generated workspace is read-only to the lab UID on an ordinary Linux install

[`infra/tools/workspaces.py:85–97,147–153`](../../infra/tools/workspaces.py#L147) bind-mounts directories created by the invoking host user and runs the lab as UID/GID 10001. The generator created `1000:1000`, mode `0755` in the review environment. UID 10001 has no write bit on that directory and the installation guide has no ownership step for workspaces. Define permissions for the lab and backup reader, then exercise write, container recreation and file persistence with the generated Compose override. CI validates only its syntax and imports modules from a standalone lab image.

### B4 — PostgreSQL restore can overwrite database objects without explicit confirmation

[`infra/tools/backup.py:289–326`](../../infra/tools/backup.py#L289) checks storage/workspace filesystem targets, then invokes `pg_restore --clean --if-exists` even with `force=False` and before checking the storage archive's member constraints. An existing database with a fresh storage path bypasses the advertised confirmation. Guard the database target before any changes, validate archives before touching the database, and use transactional PostgreSQL restore where applicable. Add a disposable target test with existing content that proves the default refusal leaves it intact. The clean-install guide also makes the host backup directory private to UID 10001, then invokes host-side verify as the ordinary operator, which cannot traverse it. Use a consistent identity for verify/drill and demonstrate recovery of persisted workspace files as well as the database and Arena storage.

## ADR-0015

Compose for one machine, same-origin ingress and delegated TLS, a serial unprivileged runner, and local labs are coherent decisions for a pilot. Keep the resource caps provisional pending measurements. Clarify that the disk check detects exceeded quotas, with the operator responsible for enforcement. Remove the assertion that CI verifies seccomp with TSYNC inside the Compose runner: the infrastructure job starts the stack and checks health, but submits no validation or tournament job. The separate Arena integration job exercises strict isolation outside this deployment. Align the backup decision with the restore guard and state that a database dump plus a later filesystem archive is not a single recovery point. If an official run may overlap backup, demonstrate the recovery path or require quiescence.

## Evidence and gate

- Focused Linux tests: **89 passed, 1 skipped, 2 deselected**. Docker unavailable locally. Ruff lint/format, mypy (172 files) and Git whitespace checks passed.
- [CI run 142 on the reviewed head](https://github.com/pietropassantini/asso-ai/actions/runs/47309261631): all seven jobs passed, including infrastructure and PostgreSQL integration. Its scratch restore counts schema tables. The deployed test still needs real populated restore evidence and a validation job completed in strict isolation inside Compose.
- Clean install and deployed load on a Linux 4-core / 8 GiB machine remain pending. Record training process exit status, peak memory and OOM events for the 12 actual training commands, in addition to container status. No deployed timings are claimed.

CP13 remains open. Fix the acceptance paths, rerun the independent checks and record the hardware measurements before requesting human sign-off on ADR-0015.
