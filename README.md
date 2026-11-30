# ASSO AI Championship

A professional 80-hour course (10 days × 8 hours) for programmers without ML
background. Each learner builds an original decision model for the scientific
scope, trains it, exports it and races it in tournaments — with no promise of
reaching human-expert level. The course evaluates understanding and method,
beyond raw play strength. See `docs/PRD.md` for the full product requirements.

## Repository layout

```
src/asso/{engine,protocol,sdk,runtime,lab,bench,arena}/  # core code (packages)
web/        # Arena UI (Angular)                          — step P12
academy/    # Course content (10 days of material)        — steps P14/P15
tests/      # pytest suite
docs/       # PRD, ADR/, steps/, review/
experiments/# research artefacts (not shipped)
infra/      # Docker / CI / rollout (step P13)
reports/    # per-step evidence reports (committed)
```

## Workflow (per PRD §3)

Each step follows: `TODO → IN_PROGRESS → WAITING_INDEPENDENT_REVIEW →
APPROVED → DONE` (`BLOCKED` for impediments). One agent implements, another
verifies independently. Merge only after an independent review PASS and human
sign-off of scope/contracts/thresholds. Branches are per-step
(`p00-bootstrap`, `p01-rules`, …); main is protected; no secrets in the repo.

See `AGENTS.md` for the common contract and `BACKLOG.md` for the roadmap.

## Dev environment

Requires Python ≥ 3.12 (current dev setup: 3.14).

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"    # dev deps pinned in pyproject.toml
.venv/Scripts/python -m pytest                      # test suite
.venv/Scripts/python -m ruff check .                 # lint
.venv/Scripts/python -m ruff format --check .        # format
.venv/Scripts/python -m mypy                         # type check (strict)
```

## CLI and REST server (P06)

```bash
asso inspect model.asso                 # declared facts only, no inference
asso validate model.asso --json        # parity + isolated smoke hand
asso play --seat 1 --opponents classic # one hand, stdin for the client seat
asso match --team-a model.asso --team-b classic --seed 1
asso bench model.asso --observations 64  # latency only, no strength claim
asso serve --token "$ASSO_API_TOKEN" --port 8765
```

`serve` exposes `/health` (public), `/v1/metrics`, `/v1/sessions[/{id}]`,
`/v1/sessions/{id}/decision`, `/v1/sessions/{id}/reset` and
`/v1/inference/score`, all behind a static bearer token with per-session and
per-request quotas. Models run only in the P05 isolated worker (strict on
Linux; `--diagnostic` elsewhere is never certified). Sessions live in memory:
the Arena's persistent backend is P11. `serve` is for local/didactic use;
expose it only behind a reverse proxy that terminates TLS and limits
connections and request-header reads. Contracts:
`docs/ADR/0008-cli-and-rest-server.md`.

## License

MIT for code (see `LICENSE`); Academy course materials default to CC BY 4.0
(see `docs/ADR/0002-license-selection.md`).
