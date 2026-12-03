# P12 — Arena UI

| Campo | Valore |
|---|---|
| Stato | **WAITING_INDEPENDENT_REVIEW** (implementazione `527b570`; review FAIL `2248c31`; rimedio `5dd44c7`) |
| Dipendenza | P11 DONE, ADR-0013 Accepted |
| Riferimenti | PRD §1, §4 P12, §7; ADR-0013; ADR-0014 (Proposed) |
| Branch | `p12-arena-ui` |

Realizza la UI Angular per iscrizione, upload, replay, classifiche, risultati
e dashboard docente, responsive (telefono, tablet, desktop), a partire dal
concept "Tavolo" fornito dall'utente. Il gioco umano online resta P1: il
tavolo è un visualizzatore di replay.

## Perimetro

- `web/`: app Angular 22 (standalone, signals, strict templates, Vitest).
- API P11 estesa con tre GET in sola lettura (`/me`, `/plays`, `/plays/{n}`),
  vedi ADR-0014: **richiede sign-off umano** (contratto).
- Seed demo locale `experiments/p12/seed_demo.py`; job CI `web`.

## Checkpoint CP12

- [x] Flussi E2E discente (accesso → tornei → classifica/risultati → replay)
  e docente/admin (upload → validazione in coda → iscrizione → avvio,
  dashboard con job e audit), verificati nel browser sul seed demo.
- [x] Accessibilità base: landmark, skip link, label su ogni campo, nomi
  accessibili, `role="img"`+`aria-label` sulle carte, `aria-live` sul
  turno, tastiera nel replay, focus visibile, `prefers-reduced-motion`;
  test automatico dei controlli nel replay.
- [x] Il replay non rivela mani durante una partita attiva: API 409 per
  tornei non conclusi, holdout e report senza log; UI senza carte in quel
  caso; di default solo la mano del punto di vista è scoperta.
- [x] Risultati coerenti col backend: frame ricostruiti dall'engine, punti
  verificati contro il report; fixture UI generata dall'API e confrontata
  da un test Python.
- [ ] Review indipendente e sign-off umano su ADR-0014.

## Rimedio review FAIL (`2248c31`)

- B1: letture legate alla rotta attiva (`RequestScope`), annullate al cambio
  di torneo/smazzata e alla distruzione; stato della vista azzerato in
  blocco; test con risposte HTTP fuori ordine.
- Integrità: una giocata senza forfait deve completare la mano con digest
  finale e punti registrati; i forfait restano visibili senza punteggio.
