# Report — P00 Bootstrap e sanificazione

Branch: `p00-bootstrap` (from `main` @ 879401c)
Implementer: pi coding agent (bootstrap, P00)
Date: 2026-11-29

## Scope (per docs/PRD.md §4, P00)

Inizializza monorepo, ambienti Python bloccati, CI, licenze, ADR, backlog e
template prompt/review.

## What was done

- Monorepo skeleton: `src/asso/{engine,protocol,sdk,runtime,lab,bench,arena}`
  as empty placeholder packages; `web/`, `academy/`, `tests/`, `docs/`,
  `experiments/`, `infra/`, `reports/` (with placeholder READMEs).
- PRD moved to its proposed destination `docs/PRD.md` (was
  `docs/ASSO-PRD-v0.1.md`); no content was changed.
- Python package `asso` (version 0.1.0), `requires-python >= 3.12`, zero
  runtime dependencies; dev dependencies pinned exactly in
  `pyproject.toml` `[project.optional-dependencies] dev`:
  pytest==9.0.2, ruff==0.15.15, mypy==2.4.1.
- Toolchain: setuptools build backend, `src` layout, ruff (lint + format),
  mypy strict, pytest. All configured in `pyproject.toml`.
- Governance: `AGENTS.md` (common contract, statuses, branch-per-step, no
  auto-merges), `BACKLOG.md` (P00–P18, P00 = WAITING_INDEPENDENT_REVIEW),
  `docs/ADR/ADR-TEMPLATE.md` + `0001-monorepo-layout-and-tooling.md` (accepted)
  + `0002-license-selection.md` (proposed), `docs/steps/TEMPLATE.md` and
  `docs/review/TEMPLATE.md` (prompt/review templates).
- License: MIT for code (`LICENSE`); Academy course material defaulted to CC
  BY 4.0 (see ADR-0002, status Proposed).
- CI: `.github/workflows/ci.yml` — matrix 3.12/3.14: install, ruff, ruff
  format, mypy, pytest; secret scan (gitleaks); dependency inventory job.
- Tests: 8 positive/negative/regression tests (structure, versioning, secrets).

## Evidence

### Commands run (all green)

| Command | Outcome |
|---------|---------|
| `python -m venv .venv && .venv/Scripts/python.exe -m pip install -e ".[dev]"` | installed: asso==0.1.0 (editable) |
| `.venv/Scripts/python.exe -m pytest` | 8 passed |
| `.venv/Scripts/python.exe -m ruff check .` | All checks passed! |
| `.venv/Scripts/python.exe -m ruff format --check .` | 11 files already formatted |
| `.venv/Scripts/python.exe -m mypy` | Success: no issues found in 11 source files |
| `.venv/Scripts/python.exe -m pip check` | No broken requirements found |
| pyproject.toml parse (tomllib) | `name=asso version=0.1.0 requires-python=>=3.12 deps=[]` |
| CI yml parse (yaml) | jobs: quality, secrets, inventory; matrix 3.12/3.14 |
| `pip show asso` | Version: 0.1.0, License: MIT, Requires: (none) |

### Dependency inventory (from the locked dev venv)

Runtime: **zero** (engine is Python puro; no NumPy/ONNX in P00).

Dev (installed, exact pins): pytest==9.0.2, ruff==0.15.15, mypy==2.4.1.
Dev transitive: iniconfig==2.3.1, packaging==26.4, pluggy==1.7.0,
Pygments==2.21.0, ast_serialize==0.13.1, librt==0.17.0, mypy_extensions==1.2.0,
pathspec==1.1.1, colorama==0.4.6, typing_extensions==4.16.0.

### Commit & hashes

- Implementation commit: `b953cb8605aca077a8a1d269e7c31d7cb789e875`
  (`feat(p00): bootstrap monorepo, locked dev environment, CI, licenses, ADR, backlog and templates`)
- SHA-256 of selected files at HEAD `d57d4a4` (LF-normalized; see `.gitattributes`):
  - `pyproject.toml` — ea6a23b1e1a2e105d681bd48d4b61068b8ca76bb9fc6969b7cc4d118f2027e47
  - `README.md` — ed81e8506cc253593f8fc0946dbeef5ae2c1c317bf667ef24cf189dad6ae1870
  - `AGENTS.md` — c440b011de2d38606d14a4ceb72e0a10258def7a2f0d9abaa0fde4c95ed76c69
  - `BACKLOG.md` — 1090914c09e5216485a79236ec350bc5b54521ac9a6ed9354806b7d9a05b0d14
  - `LICENSE` — 6e5e2f7ee4802b62b90edcf04c50ba1676c6c37566c97e95ed7866ee2092068f
  - `.github/workflows/ci.yml` — eab7221a3dc5354f3313ee3382869e31b45ab7f12ac247a5d988e41ae2d93576
  - `.gitattributes` — 6f4d432996595b6a08a0cb12e02e8bdde37b6a25e043260681b708d33f23022e

### Secret scan (local evidence)

- CI: `gitleaks/gitleaks-action@v2` (not run yet — no remote).
- Local: test suite includes a negative repo-wide secret scan
  (`tests/test_secrets.py`); patterns built by concatenation so the test file
  itself stays clean. Result: 1 passed, no findings (see pytest output above).
- Known gap: no gitleaks run without a GitHub remote; CI should be verified
  on first push. The local scan is a proxy, not a substitute for the CI gate.

## Limits / honesty

- **CI green evidenced (2026-11-29 follow-up)**: workflow `CI` succeeded on the push
`f4d814ef8c119a3c47082c12c171924f1a7e7200` of `p00-bootstrap` (run
https://github.com/pietropassantini/asso-ai/actions/runs/46270327620) —
jobs: Secret scan ✓ · Quality (3.12) ✓ · Quality (3.14) ✓ · Dependency inventory ✓.
The branch/PR `p00-bootstrap` is pushed and CI is verifiable now.

*Pre-push limit (superseded)*: `origin` remote was added and `main` + `p00-bootstrap`
  pushed on 2026-11-29 (`origin` = https://github.com/pietropassantini/asso-ai.git).
  The workflow triggers on all branches (`.github/workflows/ci.yml`), so the push
  to `p00-bootstrap` should trigger a run of all three jobs (quality × 3.12/3.14,
  secrets, inventory). Until the green run is observed, CP00 is NOT claimed.
- `main` protection rules are not configured on the remote yet (configure
  GitHub branch protection; can't be done from this machine).
- ADR-0002 (LICENSE) is recorded as **Proposed**, pending human sign-off;
  code in this branch is MIT; Academy course materials are not yet added.
- gitleaks ref in CI is pinned to a major-version action tag (`@v2`) — not a
  commit SHA — SHA-pinning recommended for production use.
- ADR-0001 records a `py.typed` marker deliberately deferred (package is empty).

## Note on commit hash

The implementation-commit hash in this file (`b953cb8`) was recorded before this
report existed; the report file self-references nothing about itself. Final
state of the branch = the commits listed above.

## Status

- Step status: **WAITING_INDEPENDENT_REVIEW** (see BACKLOG.md).
- This report is evidence for review, not a PASS. Independent review is
  **required** before merge. FAIL = blocking findings and no automatic merge.
