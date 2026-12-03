# P11 — Arena backend

| Campo | Valore |
|---|---|
| Stato | **DONE** (merge in `main` come `351896b`, CI 131 `46959454845` verde; recheck PASS su `39f43fd`, review `2293583`; sign-off umano 2026-12-02; ADR-0013 Accepted) |
| Dipendenza | P10 DONE, ADR-0012 Accepted |
| Riferimenti | PRD §2, §4 P11 e §5, ADR-0007, ADR-0012, ADR-0013 (Accepted) |
| Branch | `p11-arena-backend` |

Implementa il registry privato, l’upload, il backend dei tornei clone e
mixed, la coda persistente, le quote e l’audit. Leggi `AGENTS.md` e la
proposta ADR-0013 prima di iniziare. Per le scelte che il PRD lascia
aperte, implementa sulla base della proposta e segnala eventuali
cambi di contratto al coordinatore. L’accettazione dell’ADR è una
decisione umana. Mantieni separati il server didattico P06, la UI P12 e il
deployment P13.

## 1. Registry e upload

- Usa FastAPI e PostgreSQL, come da PRD. Usa migrazioni versionate e
  test di integrazione su PostgreSQL. Parti da un singolo servizio
  API e un runner dedicato con concorrenza configurabile. Verifica
  e fissa le dipendenze su tutte le versioni Python in CI prima di
  introdurle. Includi il parser multipart e tutte le dipendenze di
  auth e test effettivamente utilizzate.
- Accetta un solo archivio `.asso` via multipart. Limita la dimensione
  del corpo (compreso l'overhead multipart) **prima del parsing** e
  conta i byte dell’archivio in streaming, anche senza Content-Length.
  Usa i limiti canonici di `RuntimeLimits` e il loader P05
  `load_package` per ZIP, manifest, checksum e grafo. Esegui lo smoke
  test mediante `validate_package(strict=True)` fuori dal processo API
  tramite il runner. I controlli usano quote distinte e limitate per
  upload e validazioni concorrenti. Nessuna estrazione ZIP su disco.
- Conserva i byte originali in una colonna PostgreSQL BYTEA con
  SHA-256, metadata e stato del modello. Il nome client è un’etichetta,
  il file e i metadata del manifest sono input del discente.
  Scrittura dei byte, record e audit nello stesso commit. Inizia in
  `pending_validation`. Passa ad `active` dopo la validazione stretta.
  Un rifiuto usa uno stato `rejected` e conserva motivazione e hash
  nell’audit. Il record non è iscrivibile. Verifica di nuovo l’hash
  dei byte prima di caricare il modello per una gara.
- Quote configurabili per attore e per istanza, con valori finiti
  documentati. Includi byte conservati, upload e validazioni concorrenti,
  frequenza delle richieste, lavori in coda, worker attivi e massimo di
  distribuzioni o giocate per torneo. Controlla atomicamente le quote
  condivise. Calcola il costo del calendario prima di metterlo in coda.

## 2. Tornei e worker

- Congela una lista **ordinata** di iscritti con ID, etichetta e hash
  d’archivio, modalità, numero e intervallo delle distribuzioni, digest
  del protocollo e classe di esecuzione. Impedisci nuove iscrizioni per
  modelli sospesi o archiviati. Conserva gli snapshot già congelati.
- Un job rappresenta una validazione o un intero torneo. Usa un
  vincolo univoco su tipo, ID dell’entità e digest dello snapshot.
  P10 possiede il calendario e l’ordine delle giocate. Il runner apre
  gli iscritti una volta per esecuzione con
  `open_package_entrant(..., isolation="strict")` e `ExitStack`.
  Riusa il processo isolato per il modello nell’esecuzione, con
  concorrenza limitata e chiusura in ogni esito. Isolamento stretto
  su Linux, con rifiuto se indisponibile. Per i modelli caricati,
  usa il runtime isolato anche nei tornei di sviluppo.
- Sviluppo pubblico: `run_bench(namespace="development")` e
  `build_report(logs=True)`. Ufficiale: verifica il pilot e il suo
  dimensionamento approvato, il tag P10 e lo snapshot. Registra
  `BenchPlan` in un `HoldoutLedger` canonico per edizione, poi chiama
  `run_holdout(..., logs=True)`. Conserva la chiave privata fuori da
  DB, API e repo. Conserva il report e verifica con
  `verify_report` e, per l’ufficiale, anche chiave e ledger. Usa
  il campo `certified` restituito dal verificatore per lo stato
  di certificazione pubblicato.
- I timeout e i forfait tecnici seguono ADR-0012. Il punteggio
  tecnico entra nelle statistiche e nell’audit. Una giocata con
  forfait impedisce la certificazione del report. Ogni competizione
  mostra classifica e incertezza della propria modalità.
  Lo spettacolo resta nel percorso di sviluppo con una propria
  classifica.

## 3. Coda, persistenza e recovery

- Tabelle minime per iscritti, tornei/snapshot, job, report, edizioni
  e audit. Claim atomico con transazione PostgreSQL, lock riga oppure
  UPDATE condizionale e un token di lease. Commit prima del calcolo.
  Polling/heartbeat e completamento condizionato al token di lease.
  Persiste report, stato finale e audit in un’unica transazione.
  Lo stesso start restituisce il job esistente. Una seconda richiesta
  con uno snapshot differente del torneo già avviato riceve 409.
- Un riavvio conserva i job terminati. Per validazioni e sviluppo,
  un lease scaduto può rimettere in coda l’intero job entro un limite
  finito, solo per errori infrastrutturali. Per l’ufficiale controlla
  il ledger e la sua ancora prima di ogni tentativo. Dopo
  `holdout_claimed`, il piano rimane consumato anche se il
  processo si interrompe o il report non arriva al DB. Registra
  l’interruzione e l’eventuale risultato mancante, poi fermati.
- Serializza le operazioni ufficiali per edizione. Il runner usa un
  solo file ledger su storage locale persistente per edizione. Salva
  nel DB la testa del ledger e la sequenza, riconcilia gli eventi
  con i record del torneo e impedisci nuovi avvii o certificazioni
  automatiche in presenza di divergenze. Copri con test la finestra
  tra modifica del file e commit DB. In caso di lock orfano o
  divergenza post-crash, richiedi riconciliazione operatore con audit
  mantenendo ogni claim. Segui ADR-0013 per la procedura.

## 4. API per P12

Mantieni l'envelope errori di P06. Le transizioni e le verifiche di
accesso si applicano nel servizio anche quando chiamato dal runner.
Accesso con bearer e principal configurato, secondo ADR-0013.

| Metodo e percorso | Contratto |
|---|---|
| GET /health | Stato del servizio e versione, senza dettagli interni |
| POST /api/v1/entrants | Admin/coach. Upload, 202 con stato iniziale e riferimento |
| GET /api/v1/entrants[/{id}] | Admin/coach. Metadata autorizzati e stato della validazione |
| DELETE /api/v1/entrants/{id} | Admin. Archiviazione logica e audit |
| POST /api/v1/tournaments | Admin. Crea torneo con classe, modalità e parametri |
| POST /api/v1/tournaments/{id}/start | Admin. Congela e avvia in modo idempotente, 202 con job |
| GET /api/v1/tournaments[/{id}] | Admin e utenti autorizzati all’edizione |
| GET /api/v1/tournaments/{id}/results | Risultato pubblicato per utenti autorizzati, include verifica e certificazione |
| GET /api/v1/tournaments/{id}/leaderboard | Classifica per modalità del torneo |
| GET /api/v1/jobs[/{id}] e GET /api/v1/audit | Admin. Accesso paginato con informazioni filtrate |

`{"error":{"code":"<codice stabile>","message":"<testo>"}}`.
Usa 401 per autenticazione, 403 per permessi, 404 per risorsa assente
o di un’altra edizione, 409 per conflitto, 413 per limite di byte,
429 per quota temporanea, 503 per indisponibilità e 500 generico per
errori inattesi. Mantieni privati archivi, token, seed riservati,
log grezzi dei worker e mani durante le partite. Esponi solo esiti
pubblicati e autorizzati. Per gli endpoint elencati con `[/{id}]`,
implementa le due route esplicite.

## 5. Checkpoint CP11 e consegna

- [ ] Torneo completo con **otto modelli demo distinti** (otto hash),
  clone e mixed con prove del bilanciamento P10. Per otto iscritti un
  ciclo mixed completo richiede 210 distribuzioni. Documenta durata,
  conteggi, worker e report verificato. Usa fixture riproducibili.
- [ ] Test mirati su upload troncato/sovradimensionato senza
  Content-Length, archivio e grafo invalidi, hash errato, esaurimento
  quote, isolamento stretto indisponibile e decisione in timeout.
- [ ] Test PostgreSQL su avvio concorrente, lease scaduto, completamento
  obsoleto e rollback. Test sul riavvio prima e dopo claim ufficiale
  e tra registrazione del risultato nel ledger e persistenza del report.
  Verifica che il riavvio non ripeta un holdout consumato.
- [ ] Test di autorizzazione, separazione delle edizioni, audit senza
  segreti, esclusione dei forfait dalla certificazione e report
  verificabile attraverso P10.
- [ ] Esegui suite completa, Ruff lint/format, mypy, verifica delle
  dipendenze e secret scan secondo CI. Registra comandi, esiti,
  commit, hash, budget e limiti in `reports/P11-arena-backend.md`.
  Aggiorna il backlog e fermati in `WAITING_INDEPENDENT_REVIEW`.

## Remediation of the FAIL review (R1–R7)

See `reports/P11-arena-backend.md` for the evidence table. Summary:

| Finding | Remediation |
|---|---|
| R1 | Dedicated runner process (`asso.arena.runner`), one job per tournament, P10 scheduling via `run_bench`/`run_holdout`, `open_package_entrant(isolation="strict")` + `ExitStack`, real ONNX plays, `verify_report` on every report, fail closed when strict isolation is unavailable. Clone **and** mixed implemented; CP11 demo runnable from `experiments/p11/reference_run.py` and CI job `arena`. |
| R2 | Official lifecycle: `BenchPlan` → per-edition `HoldoutLedger` on local persistent storage → `run_holdout` → `verify_report(key, ledger)`; DB anchor (`ledger_anchors`) compared to the ledger head; consumed claims never re-run; `certified` comes from the verifier. |
| R3 | Provisioned opaque bearer credentials (only SHA-256 verifiers stored), expiry/revocation, role + edition policy in the service layer, job claim/finalize private to the runner, no tokens in responses, sanitized append-only audit written in the same transaction. |
| R4 | Original bytes in a BYTEA column, streaming hash/size counting, atomic record+job+audit, strict P05 validation as a persisted runner job, hash recheck before every race, transactional quotas. |
| R5 | Atomic claim with lease token, commit before execution, DB-clock leases, conditional heartbeat/finalize, report+state+anchor+audit in one transaction, idempotent start by snapshot, 409 on a different snapshot. |
| R6 | Explicit async driver (`postgresql+asyncpg`), sync `psycopg2` only for Alembic, committed migrations runnable via `python -m asso.arena.migrate`, transaction-scoped sessions, `/health` at root, results/leaderboard/audit endpoints, streamed-body upload, HTTP success paths tested with committed data. |
| R7 | Pinned `arena`/`dev` dependency closure in `pyproject.toml`, `pytest-asyncio` declared, consistent `asso.arena` imports, Ruff/format/mypy green, PostgreSQL + migration + demo jobs in CI. |

## Second recheck (of `c158c06`) — five blocks closed

| Block | Fix |
|---|---|
| CI YAML error disabled every job | Step renamed; workflow parsed by `yaml.safe_load` in `test_structure.py` (jobs non-empty, every step a `{uses|run}` mapping). |
| CP11 demo asserted certification for development tournaments | The demo now drives the **queued** pipeline (validation jobs → tournament job → runner → persisted report → API): development clone/mixed assert `namespace=development`, no registration, `certification.claimed is False`, `certified is False`; a separate official holdout run asserts `registration = verified against the holdout ledger` and `certified is True` (Linux strict isolation). The CI `arena` job uploads the artifacts. |
| A populated ledger was accepted with a missing/genesis anchor | Editions are born with a genesis anchor (`create_edition`); `check_anchor` compares head **and** sequence in every case, so a populated ledger with a missing/genesis anchor and an empty ledger with a later anchor are `LedgerDivergence`; `edition_operation_lock` (PostgreSQL advisory lock, in-process on SQLite) spans anchor read → ledger → finalize commit for official work; the runner interrupts the job for operator reconciliation. Official admission (verified pilot `results_digest` of the same edition/roster under the frozen protocol tag) is enforced before queueing. |
| Upload cap applied after the parser had the file; shared quotas raceable | New `multipart_stream.read_archive_upload` caps the body per chunk and the archive part on the offending chunk (no temp file); shared quota checks bump the new `quota_locks` row (migration `0002_quota_locks`), which locks the row on PostgreSQL and the write lock on SQLite. |
| Concurrent start raised the unique constraint; reaper could double-release | `enqueue` inserts inside a savepoint and returns the winner's job; `finalize`, `heartbeat`, `expire_stale` and `_mark_running` are conditional `UPDATE … RETURNING` statements. |

## Gate finale

- 2026-12-02: recheck indipendente **PASS** su `39f43fd` (review
  `2293583`, CI `46956424246` verde, artifact CP11 `15646827299` verificato
  con P10) e **sign-off umano** ("P11 pass e ADR-0013 approvato"):
  ADR-0013 **Accepted**, P11 **APPROVED**. Segue il merge in `main`.
