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
  casi limite, contratti minimi (carta/stato/azione), decisioni locali
  (target, antiorario, mazziere iniziale, scope su ultima carta, primiera
  seme mancante, asso piglia tutto/napola/re bello esclusi, cattura
  obbligatoria, oltranza — approvate al sign-off, §11), invarianti,
  terminologia, fixture e approvazione.
- `docs/rules/fixtures/fixtures.json` — 8 fixture (snapshot
  consistenti: partizione 40 carte, mani coerenti con move_number) e attese
  machine-checkable; `fixture_version` `scopone-0.2.0` (congelata al
  sign-off).
- `tests/test_fixtures.py` — 27 test (strutturali, contenuto, negativi,
  regressione); i test validano i DATI delle fixture contro le regole della
  spec (deck canonico, partizione, replay, priorità, scope, residue,
  punteggio): non sono l'engine, che arriva in P02.
- `docs/steps/P01-rules.md` — checkpoint aggiornato alle categorie reali e
  allo stato del gate.
- `BACKLOG.md` — nota di rilavorazione post-FAIL + sign-off esperto.
- `docs/ADR/0003-scopone-rules-approval.md` — ADR del sign-off esperto
  (approvazione regolamento + congelamento `rules_version`).

## Approvazione esperta (sign-off 2026-11-29)

- **Gate esperto attraversato** ("Ok APPROVATO da esperto"): regolamento e
  fixture approvati — ADR-0003, status Accepted.
- **`rules_version` congelata**: `scopone-0.1.0` (suffisso `-draft` rimosso
  in spec, fixture, contratto di stato §10 e test).
- **Fixture congelate**: `fixture_version` `scopone-0.2.0`; `status`
  `APPROVED`; `approved_by` / `approved_at` valorizzati in tutte le 8 fixture.
- Le decisioni locali §11 della spec sono approvate con i valori di default
  (target 21, antiorario, mazziere pos 4, no scopa su ultima carta, primiera
  seme mancante 0, asso piglia tutto/napola/re bello esclusi, cattura
  obbligatoria, oltranza); ogni modifica futura richiede nuova
  `rules_version` + ADR + approvazione umana.
- **Il merge resta bloccato** in attesa del PASS del re-check della review
  indipendente (`docs/review/P01-rules.md`, attualmente FAIL sul commit
  ff5d9b7): AGENTS.md vieta merge su FAIL e auto-approvazioni.

## Evidence

### Commands (eseguiti dopo la rilavorazione + sign-off, output reali)

| Command | Outcome |
|---|---|
| `.venv/Scripts/python -m pytest` | `35 passed in 0.42s` (8 preesistenti + 27 nuovi) |
| `.venv/Scripts/python -m ruff check .` | `All checks passed!` |
| `.venv/Scripts/python -m ruff format --check .` | `12 files already formatted` |
| `.venv/Scripts/python -m mypy` | `Success: no issues found in 12 source files` |

Verifica aggiuntiva (non parte del gate): replay/scoring indipendente delle
fixture eseguito durante la rilavorazione con script temporaneo (poi
rimosso dal working tree): ha evidenziato e corretto 4 errori di trascrizione
nelle pile attese e 1 errore aritmetico di primiera (6C=18 > AC=16) prima
del commit; la stessa logica vive ora in `tests/test_fixtures.py`.

### SHA256 (snapshot post-rilavorazione + sign-off)

- `docs/rules/001-scopone-rules.md` → `7e7ed5b716567947f516bf62fee0509bc8baab7132218cdc949b8954ba6d3a0c`
- `docs/rules/fixtures/fixtures.json` → `26c510989377e05da5f219514c391855dadb6c44c1e3e143a2cb56cc43bc295e`
- `tests/test_fixtures.py` → `4750c5750110b9ca7f5d3fde7055a308a6ceeed53e621b23e1a46d03e4bbb872`
- `docs/steps/P01-rules.md` → `1bac0a39948a5109a73e8452b25b9f4b80cfbd7cc3814731676e82d1e6e4ea93`
- `docs/ADR/0003-scopone-rules-approval.md` → `37f77482961703db2f1ac59855aef0bb6f10b1b137f65e416e40f572877fe820`

### CI (via API GitHub, nessun `gh` CLI disponibile)

- Run su `ff5d9b7` (commit recensito): run #7, conclusion **failure** —
  coerente con la review (ruff rosso localmente).
- Run su `534d03d` (questa rilavorazione): run #8, conclusion **success**
  (verificato via API dopo il push).

## Limits

- **Regolamento approvato, engine non ancora verificato**: i test validano i
  dati delle fixture contro la spec; la validazione del motore di gioco
  (mosse legali, replay, RNG) è P02.
- **Scoring implementato nei test di validazione fixture** (tabelle §7): è
  logica di validazione dei dati, non l'engine; P02 la reimplementa in
  `src/asso/engine`.
- **Snapshot non necessariamente raggiungibili**: le fixture partizionano le
  40 carte in modo consistente, ma non derivano da partite giocate
  dall'inizio (scelta dichiarata in `001-scopone-rules.md` §14).
- **Merge bloccato**: la review indipendente deve registrare PASS sul re-check
  prima del merge su `main` (AGENTS.md).
- Secret scan: nessun segreto aggiunto (diff docs/JSON/test, ispezionato
  manualmente); i test `test_secrets.py` continuano a passare in CI e in
  locale.

## Not done

- Merge su `main`: bloccato finché la review indipendente non registra PASS
  sul re-check (verdetto attuale: FAIL su ff5d9b7).
- Fixture di flusso partita completo (deal → 40 mosse → match): rimandate a
  P02 come test di integrazione dell'engine.
