# ADR-0001 — Monorepo layout and tooling

Status: Accepted
Date: 2026-11-29

## Context

P00 (Bootstrap e sanificazione) inizializza il monorepo `asso`. Le specifiche
(PRD §2, §3, §4) richiedono un layout `src/asso/{engine,protocol,sdk,runtime,
lab,bench,arena}`, `web/`, `academy/`, `tests/`, `docs/`, `experiments/`,
`infra/` e i file di governance `AGENTS.md`, `BACKLOG.md`, `docs/ADR/`,
`docs/steps/`, `reports/`.

## Decision

- Layout: monorepo con `src/asso/` come package installabile (`pip install -e .`),
  `python >= 3.12`. Le sotto-cartelle in `src/asso/` sono placeholder vuoti in
  P00, implementati dai step P02..P11.
- Build: setuptools with `package-dir = {"" = "src"}` and a
  `setuptools.packages.find` scoped to `src/`. Hatchling was considered and
  set aside: setuptools is already available and supported here, and pulling
  in an extra build backend is not warranted for an empty package.
- QA chain: ruff (lint + format, `target-version = py312`, linee ≤ 100 caratteri),
  mypy (strict), pytest (`testpaths = tests/`).
- Dep runtime: nessuna dipendenza runtime in P00 (engine Python puro; NumPy/ONNX
  in P05). Dev deps exact-pinned: pytest==9.0.2, ruff==0.15.15, mypy==2.4.1.
- CI: GitHub Actions in `.github/workflows/ci.yml` — matrix 3.12/3.14, install,
  ruff (lint + format), mypy, pytest, secret scan (gitleaks), inventario
  dipendenze. Nessun remote configurato al momento della redazione: la CI deve
  essere fatta verde sul primo push.
- `main` protetto lato GitHub (non reimplementabile in locale); branch per
  step (`p00-bootstrap`); merge solo dopo review indipendente.

## Alternatives considered

- Layout flat (root-level package): rejected — hides the intended module map
  in a single directory root, obscures the package boundaries, and is not
  followed by the PRD's monorepo layout.
- hatchling as build backend: considered, but it adds an external build-backend
  dependency that setuptools does not need, and it offers no practical
  advantage for a small empty package.
- PEP 561 `py.typed` marker: not added in P00 (the package is empty and has
  no consumers); add it in a later step if the package is imported by other
  repositories.

## Consequences

- Il package installato è vuoto: i test di bootstrap verificano struttura e versioning.
- CI non eseguibile localmente su una macchina senza remote github; i comandi CI
  sono identici ai comandi locali e devono essere verificati sul primo push.
- Qualsiasi cambio di toolchain/layout richiede una nuova ADR + approvazione umana.
