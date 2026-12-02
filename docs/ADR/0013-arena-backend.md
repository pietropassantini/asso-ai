# ADR-0013 — Arena backend: FastAPI, SQLite, isolated workers, tournament scheduler

Status: **Proposed**
Date: 2026-12-XX (draft)
Step: P11 (Arena backend)

## Context

PRD §4 P11: "Implementa registry privato, upload, worker isolati, scheduler,
tornei clone/mixed, audit e gestione errori."
CP11: torneo completo con 8 modelli demo; job idempotenti, recovery, quote e
test di isolamento; risultati verificabili.

P06 (ADR-0008) ha implementato un server stdlib con sessioni in-memory per
uso didattico locale. P10 (ADR-0012) ha congelato il protocollo statistico
e il formato del report. P11 deve trasformare questi componenti in un sistema
di torneo persistente con registry, orchestrazione e audit.

Il PRD §2 menziona esplicitamente "REST per inferenza e sessioni con
autenticazione e quote" e "Arena con FastAPI, Angular e PostgreSQL".
PostgreSQL è rinviato a P13 (infrastruttura multi-istanza); P11 usa SQLite
per una singola istanza.

## Decision

### 1. Framework API: FastAPI + uvicorn

**Decisione:** Usare FastAPI (0.115.0) e uvicorn (0.30.0) per l'API REST,
con dipendenze transitive esatte.

**Motivazione:** Il PRD §2 richiede esplicitamente FastAPI per l'Arena.
P06 (ADR-0008) ha mantenuto il stdlib per il server didattico locale; P11
introduce funzionalità nuove (upload, auth JWT, persistenza DB, job queue)
che beneficiano di FastAPI (validazione Pydantic, OpenAPI docs, async).

**Vincoli:**
- Tutti i pacchetti devono essere bloccati in `pyproject.toml` ([project.optional-dependencies] arena).
- Il closure transitivo deve essere incluso esplicitamente (fastapi → starlette, pydantic, anyio, ecc.).
- Nessun package con dipendenze non verificate.

### 2. Database: SQLite con SQLAlchemy

**Decisione:** SQLite come motore di persistenza per P11, con SQLAlchemy
come ORM.

**Motivazione:**
- Il PRD menziona PostgreSQL, ma è rinviato a P13 per deployment multi-istanza.
- Per una singola istanza (didattica, laboratorio), SQLite è sufficiente.
- SQLAlchemy fornisce astrazione per eventuale migrazione a PostgreSQL in P13.
- Schema: `Entrant`, `Tournament`, `Match`, `Play`, `Job`, `AuditLog`.

**Schema minimo:**

```sql
-- Entrant registry
CREATE TABLE entrants (
    id UUID PRIMARY KEY,
    name TEXT UNIQUE NOT NULL CHECK(length(name) <= 64),
    archive_hash TEXT UNIQUE NOT NULL,
    manifest_json TEXT NOT NULL,
    registered_at TEXT NOT NULL,
    registered_by TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'suspended', 'archived'))
);

-- Tournament
CREATE TABLE tournaments (
    id UUID PRIMARY KEY,
    name TEXT NOT NULL,
    type TEXT NOT NULL CHECK(type IN ('clone', 'mixed')),
    status TEXT NOT NULL DEFAULT 'created' CHECK(status IN ('created', 'running', 'finished', 'paused', 'stopped')),
    entrant_ids TEXT NOT NULL,  -- JSON array of UUIDs
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);

-- Job (per play)
CREATE TABLE jobs (
    id TEXT PRIMARY KEY,  -- SHA-256 deterministic ID
    tournament_id UUID NOT NULL REFERENCES tournaments(id),
    entrant_a_hash TEXT NOT NULL,
    entrant_b_hash TEXT NOT NULL,
    distribution_seed INTEGER NOT NULL,
    rotation INTEGER NOT NULL,
    team_swap INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'running', 'completed', 'failed', 'forfeit')),
    result_json TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    started_at TEXT,
    completed_at TEXT
);

-- Audit log (append-only)
CREATE TABLE audit_log (
    id UUID PRIMARY KEY,
    timestamp TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT,
    details_json TEXT,
    ip_address TEXT
);
```

### 3. Worker pool: riutilizzo di P05 IsolatedScorer

**Decisione:** Ogni worker del torneo è un'istanza di `IsolatedScorer`
(P05, ADR-0007). Nessun nuovo codice di isolamento.

**Motivazione:**
- L'isolamento è già stato implementato e verificato in P05.
- `IsolatedScorer` gestisce già IPC pickle-free, budget, timeout, seccomp
  (Linux) / Job object (Windows).
- P11 gestisce solo il ciclo di vita e la coda dei job.

**Ciclo di vita:**
1. Scheduler crea un `IsolatedScorer` per ogni decisione necessaria.
2. Il worker viene istanziato con il percorso del modello (temp dir,
   non estratto su disco permanente).
3. Il worker elabora le osservazioni, restituisce gli score.
4. Il risultato viene salvato nel DB e il worker viene riciclato o chiuso.

**Limiti del worker pool:**
- Massimo N worker concorrenti (configurabile, default = numero di core CPU).
- Timeout per decisione: 100 ms (protocollo P10).
- Retry massimo: 3 per job.
- Dopo 3 fallimenti: job marcado `forfeit` (-4/+4).

### 4. Job idempotenti e recovery

**Decisione:** Ogni job ha un ID deterministico calcolato come
`SHA-256({tournament_id, entrant_a_hash, entrant_b_hash, distribution_seed,
rotation, team_swap})`. Se un job con lo stesso ID esiste già con risultato,
viene riutilizzato.

**Motivazione:**
- Permette recovery dopo crash: riavviando il server, il scheduler
  ricontrolla lo stato e completa i job mancanti senza duplicare l'esecuzione.
- Semplice e verificabile: l'ID è funzione puramente deterministica dei parametri.

**Flusso di recovery:**
1. All'avvio, il server carica tutti i tornei con `status=running`.
2. Per ogni torneo, carica tutti i job.
3. Per ogni job:
   - Se `status=completed` → ok.
   - Se `status=pending` o `running` → ricontrolla se il risultato esiste
     nel DB (per idempotency key). Se sì, aggiorna a `completed`.
   - Se nessun risultato trovato → ricomincia il job (o lo rimette in coda).
4. Se tutti i job sono `completed` o `forfeit`, il torneo può essere
   marcato `finished`.

### 5. Auth: JWT con ruoli

**Decisione:** JWT (RFC 7519) con `python-jose` e `passlib[bcrypt]` per
l'hashing delle password. Ruoli: `admin`, `coach`, `student`.

**Motivazione:**
- Il PRD §2 menziona "autenticazione e quote" per l'API.
- JWT è standard per API stateless.
- I ruoli permettono di limitare le operazioni: solo `admin` può
  creare tornei e gestire entrant; `coach` può uploadare e vedere risultati;
  `student` può solo vedere risultati.

**Flusso:**
1. `POST /auth/login` con username/password → ritorna JWT (expiry 24h).
2. Ogni richiesta API (tranne `/health` e `/auth/login`) richiede
   `Authorization: Bearer <token>`.
3. Il middleware verifica il token, estrae il ruolo, e applica i policy
   di accesso.

### 6. Audit trail: append-only

**Decisione:** Ogni mutazione di stato è registrata su `audit_log`,
append-only, con soft archive (nessuna cancellazione).

**Motivazione:**
- Il PRD richiede "audit" come parte di P11.
- L'audit è essenziale per la verificabilità dei tornei (CP11: "risultati
  verificabili").
- Append-only previene la manipolazione retroattiva dei log.

### 7. Separazione dalle responsabilità di P10

**Decisione:** P11 non contiene codice statistico. I risultati dei tornei
sono calcolati importando `asso.bench.stats` (P10).

**Motivazione:**
- P10 ha congelato il protocollo statistico (ADR-0012).
- P11 è l'orchestrazione, non l'analisi.
- Mantenere la separazione permette di verificare che il protocollo P10
  non sia stato modificato.

## Alternatives considered

- **PostgreSQL per P11:** scartato perché richiede infrastruttura esterna
  (Docker, configurazione). SQLite è sufficiente per una singola istanza
  e può essere migrato in P13.
- **Celery / RabbitMQ per i job:** overkill per un torneo locale.
  Un pool di worker in-process con SQLAlchemy è sufficiente.
- **No auth (token statico come P06):** scartato perché l'Arena ha ruoli
  diversi (studente vs docente vs admin). JWT è necessario.
- **File system come storage:** scartato perché non supporta query,
  concorrenza o audit strutturato.
- **Worker in-process (senza subprocess):** scartato perché l'isolamento
  di P05 richiede subprocess per il seccomp/Job object.

## Consequences

- P11 introduce dipendenze: FastAPI, uvicorn, SQLAlchemy, pydantic,
  python-jose, passlib. Tutte esatte e verificate.
- P11 dipende da P05 (IsolatedScorer), P06 (error envelope pattern),
  P10 (bench protocol/stats).
- P12 (UI Angular) dipenderà dalle API di P11.
- P13 (Docker, PostgreSQL) migrerà SQLite → PostgreSQL.
- L'audit trail è verificabile ma non immutabile (chi controlla il file
  DB può modificarlo). P13 può aggiungere firme digitali o blockchain
  anchor se necessario.

## Accepted limits

- SQLite: non supporta concorrenza multi-istanza (lock a livello di file).
  P13 risolve con PostgreSQL.
- JWT con expiry 24h: non c'è un meccanismo di refresh token in P11
  (deferred a P13 se necessario).
- Worker pool massimo N worker (N = core count): non c'è scaling orizzontale.
- Audit log: append-only ma non firmato digitalmente.
- Upload: massimo 21 MiB (coerente con P05 `.asso` format limit).

## Revision history

| Round | Reviewed HEAD | Outcome | Change |
|---|---|---|---|
| Draft 2026-12-XX | — | Proposed | Initial draft for P11 implementation |
