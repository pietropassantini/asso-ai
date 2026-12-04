# P13 — Infrastruttura e laboratori

| Campo | Valore |
|---|---|
| Stato | **APPROVED** (review FAIL, rimedio, recheck FAIL su `1420063`, rimedio `83bcad1`, CI 145 verde; recheck PASS riferito dall'utente; sign-off umano 2026-12-04: ADR-0015 Accepted) |
| Dipendenza | P07 DONE, P11 DONE (P12 DONE) |
| Riferimenti | PRD §4 P13, §5 (budget), §7; ADR-0007, ADR-0008, ADR-0013, ADR-0014; ADR-0015 (Accepted) |
| Branch | `p13-infra` |

Crea immagini Docker, workspace persistenti, quote, backup, monitoring e guida
di installazione CPU.

## Perimetro

- `infra/`: `compose.yml`, tre Dockerfile, nginx, `.env.example`, strumenti
  `infra/tools/{budget,workspaces,backup,healthcheck,loadtest}.py`.
- `docs/install-cpu.md`; job CI `infra`; ADR-0015.
- Strumenti aggiunti dopo la review FAIL: `infra/tools/{onboard,demo_packages,labstress}.py`.
- Unici ritocchi a `src/asso/arena` (ADR-0015 §9): validazione del token admin
  `asso_` e upload duplicato concorrente idempotente. Nessuna modifica a
  protocollo o contratti congelati.

## Checkpoint CP13

- [ ] Installazione pulita su macchina 4 core/8 GiB — **da eseguire** (guida §6,
  passi 1–2); lo stack è costruito ed eseguito dal job CI `infra`.
- [x] Prova ripristino: `verify` + `drill` (catena ledger, chiavi, database) +
  restore reale in database scratch; test locali su SQLite e comandi
  PostgreSQL con runner finto; PostgreSQL reale nel job CI `infra`.
- [x] Test concorrenza classe pilota di 12 discenti: scenario in-process su
  SQLite (sempre) e PostgreSQL (CI); `loadtest.py` per lo stack distribuito
  — esecuzione sulla macchina di riferimento **da fare** (guida §6, passo 3).
- [x] Review indipendente PASS e sign-off umano su ADR-0015 (2026-12-04).
- Aperto, non chiuso: misure su macchina 4 core/8 GiB (limiti provvisori).

## Gate

Il revisore ripete test e CI, **esegue la guida §6 su una macchina 4 core/8 GiB**
e registra i valori misurati; il responsabile umano approva ADR-0015 (budget,
limiti noti, delega TLS all'operatore).
