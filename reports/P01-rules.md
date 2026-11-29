# Report — P01 Regolamento e specifiche (rilavorazione post-review FAIL)

Branch: `p01-rules` (da `main` @ 50a8bb6)
Implementer: pi coding agent (P01, rilavorazione)
Date: 2026-11-29

## Contesto

La review indipendente `docs/review/P01-rules.md` (commit ff5d9b7) ha
giudicato **FAIL** con rilievi bloccanti B1–B6 e non bloccanti N1–N6. Questa
rilavorazione corregge tutti i rilievi; la specifica, le fixture e i test sono
stati riscritti da zero. Lo stato resta `WAITING_INDEPENDENT_REVIEW`
(re-check); nessun merge su `main`.

## Mapping rilievi → correzioni

| Rilievo | Correzione |
|---|---|
| **B1** gioco sbagliato (trick-taking) | Spec riscritta per lo **Scopone scientifico**: gioco di presa/cattura, tavolo inizialmente vuoto, cattura per pari valore o somma, combinazioni, scope, residue, punteggio (carte/denari/settebello/primiera/scope), partita a target con oltranza (`001-scopone-rules.md` §4–§8) |
| **B2** argomenti PRD mancanti/maldefiniti | Priorità pari valore (§4.1), combinazioni (§4.2), ultima presa e carte residue (§6), scope finali (§5), primiera con tabella 7=21…figure=10 e seme mancante=0 (§7), pareggi per categoria e di smazzata/partita (§7–§8), carte/denari/settebello (§7), contratti minimi: encoding carta, stato, azione/mosse legali (§10) |
| **B3** mazzo incoerente | Mazzo italiano 40 carte: Denari/Coppe/Spade/Bastoni, A–7 + Fante/Cavallo/Re, valori di presa 1–10, ID canonico `rank+suit` (es. `7D`, `10B`); un solo valore per carta; niente semi francesi, niente `Spazi` |
| **B4** fixture invalide | 8 fixture ricostruite: partizione esatta delle 40 carte uniche, mani coerenti con `move_number`, sequenze di mosse esplicite con `capture` verificabile, `expected` interamente machine-checkable (eventi per mossa, stato finale, punteggio, azioni legali/fORBIDITE). Copertura: prese multiple (FIX-001), priorità pari valore (FIX-002), combinazioni con scelta (FIX-003), scope (FIX-004), ultima mossa/scope finali (FIX-005), residue (FIX-006), primiera con seme mancante (FIX-007), pareggio 2–2 e pareggio a target (FIX-008) |
| **B5** attestazioni non riproducibili | Tabella comandi sotto con output reali (riletti dopo la rilavorazione); CI su `ff5d9b7` era `failure` come previsto dalla review |
| **B6** test solo strutturali | `tests/test_fixtures.py` riscritto: replay strutturale con controllo di legalità (carta in mano, cattura sul tavolo, priorità pari valore, cattura obbligatoria), partizione 40 carte, dimensione mani vs numero mossa, rotazione turno/dealer, scope, residue, punteggio ricalcolato dalle pile con le tabelle della spec, invarianti (valori distinti sul tavolo); 8 test negativi con `pytest.raises` |
| N1 `\n` letterale, N2 terminologia, N3 heading | Spec riscritta: nessun `\n` letterale, terminologia corretta (mazziere = distributore, non chi apre), righe vuote prima dei titoli |
| N4 try/except | Sostituito con `pytest.raises(AssertionError, match=...)` |
| N5 owner/status mescolati | Campi espliciti `approved_by: null` / `approved_at: null` per il gate |
| N6 CI non citata | Stato CI verificato via API GitHub (vedi Evidence); nessun `gh` CLI nell'ambiente |

## What was done

- `docs/rules/001-scopone-rules.md` — riscrittura completa: materiale,
  posti/rotazione/mazziere, distribuzione (tavolo vuoto), cattura e priorità,
  scope e scope finali, fine smazzata/ultima presa/carte residue, punteggio
  (carte, denari, settebello, primiera, scope) e pareggi, partita a target,
  casi limite, contratti minimi (carta/stato/azione), decisioni DRAFT
  (target, antiorario, mazziere iniziale, scope su ultima carta, primiera
  seme mancante, asso piglia tutto/napola/re bello esclusi, cattura
  obbligatoria, oltranza), invarianti, terminologia, fixture e approvazione.
- `docs/rules/fixtures/fixtures.json` — 8 fixture DRAFT con snapshot
  consistenti (partizione 40 carte, mani coerenti con move_number) e attese
  machine-checkable; `fixture_version` → `scopone-0.2.0-draft`.
- `tests/test_fixtures.py` — 27 test (strutturali, contenuto, negativi,
  regressione); i test validano i DATI delle fixture contro le regole della
  spec (deck canonico, partizione, replay, priorità, scope, residue,
  punteggio): non sono l'engine, che arriva in P02.
- `docs/steps/P01-rules.md` — checkpoint aggiornato alle categorie reali.
- `BACKLOG.md` — nota di rilavorazione post-FAIL; stato invariato.

## Evidence

### Commands (eseguiti dopo la rilavorazione, output reali)

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m pytest` | `35 passed in 1.14s` (8 preesistenti + 27 nuovi) |
| `.venv/Scripts/python -m ruff check .` | `All checks passed!` |
| `.venv/Scripts/python -m ruff format --check .` | `12 files already formatted` |
| `.venv/Scripts/python -m mypy` | `Success: no issues found in 12 source files` |

Verifica aggiuntiva (non parte del gate): replay/scoring indipendente delle
fixture eseguito durante la rilavorazione con script temporaneo (poi
rimosso dal working tree): ha evidenziato e corretto 4 errori di trascrizione
nelle pile attese e 1 errore aritmetico di primiera (6C=18 > AC=16) prima
del commit; la stessa logica vive ora in `tests/test_fixtures.py`.

### SHA256 (snapshot post-rilavorazione)

- `docs/rules/001-scopone-rules.md` → `f717c40c84281be77a428a3d2e7dbda157208dd41b2de0afd5595481c495fb89`
- `docs/rules/fixtures/fixtures.json` → `8167b7238597a31b6e73aea1064719a3ff6fcc407821fc771a7dca46acb5dfeb`
- `tests/test_fixtures.py` → `ad426b8d69a194402ac3bc0e989eb7d7d1404402578e0cb4fb1a1cee18341298`
- `docs/steps/P01-rules.md` → `7e975c8312dc8a0dc5ad0b89f97229faf31ff49cfe0945401d6810756c6e2183`

### CI (via API GitHub, nessun `gh` CLI disponibile)

- Run su `ff5d9b7` (commit recensito): run #7, conclusion **failure** —
  coerente con la review (ruff rosso localmente).
- Run su `534d03d` (questa rilavorazione): run #8, conclusion **success**
  (verificato via API dopo il push).

## Limits

- **Fixture non approvate**: nessun gate esperto attraversato; fixture e
  specifica sono PROPOSTE DRAFT, non verificate da un esperto umano.
- **`rules_version` NON congelata**: resta `scopone-0.1.0-draft` fino al gate.
- **Snapshot non necessariamente raggiungibili**: le fixture partizionano le
  40 carte in modo consistente, ma non derivano da partite giocate
  dall'inizio (scelta dichiarata in `001-scopone-rules.md` §14).
- **Nessuna verifica engine**: i test validano i dati delle fixture contro la
  spec; la validazione del motore di gioco (mosse legali, replay, RNG) è P02.
- **Scoring implementato nei test di validazione fixture** (tabelle §7): è
  logica di validazione dei dati, non l'engine; P02 la reimplementa in
  `src/asso/engine`.
- Secret scan: nessun segreto aggiunto (diff docs/JSON/test, ispezionato
  manualmente); i test `test_secrets.py` continuano a passare in CI e in
  locale.

## Not done

- Congelamento `rules_version` (richiede gate esperto).
- Approvazione umana BACKLOG (richiede gate umano).
- Merge su `main`: bloccato finché la review non registra PASS.
- Fixture di flusso partita completo (deal → 40 mosse → match): rimandate a
  P02 come test di integrazione dell'engine.
