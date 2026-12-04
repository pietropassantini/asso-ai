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
python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # una volta per ciascun segreto
$EDITOR infra/.env      # POSTGRES_PASSWORD e ARENA_ADMIN_BOOTSTRAP_TOKEN
mkdir -p infra/backups && chmod 700 infra/backups
sudo chown 10001:10001 infra/backups   # il container di backup gira come uid 10001
```

`infra/.env` è ignorato da git. Non committare mai i segreti.

## 2. Avvio dello stack

```bash
docker compose -f infra/compose.yml --env-file infra/.env up -d --build
python3 -m infra.tools.healthcheck --api http://127.0.0.1:8080 --web http://127.0.0.1:8080
```

`migrate` applica le migrazioni e termina; `api`, `runner`, `web` e `db` restano
attivi. L'UI è su `http://127.0.0.1:8080` (solo loopback). Per esporla alla rete
usare un reverse proxy TLS davanti (Caddy, Traefik, nginx) e poi
`WEB_BIND=0.0.0.0` solo se il proxy è su un'altra macchina: **non esporre mai la
porta 8080 in chiaro**, il bearer viaggia nell'header.

Primo accesso: creare edizione e credenziali con l'admin CLI (il token di
bootstrap serve solo a questo):

```bash
alias arena='docker compose -f infra/compose.yml --env-file infra/.env run --rm --no-deps api python -m asso.arena.admin'
arena create-edition --name "Pilot 2027"
arena provision --label teacher --role coach --edition <EDITION_ID> --admin-token "$ARENA_ADMIN_BOOTSTRAP_TOKEN"
arena provision --label ada --role student --edition <EDITION_ID> --admin-token "$ARENA_ADMIN_BOOTSTRAP_TOKEN"
```

Il token di ogni principal è mostrato **una sola volta**: consegnarlo al
discente e non registrarlo.

Per usare `$ARENA_ADMIN_BOOTSTRAP_TOKEN` nella shell: `set -a; . infra/.env; set +a`.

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
printf '%s\n' ada-lovelace alan-turing grace-hopper > roster.txt     # fino a 24 id
python3 -m infra.tools.workspaces generate --roster roster.txt --out infra/compose.workspaces.yml
docker build -f infra/docker/lab.Dockerfile -t asso-lab:local .
docker compose -f infra/compose.yml -f infra/compose.workspaces.yml --env-file infra/.env \
  --profile labs up -d
docker exec -it asso-lab-ada-lovelace bash        # shell del discente
```

I file sopravvivono a ricreazione e aggiornamento dei container. Il caricamento
del modello `.asso` avviene dal browser (UI) o dal docente, non dal laboratorio
(che non ha rete). **Quota disco** (2 GiB per workspace, i volumi Docker non
hanno limiti portabili): controllo periodico a cura dell'operatore.

```bash
python3 -m infra.tools.workspaces quota --root infra/workspaces --limit 2g   # exit 1 se qualcuno supera
```

Per ridimensionare: `generate --memory 320m --cpus 0.25`, poi ricreare i container.
Il budget complessivo (stack + N workspace) è verificato da `tests/test_infra_budget.py`.

## 4. Backup e ripristino

Il bundle contiene database, storage dell'Arena (**ledger e chiavi holdout, che
sono segreti**) e i workspace. È creato `0700`/`0600`: tenerlo fuori da supporti
condivisi, idealmente cifrato a riposo.

```bash
docker compose -f infra/compose.yml --env-file infra/.env --profile ops run --rm backup
# cron notturno, ad es. alle 03:00:  0 3 * * *  cd /opt/asso && docker compose ... run --rm backup
```

Prova di ripristino (da eseguire prima del corso e dopo ogni aggiornamento):

```bash
B=$(ls -d infra/backups/asso-backup-* | tail -1)
python3 -m infra.tools.backup verify "$B"                      # checksum di ogni parte
docker compose -f infra/compose.yml --env-file infra/.env --profile ops run --rm backup \
  sh -c 'python -m infra.tools.backup drill /var/backups/asso/'"$(basename $B)"   # ledger, chiavi, pg_restore --list
```

Ripristino reale in un database scratch (non tocca quello in produzione):

```bash
docker compose -f infra/compose.yml --env-file infra/.env exec db createdb -U asso asso_restore
docker compose -f infra/compose.yml --env-file infra/.env --profile ops run --rm \
  -e BACKUP_DATABASE_URL="postgresql://asso:<password>@db:5432/asso_restore" backup \
  sh -c 'python -m infra.tools.backup restore /var/backups/asso/'"$(basename $B)"' --storage-dir /tmp/restored'
```

Ripristino di emergenza: fermare `api` e `runner`, svuotare/ricreare database e
volume `arena-storage`, eseguire `restore` verso il database e `--storage-dir`
reali (con `--force` solo dopo aver verificato di sovrascrivere la cosa giusta),
riavviare. Il restore rifiuta bundle con checksum errati, archivi con percorsi
assoluti, `..`, link o device, e target non vuoti senza `--force`. Dopo il
ripristino il `drill` ricontrolla la catena hash del ledger: una catena rotta
blocca le esecuzioni ufficiali (ADR-0013) e va riconciliata dall'operatore.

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

1. Macchina pulita: seguire §1–§3 da zero e annotare i tempi. Esito atteso:
   `healthcheck` ok entro pochi minuti dal primo `up`.
2. `docker stats --no-stream` con 12 workspace avviati e inattivi, poi con 12
   addestramenti contemporanei (`python -m asso.lab`): nessun OOM
   (`docker inspect -f '{{.State.OOMKilled}}'`), RAM host libera > 0.
3. Carico della classe pilota (12 discenti + upload del docente):
   `python3 -m infra.tools.loadtest --base-url http://127.0.0.1:8080 --tokens-file tokens.json --edition-id <ID> --package model.asso --p95-budget 2.0`
   con `tokens.json` = `{"coach": "...", "students": {"ada-lovelace": "..."}}`
   (file `0600`, da cancellare dopo la prova). Esito atteso: exit 0.
4. Prova di ripristino come in §4 con esito `ok`.
5. Registrare i numeri misurati in `reports/P13-infra.md` e, se i limiti sono
   da cambiare, aggiornare `compose.yml`, i valori di default di `workspaces.py`
   e rieseguire `tests/test_infra_budget.py`.

## Risoluzione dei problemi

| Sintomo | Causa probabile | Azione |
|---|---|---|
| `set POSTGRES_PASSWORD in infra/.env` | `.env` mancante o passato senza `--env-file` | ripetere il passo 1 |
| `api` unhealthy | migrazioni non applicate / password errata | `docker compose logs migrate api` |
| validazioni che falliscono con "strict isolation unavailable" | seccomp bloccato dal runtime dei container o sistema non Linux | non usare `seccomp=unconfined`; verificare Docker ≥ 25 e kernel con seccomp; il runner fallisce chiuso, nessun fallback |
| `unauthorized` ovunque | token errato o scaduto | riprovisionare con `arena provision` |
| container lab ucciso | oltre 384 MiB | `docker inspect` → `OOMKilled`; ridurre il batch o ridimensionare |
