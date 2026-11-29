# P01 — Regolamento e specifiche

| Field | Value |
|-------|-------|
| ID | P01 |
| Title | Regolamento e specifiche |
| Status | WAITING_INDEPENDENT_REVIEW |
| Depends on | P00 |
| PRD section | docs/PRD.md §4 P01 |

## Acceptance / checkpoint

- [ ] CP01: Fixture con prese multiple, priorità pari valore, primiera, ultima
      presa e pareggi — **DRAFT, in attesa di approvazione esperto** (gate PRD §7)
- [ ] `rules_version` congelata: **NON ancora** — richiede approvazione umana
- [ ] No scope drift: solo `docs/rules/001-scopone-rules.md`,
      `docs/rules/fixtures/fixtures.json`, `tests/test_fixtures.py`,
      `docs/steps/P01-rules.md`, `reports/P01-rules.md`, `BACKLOG.md`,
      `docs/steps/TEMPLATE.md` (no modifiche)

## Commands to run (must all be green to submit)

```bash
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m ruff format --check .
.venv/Scripts/python -m mypy
```

## Evidence & report

- `reports/P01-rules.md` committed, with commands, outcomes, limits.

## Review

Leave `Status` `WAITING_INDEPENDENT_REVIEW` in BACKLOG.md and do not merge.
