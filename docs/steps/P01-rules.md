# P01 — Regolamento e specifiche

| Field | Value |
|-------|-------|
| ID | P01 |
| Title | Regolamento e specifiche |
| Status | APPROVED (review PASS + sign-off esperto 2026-11-29; merge su main) |
| Depends on | P00 |
| PRD section | docs/PRD.md §4 P01 |

## Acceptance / checkpoint

- [x] CP01: Fixture con prese multiple, priorità pari valore, combinazioni,
      scope (incluse scope finali), ultima mossa, carte residue, primiera,
      pareggi e fine partita — **APPROVATE dal gate esperto il 2026-11-29
      (ADR-0003; FIX-009 aggiunta post-approvazione su richiesta della
      review R4)**. Ogni fixture partiziona esattamente le 40 carte uniche
      del mazzo italiano (Denari/Coppe/Spade/Bastoni, A–7 +
      Fante/Cavallo/Re) e le sue attese sono machine-checkable.
- [x] `rules_version` congelata: **`scopone-0.1.0`** (sign-off esperto
      2026-11-29, ADR-0003; modifiche future = nuova versione + ADR +
      approvazione umana).
- [x] Merge: review re-check **PASS** (R1–R5 corretti prima del merge) +
      sign-off esperto → **APPROVED**, merge su `main`.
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

Prima review: **FAIL** (B1–B6, N1–N6). Rilavorazione → re-check
indipendente: **PASS** (commit 2a7c33a, con simulazione di riferimento e
mutation check; rilievi non bloccanti R1–R5 corretti prima del merge).
Gate esperto: sign-off 2026-11-29 (ADR-0003) — fixture approvate,
`rules_version` congelata `scopone-0.1.0`. Entrambi i gate attraversati →
**APPROVED** e merge su `main`.
