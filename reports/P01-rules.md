# Report — P01 Regolamento e specifiche

Branch: `p01-rules` (from `main` @ 50a8bb6)
Implementer: pi coding agent (P01)
Date: 2026-11-29

## Scope (per docs/PRD.md §4, P01)

Formalizza variante, punteggi, turni, casi limite e contratti; crea fixture
manuali da far approvare a un esperto.

## What was done

- `docs/rules/001-scopone-rules.md` — specifica DRAFT dello Scopone:
  material (4 semi × 10 ranghi, Assi valore 14 DRAFT), teams (1,3) vs (2,4),
  mazziere iniziale pos. 1, follow suit per semi iniziale, presa = valore più
  alto dello semi iniziale, pari valore con prevalenza temporale (DRAFT),
  primiera +5 alla prima presa (DRAFT), pareggio = 0 punti, fine smazzata dopo
  10 prese, carte residue = nessuna. Sezioni contrassegnate DRAFT: valore
  Asso; bonus primiera; prevalenza pari valore; premi velocità/match-point (P10).
- `docs/rules/fixtures/fixtures.json` — 6 fixture manuali (multiple_captures,
  equal_value_priority, primiera, last_move, tie, residue), tutte DRAFT,
  owner `expert-approval-pending`.
- `tests/test_fixtures.py` — 8 test positivi/negativi/regressione (validità
  struttura, uniqueness/pinning degli ID, expected non vuoto, almeno 1 categoria
  valida).
- `docs/steps/P01-rules.md` — acceptance criteria + checkpoint.
- `BACKLOG.md` — P01 → WAITING_INDEPENDENT_REVIEW.

## Evidence

### Commands (all green)

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m pytest` | 20 passed (12 pre-existing + 8 nuovi) |
| `.venv/Scripts/python -m ruff check .` | All checks passed! |
| `.venv/Scripts/python -m ruff format --check .` | 13 files already formatted (10 pre-existing + 1 new) |
| `.venv/Scripts/python -m mypy` | Success: no issues found in 12 source files |

### SHA256 (snapshot)

- `docs/rules/001-scopone-rules.md` → `8fb4a0db1ae2e0953138fc23eb662bff573380a3b152b45f3a59c91de8850f33`
- `docs/rules/fixtures/fixtures.json` → `8ab872ce1c4711ea9d00916f0e4f2ec4cec35357f4122df7da0c371281a0a9b5`
- `tests/test_fixtures.py` → `2d8e47c3d7ffe10b46394b9fb964a06fffee1254a6fddb581e2e6592b4687dd2`
- `docs/steps/P01-rules.md` → `65d3a8c45819a87e196719939de621825b95ed79de34a2d793d2c0ef5f63b890`

### Limits

- **Fixture non approvate**: nessun gate di approvazione esperto attraversato;
  le fixture sono PROposte manuali, non verificate contro un engine.
- **`rules_version` NON congelato**: rimane `scopone-0.1.0-draft` fino al gate.
- **Nessun test engine**: la specifica è documentazione + test strutturali;
  nessuna verifica di logica contro il motore (P02).
- Le sezioni DRAFT in `001-scopone-rules.md` sono da approvare dal gate esperto;
  non sono vincolanti per l'engine finché non approvate.
- Secret scan: nessuna segreti aggiunto (nessuna credenziale, nessun file
  di configurazione). Esecuzione gitleaks non applicabile in locale senza remote.

## Not done

- `rules_version` congelamento (richiede gate esperto).
- Approvazione umana BACKLOG (richiede gate umano).
- No merge su main; si ferma in WAITING_INDEPENDENT_REVIEW.
