# infra/

Deployment of the ASSO laboratories on one 4-core / 8 GiB machine (step P13,
ADR-0015). Installation guide: [`docs/install-cpu.md`](../docs/install-cpu.md).

| Path | Purpose |
|---|---|
| `compose.yml` | db (PostgreSQL 16), migrate, api, runner, web; `ops` profile: backup |
| `compose.workspaces.yml` | generated, gitignored: one hardened lab container per learner |
| `docker/arena.Dockerfile` | API, migrations, runner, admin and backup tools (one image) |
| `docker/web.Dockerfile` | Angular build served by unprivileged nginx |
| `docker/lab.Dockerfile` | learner lab: NumPy, PyTorch CPU, ONNX Runtime, no network |
| `nginx/default.conf` | same-origin ingress, body/rate limits, security headers |
| `.env.example` | the three values to set (two secrets, one path) |
| `tools/budget.py` | memory/CPU budget model for the reference machine |
| `tools/workspaces.py` | roster → compose override; per-workspace disk quota |
| `tools/backup.py` | create / verify / restore / drill backup bundles |
| `tools/healthcheck.py` | monitoring probe, exit code 0/1/2, Prometheus textfile |
| `tools/loadtest.py` | 12-learner concurrency scenario (library + CLI) |

The tools use only the standard library (plus `httpx` for the load test) and
run as `python -m infra.tools.<name>` from the repository root.
