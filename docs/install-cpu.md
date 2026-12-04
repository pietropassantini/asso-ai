# Installazione CPU dei laboratori (P13)

Guida per una macchina **Linux x86-64 con 4 core e 8 GiB di RAM**, senza GPU,
con Docker Engine ≥ 25 e il plugin Compose v2. Contratto: ADR-0015. I limiti di
risorse sono **proposte** dimensionate a tavolino (`infra/tools/budget.py`); il
checkpoint CP13 richiede di confermarli con i passi "Prova di accettazione".

Il percorso base non usa GPU né PyTorch CUDA: l'immagine `lab` installa solo la
ruota CPU. La strict isolation del worker (ADR-0007/0013) è solo Linux: su
Windows/macOS lo stack parte ma i tornei restano *diagnostici*, mai certificati.

## 1. Preparazione

```bash
git clone <repository> asso && cd asso
cp infra/.env.example infra/.env
python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # POSTGRES_PASSWORD
python3 -c "import secrets; print('asso_' + secrets.token_urlsafe(32))"   # ARENA_ADMIN_BOOTSTRAP_TOKEN
$EDITOR infra/.env      # incollare i due valori
# roster unico della classe pilota (12 discenti, fino a 24): usato per onboarding, workspace e pacchetti
for i in $(seq -w 1 12); do echo "learner-$i"; done > roster.txt   # oppure i vostri id
```

La cartella dei backup si prepara **dopo la build** delle immagini (§2): è `0700`
dell'uid 10001 e il contesto di build non deve leggerla (`.dockerignore` la
esclude comunque).

`infra/.env` è ignorato da git. Non committare mai i segreti.

**Il token admin deve iniziare con `asso_` ed essere seguito da almeno 32
caratteri**: l'API rifiuta di avviarsi con un valore diverso (anche con il
segnaposto di `.env.example`), perché l'autenticazione accetta solo bearer con
quel prefisso e un admin irraggiungibile o indovinabile non è accettabile.

## 2. Avvio dello stack

```bash
docker compose -f infra/compose.yml --env-file infra/.env build
mkdir -p infra/backups && sudo chown 10001:10001 infra/backups && sudo chmod 700 infra/backups
docker compose -f infra/compose.yml --env-file infra/.env up -d
python3 -m infra.tools.healthcheck --api http://127.0.0.1:8080 --web http://127.0.0.1:8080
```

`migrate` applica le migrazioni e termina; `api`, `runner`, `web` e `db` restano
attivi. L'UI è su `http://127.0.0.1:8080` (solo loopback). Per esporla alla rete
usare un reverse proxy TLS davanti (Caddy, Traefik, nginx) e poi
`WEB_BIND=0.0.0.0` solo se il proxy è su un'altra macchina: **non esporre mai la
porta 8080 in chiaro**, il bearer viaggia nell'header.

Primo accesso (percorso supportato): all'avvio l'API trasforma il token di
bootstrap nel primo principal admin; da quel momento l'admin CLI lo usa per
creare edizione, docente e discenti. `onboard` esegue l'intera sequenza e
scrive un file `0600` con i token (mostrati **una sola volta**):

```bash
set -a; . infra/.env; set +a           # rende visibile ARENA_ADMIN_BOOTSTRAP_TOKEN
python3 -m infra.tools.onboard --roster roster.txt --edition "Pilot 2027" --out tokens.json
```

`tokens.json` contiene `edition_id`, `admin`, `coach` e un token per discente:
consegnare ogni token al proprietario e **cancellare il file**. Il comando
rifiuta di sovrascrivere un file esistente (i token non sono recuperabili).
Passi manuali equivalenti: `docker compose ... run --rm --no-deps api python -m
asso.arena.admin create-edition|provision ... --admin-token "$ARENA_ADMIN_BOOTSTRAP_TOKEN"`.
Il ruolo `student` è in sola lettura; il caricamento dei pacchetti spetta al
docente (ADR-0013). La CI esegue questa sequenza sullo stack reale.

**Limite noto (tornei ufficiali holdout):** l'ammissione ufficiale richiede
`record-freeze`, che risolve il tag annotato `asso-bench-protocol-0.1.0` con
`git`; l'immagine non contiene `git` né la cartella `.git`. I tornei di sviluppo
(clone/mixed) funzionano nello stack; la cerimonia holdout è un'operazione
dell'operatore da un checkout con accesso al database (P16/P18), non
automatizzata da P13.

## 3. Workspace dei discenti

Un container per discente, `/workspace` persistente su `infra/workspaces/<id>`,
senza rete, root in sola lettura, memoria 384 MiB, 0,3 CPU, 256 processi.

```bash
# usa lo stesso roster.txt del §1
python3 -m infra.tools.workspaces generate --roster roster.txt --out infra/compose.workspaces.yml
docker build -f infra/docker/lab.Dockerfile -t asso-lab:local .
mkdir -p infra/workspaces
sudo chown -R 10001:10001 infra/workspaces    # il lab gira come uid 10001: senza, /workspace non è scrivibile
python3 -m infra.tools.workspaces verify --root infra/workspaces   # exit 1 + chown da eseguire se sbagliato
docker compose -f infra/compose.yml -f infra/compose.workspaces.yml --env-file infra/.env \
  --profile labs up -d
docker exec -it asso-lab-ada-lovelace bash        # shell del discente
```

I file sopravvivono a ricreazione e aggiornamento dei container. Il caricamento
del modello `.asso` avviene dal browser (UI) o dal docente, non dal laboratorio
(che non ha rete). **Quota disco** (2 GiB per workspace, i volumi Docker non
hanno limiti portabili): `quota` **rileva** i superamenti, non li impedisce;
l'enforcement è dell'operatore (cron + intervento sul discente).

```bash
python3 -m infra.tools.workspaces quota --root infra/workspaces --limit 2g   # exit 1 se qualcuno supera
```

Per ridimensionare: `generate --memory 320m --cpus 0.25`, poi ricreare i container.
Il budget complessivo (stack + N workspace) è verificato da `tests/test_infra_budget.py`.

## 4. Backup e ripristino

Il bundle contiene database, storage dell'Arena (**ledger e chiavi holdout, che
sono segreti**) e i workspace. È creato `0700`/`0600`, di proprietà dell'uid
10001: tenerlo fuori da supporti condivisi, idealmente cifrato a riposo.
Tutti i comandi `backup` girano **nel container** (stessa identità 10001 che ha
creato il bundle); `docker compose ... run --rm backup sh -c '...'` sotto.

**Quiescenza.** Un dump del database seguito da un archivio dei file non è un
unico punto di ripristino se nel frattempo qualcosa scrive (il runner modifica
ledger e job). Fermare il runner durante il backup e riavviarlo dopo; il
bundle registra l'ora di ogni parte (`taken_utc`) e la finestra
(`recovery_point`) e il backup rifiuta di partire con un lock attivo.

I laboratori scrivono nei workspace: per un punto di ripristino coerente anche
di quei file vanno **fermati** durante il backup e riavviati dopo.

```bash
C="docker compose -f infra/compose.yml --env-file infra/.env"
LABS=$(docker ps -q --filter name=asso-lab-)
$C stop runner
[ -z "$LABS" ] || docker stop $LABS
$C --profile ops run --rm backup
[ -z "$LABS" ] || docker start $LABS
$C start runner
# cron notturno, ad es. alle 03:00, con le stesse tre righe
```

Verifica e prova di ripristino (prima del corso e dopo ogni aggiornamento):

```bash
$C --profile ops run --rm backup sh -c   'B=$(ls -d /var/backups/asso/asso-backup-* | tail -1); python -m infra.tools.backup verify "$B" && python -m infra.tools.backup drill "$B"'
```

`verify` controlla i checksum di ogni parte; `drill` rilegge manifest, chiavi,
`pg_restore --list` e ricontrolla la catena hash del `HoldoutLedger`.

Ripristino reale in un database scratch (non tocca quello in produzione),
workspace compresi:

```bash
$C exec db createdb -U asso asso_restore
$C --profile ops run --rm -e BACKUP_DATABASE_URL="postgresql://asso:<password>@db:5432/asso_restore" backup sh -c   'B=$(ls -d /var/backups/asso/asso-backup-* | tail -1); python -m infra.tools.backup restore "$B" --storage-dir /tmp/restored --workspaces-dir /tmp/restored-ws'
```

Ripristino di emergenza: fermare `api` e `runner`, azzerare database e volume
`arena-storage`, eseguire `restore` verso database, `--storage-dir` e
`--workspaces-dir` reali, riavviare. Protezioni: il restore rifiuta bundle con
checksum errati, archivi con percorsi assoluti, `..`, link o device; **rifiuta
un database con tabelle utente o una cartella non vuota senza `--force`** (con
`--force` il database viene sovrascritto con `--clean --if-exists`, in una
sola transazione: un errore lascia il database com'era) e tutti i controlli
avvengono prima di qualsiasi scrittura. Dopo il ripristino il `drill`
ricontrolla il ledger: una catena rotta blocca le esecuzioni ufficiali
(ADR-0013) e va riconciliata dall'operatore.

## 5. Monitoraggio

`infra/tools/healthcheck.py` produce un verdetto JSON e un exit code 0/1/2
(ok/warn/crit) su: API (`/health`, incluso stato `degraded` del DB), front web,
spazio disco, età dell'ultimo backup (warn > 26 h, crit > 52 h), quota disco dei
workspace, memoria disponibile.

```bash
python3 -m infra.tools.healthcheck --api http://127.0.0.1:8080 --web http://127.0.0.1:8080 \
  --storage /var/lib/docker --backups infra/backups --workspaces infra/workspaces \
  --prometheus /var/lib/node_exporter/textfile/asso.prom
```

Eseguirlo ogni minuto da cron o da un timer systemd; il file `.prom` è letto dal
textfile collector di node_exporter. Log dei container: `docker compose logs -f`
(rotazione 5 × 10 MiB). Stato job e audit: dashboard docente nell'UI.

## 6. Prova di accettazione CP13 (da eseguire sulla macchina 4 core / 8 GiB)

La CI esegue la stessa sequenza su un runner Linux (correttezza funzionale:
onboarding, 12 pacchetti distinti validati in strict isolation, carico,
persistenza dei lab, backup/ripristino). **Le misure di risorse sul target
restano da fare a mano** e vanno registrate in `reports/P13-infra.md`:

1. Macchina pulita: §1–§3 da zero con i tempi. Atteso: `healthcheck` ok entro
   pochi minuti dal primo `up`.
2. Carico della classe pilota: 12 pacchetti **distinti** (uno per discente,
   `demo_packages` li genera dentro l'immagine) e 12 discenti in lettura:
   ```bash
   docker run --rm --network none -v "$PWD/packages:/out" asso-arena:local      python -m infra.tools.demo_packages --out /out --learners $(cat roster.txt)
   python3 -m infra.tools.loadtest --base-url http://127.0.0.1:8080 --tokens-file tokens.json      --edition-id <ID> --packages-dir packages --min-students 12 --p95-budget 2.0
   ```
   Atteso: exit 0 (tutti i pacchetti accettati, 12 validazioni, nessun 5xx, p95
   entro budget).
3. Stress dei laboratori con 12 workspace attivi:
   ```bash
   python3 -m infra.tools.labstress --containers $(docker ps --format '{{.Names}}' --filter name=asso-lab-)
   ```
   Registra exit status, memoria di picco per container ed eventi OOM
   (`docker inspect -f '{{.State.OOMKilled}}'`); RAM host libera > 0 a fine prova.
4. Prova di ripristino come in §4 con esito `ok` e file dei workspace ritrovati.
5. Registrare i numeri in `reports/P13-infra.md`; se i limiti cambiano,
   aggiornare `compose.yml`, i default di `workspaces.py` e rieseguire
   `tests/test_infra_budget.py`. I limiti restano **provvisori** finché non
   sono misurati.

## Risoluzione dei problemi

| Sintomo | Causa probabile | Azione |
|---|---|---|
| `set POSTGRES_PASSWORD in infra/.env` | `.env` mancante o passato senza `--env-file` | ripetere il passo 1 |
| `api` unhealthy | migrazioni non applicate / password errata | `docker compose logs migrate api` |
| validazioni che falliscono con "strict isolation unavailable" | seccomp bloccato dal runtime dei container o sistema non Linux | non usare `seccomp=unconfined`; verificare Docker ≥ 25 e kernel con seccomp; il runner fallisce chiuso, nessun fallback |
| `unauthorized` ovunque | token errato o scaduto | riprovisionare con `admin provision` (o `onboard`) |
| container lab ucciso | oltre 384 MiB | `docker inspect` → `OOMKilled`; ridurre il batch o ridimensionare |
