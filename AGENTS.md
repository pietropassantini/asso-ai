# AGENTS.md — AGENTS and governance contract

This file is the operating contract for every agent working in this monorepo.
Read it before any step. The PRD (`docs/PRD.md`) is the source of truth for
scope, traceability and acceptance criteria.

## Mission

Build the ASSO AI Championship project: a professional 80-hour course for
programmers without ML background. Each learner builds an original decision
model, trains it, exports it and races it in tournaments. No promise of
reaching human-expert level — the course values understanding and method.

## Governance (PRD §3)

- Statuses: `TODO → IN_PROGRESS → WAITING_INDEPENDENT_REVIEW → APPROVED → DONE`;
  `BLOCKED` for impediments.
- **One agent implements, another verifies independently.** The implementer
  never self-approves.
- Human sign-off is required for scope changes, contracts, thresholds and
  releases.
- Branch per step (`p00-bootstrap`, `p01-rules`, …). `main` is protected.
  Merge only after an independent review PASS. No automatic merges on FAIL.
- No secrets in the repository. `.env` and friends are gitignored.

## Common contract (precedes every step prompt)

> Read the PRD, AGENTS.md, ADRs and the backlog; verify dependencies and
> commits; implement only the assigned step; add positive, negative and
> regression tests; run the test suite, lint and type check; record commands,
> outcomes, hashes and limits in `reports/<step>.md`; update the backlog; do
> not declare PASS without evidence; stop in `WAITING_INDEPENDENT_REVIEW`.
> The reviewer repeats the tests, verifies requirements and risks, records
> PASS/FAIL with blocking findings. No automatic merge on FAIL.

## Rules

- Work only on the assigned step. Do not sneak in scope from other steps.
- Every step ships positive, negative and regression tests.
- Every step produces `reports/<step>.md` with commands, outcomes, hashes and
  limits (see `docs/steps/TEMPLATE.md`).
- Never declare PASS without evidence. Evidence lives in `reports/<step>.md`.
- Stop in `WAITING_INDEPENDENT_REVIEW` after implementation.

## Reproducibility

- Python ≥ 3.12. Dev dependencies are pinned exactly in `pyproject.toml`
  (`[project.optional-dependencies] dev`). No unpinned or unverified
  dependencies.
- Lint/format (ruff), strict type check (mypy) and tests (pytest) must all be
  green before a step is submitted for review.

## Repo layout

`src/asso/{engine,protocol,sdk,runtime,lab,bench,arena}/` — core packages
`web/` (Angular arena UI) · `academy/` (course material) · `tests/` ·
`docs/` (PRD, ADR, steps, review) · `experiments/` · `infra/` · `reports/`.

Empty placeholder directories are content-free scaffolds introduced by the
P00 bootstrap; each is implemented by its own step and fails the structure
test if it drifts into unexpected content.
