# P01 — Regolamento e specifiche

| Field | Value |
|-------|-------|
| ID | P01 |
| Title | Regolamento e specifiche |
| Status | WAITING_INDEPENDENT_REVIEW (gate esperto attraversato; atteso re-check review) |
| Depends on | P00 |
| PRD section | docs/PRD.md §4 P01 |

## Acceptance / checkpoint

- [x] CP01: Fixture con prese multiple, priorità pari valore, combinazioni,
      scope (incluse scope finali), ultima mossa, carte residue, primiera e
      pareggi — **APPROVATE dal gate esperto il 2026-11-29 (ADR-0003)**.
      Ogni fixture partiziona esattamente le 40 carte uniche del mazzo
      italiano (Denari/Coppe/Spade/Bastoni, A–7 + Fante/Cavallo/Re) e le sue
      attese sono machine-checkable.
- [x] `rules_version` congelata: **`scopone-0.1.0`** (sign-off esperto
      2026-11-29, ADR-0003; modifiche future = nuova versione + ADR +
      approvazione umana).
- [ ] Merge: **in attesa del PASS del re-check della review indipendente**
      (`docs/review/P01-rules.md`, verdetto FAIL su ff5d9b7).
- [x] No scope drift: solo `docs/rules/001-scopone-rules.md`,
      `docs/rules/fixtures/fixtures.json`, `tests/test_fixtures.py`,
      `docs/steps/P01-rules.md`, `reports/P01-rules.md`, `BACKLOG.md`,
      `docs/ADR/0003-scopone-rules-approval.md`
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
rilavorazione corregge tutti i rilievi bloccanti e non bloccanti. Gate
esperto attraversato il 2026-11-29 (ADR-0003): fixture approvate,
`rules_version` congelata. Lo stato resta `WAITING_INDEPENDENT_REVIEW` in
attesa del re-check del revisore; nessun merge finché non registra PASS.
