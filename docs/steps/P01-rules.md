# P01 — Regolamento e specifiche

| Field | Value |
|-------|-------|
| ID | P01 |
| Title | Regolamento e specifiche |
| Status | WAITING_INDEPENDENT_REVIEW (re-check dopo rilavorazione FAIL) |
| Depends on | P00 |
| PRD section | docs/PRD.md §4 P01 |

## Acceptance / checkpoint

- [ ] CP01: Fixture con prese multiple, priorità pari valore, combinazioni,
      scope (incluse scope finali), ultima mossa, carte residue, primiera e
      pareggi — **DRAFT, in attesa di approvazione esperto** (gate PRD §7).
      Ogni fixture partiziona esattamente le 40 carte uniche del mazzo
      italiano (Denari/Coppe/Spade/Bastoni, A–7 + Fante/Cavallo/Re) e le sue
      attese sono machine-checkable.
- [ ] `rules_version` congelata: **NON ancora** — richiede approvazione umana.
- [ ] No scope drift: solo `docs/rules/001-scopone-rules.md`,
      `docs/rules/fixtures/fixtures.json`, `tests/test_fixtures.py`,
      `docs/steps/P01-rules.md`, `reports/P01-rules.md`, `BACKLOG.md`
      (`docs/steps/TEMPLATE.md` non modificato).

## Commands to run (must all be green to submit)

```bash
.venv/Scripts/python -m pytest
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m ruff format --check .
.venv/Scripts/python -m mypy
```

## Evidence & report

- `reports/P01-rules.md` committed, with commands, outcomes, hashes and
  limits; includes the mapping of the FAIL-review findings (B1–B6, N1–N6)
  to the rework.

## Review

Prima review (`docs/review/P01-rules.md`): **FAIL** (gioco sbagliato,
fixture invalide, lint rosso, attestazioni non riproducibili). La
rilavorazione corregge tutti i rilievi bloccanti e non bloccanti; lascia lo
stato `WAITING_INDEPENDENT_REVIEW` in BACKLOG.md e non effettuare merge.
