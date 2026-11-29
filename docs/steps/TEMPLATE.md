# P<NN> — <step title> {step template}

Use this template for every step. A step is content-complete only when every
box below is checked and `reports/<step>.md` is committed.

## Step

| Field | Value |
|-------|-------|
| ID | P<NN> |
| Title | <step title> |
| Status | IN_PROGRESS / WAITING_INDEPENDENT_REVIEW / APPROVED / DONE |
| Depends on | — (see BACKLOG.md) |
| PRD section | docs/PRD.md §4 P<NN> |

## Prompt (agent)

```
<!-- common contract -->
Read the PRD, AGENTS.md, ADR and backlog; verify dependencies and commits;
implement only the assigned step; add positive, negative and regression
tests; run the test suite, lint and type check; record commands, outcomes,
hashes and limits in reports/<step>.md; update the backlog; do not declare
PASS without evidence; stop in WAITING_INDEPENDENT_REVIEW.
<!-- end common contract -->
[step objective]
```

## Acceptance / checkpoint

- [ ] PRD/checkpoint box: CP<NN> — <checkpoint text from docs/PRD.md §4 P<NN>>.
- [ ] No scope drift: only files in the step's scope are added.

## Commands to run (must all be green to submit)

```bash
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m ruff format --check .
.venv/Scripts/python -m mypy
```

## Evidence & report

- `reports/<P<NN>>-<slug>.md` committed, containing: commands run with
  outcome, dependency inventory, secret-scan evidence, hash/commit references,
  limits, and a clear statement that PASS is NOT declared without review.

## Review

- Prepare `docs/review/TEMPLATE.md`-conform evidence; leave `Status`
  `WAITING_INDEPENDENT_REVIEW` in BACKLOG.md and do not merge.
