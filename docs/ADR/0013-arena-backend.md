# ADR-0013 — Backend Arena e persistenza dei tornei

Stato: **Accepted** (recheck indipendente PASS su `39f43fd`, review
`2293583`, CI `46956424246` verde; sign-off umano 2026-12-02: "P11 pass e
ADR-0013 approvato")
Data: 2026-12-02 (proposta e accettata)
Step: P11

Il PRD §2 prevede FastAPI e PostgreSQL per l’Arena. CP11 richiede un
torneo completo con otto modelli demo, quote, isolamento, job idempotenti,
recovery e risultati verificabili. P05 fornisce il runtime isolato, P06
il formato degli errori HTTP, P10 il calendario, il registro per la
prova ufficiale e il verificatore dei risultati.

## Decisioni proposte

### Processo API, runner e database

FastAPI serve l’API. PostgreSQL conserva byte originali dei pacchetti
`.asso`, hash, metadati, stato di validazione, iscrizioni, snapshot
ordinati dei tornei, job, report, edizioni e audit. Conservare il
pacchetto nel DB permette di pubblicare registro, byte e audit nella
stessa transazione. Impostare limiti espliciti all'uso dello storage.
Le migrazioni sono parte dello step. La scelta del driver e delle
versioni esatte si chiude con installazione verificata su tutte le
versioni Python di CI.

Un runner separato dall’API acquisisce il job con transazione breve
e lease. Il lease usa l’orologio del DB e un token assegnato al
tentativo. Heartbeat e completamento devono verificare il token e
la validità del lease. Un processo con lease scaduto perde il diritto
di finalizzare il job. Il calcolo avviene fuori dalla transazione.
Un indice univoco impedisce di accodare due volte lo stesso snapshot.
Per un torneo si conserva l’intero report P10 con il suo digest.

### Validazione e isolamento

I byte caricati rimangono in attesa di validazione. Lo smoke test
P05 viene effettuato dal runner con isolamento stretto. I tornei
usano `open_package_entrant` e il processo isolato per ogni modello
attivo nell’esecuzione, nel rispetto delle quote. Il budget effettivo
è quello applicato dal runtime entro i limiti P10. Linux è il
target per questa esecuzione. Un ambiente senza isolamento stretto
rifiuta il job, con errore tracciabile. Il percorso P06 resta
separato nel proprio package.

### Tornei, recovery e autorità del ledger

Per lo sviluppo il runner riusa `run_bench` e `build_report`.
Per l’ufficiale usa `BenchPlan`, `HoldoutLedger` e `run_holdout`.
Per entrambi usa `verify_report`. Un job rappresenta l’intero
torneo. L’ordine delle giocate e il punteggio dei forfait sono
quelli di P10. Il report è certificato soltanto quando il
verificatore restituisce `certified=true`.

Per ogni edizione ufficiale c’è un solo ledger P10 su storage locale
persistente. In PostgreSQL il runner registra sequenza e digest della
testa verificata del ledger insieme a snapshot, stato e audit. Un
lock PostgreSQL per edizione, mantenuto per tutta l’operazione
ufficiale su una connessione dedicata, serializza congelamento,
esecuzione e riconciliazione. In aggiunta P10 usa il proprio lock
per ogni scrittura del ledger. Rileggere e verificare la catena
prima di operare. Verificare che il file contenga l’ancora salvata
alla sequenza attesa e che la sua testa attuale coincida con essa
prima di autorizzare un nuovo avvio. Inizializzare l’ancora al
sorgere dell’edizione e aggiornare dopo il congelamento o l’esito
dell’esecuzione, mantenendo il valore precedente nell’audit.
Il DB conserva l’ancora anche se un file ledger viene rimosso o
troncato.

La scrittura del ledger e la transazione PostgreSQL sono operazioni
distinte. Una divergenza blocca gli avvii automatici e richiede
riconciliazione in esclusiva. L’operatore verifica che il precedente
ancoraggio sia presente e che la coda della catena corrisponda
alle attività registrate. Può ancorare una coda verificata con
evidenza nell’audit. Un’ancora assente dal ledger richiede il
ripristino da una fonte attendibile prima di proseguire.
L’operatore risolve manualmente eventuali lock orfani dopo aver
confermato che il runner sia fermo.

Un crash prima del claim può consentire un nuovo tentativo dopo
i controlli. Dal claim in poi il tentativo e i modelli sono
consumati per quell’edizione. Se il report è già disponibile e
corrisponde al risultato registrato, si può finalizzare a partire
da quell’artefatto. Se manca dopo il claim, registra lo stato di
interruzione e l’evidenza disponibile. Ripetere l’holdout
altererebbe il contratto P10. I forfait tecnici seguono ADR-0012.
Il recovery automatico da errore infrastrutturale con lease scaduto
è ammesso per validazioni e tornei di sviluppo, entro un limite
finito.

### Identità, accesso e audit

Proposta P11 per l’Arena privata. Usa credenziali bearer opache
individuali, provisionate dall’operatore con uno strumento
amministrativo locale. Conserva soltanto verificatori di token
ad alta entropia. Associa ogni principal a stato, ruolo e identità
di audit. Supporta scadenza, revoca e rotazione. Servi le
credenziali solo su trasporto protetto fuori dal loopback.

Admin globale per operazioni e audit. Coach vincolato alle proprie
edizioni e ai modelli autorizzati. Student accede a risultati
pubblicati delle proprie edizioni. Controlla ruolo e appartenenza
nel service layer. L’autenticazione di P11 è una proposta da
confermare per il contratto P12. Login con password, JWT, refresh
token e integrazioni di identità potranno essere valutati quando
servirà un flusso di accesso per la UI.

Scrivi gli eventi di mutazione nell’audit insieme alla transazione
di dominio. Registra attore, azione, risorsa, timestamp UTC,
correlazione ed esito. Filtra dati sensibili. Nessuna API pubblica
modifica o cancella gli eventi. Le credenziali del servizio non
devono poter modificare gli eventi già scritti. Il controllo si
estende al log applicativo per errori e rifiuti che non arrivano
al commit.

## Alternative esaminate

- SQLite e migrazione successiva. La prima bozza lo assumeva già
  approvato. PostgreSQL è il requisito corrente del PRD e permette
  di verificare le transazioni e il locking usati dal piano.
- Job per singola giocata. Richiederebbe preservare in Arena ordine,
  identità delle quattro postazioni e semantica dei guasti P10.
  Il job per torneo usa il runner esistente e mantiene un solo
  percorso di calcolo.
- JWT e password locali. Richiedono emissione, gestione del ciclo
  delle password e scelte di sessione oltre al controllo di ruolo.
  La credenziale individuale provisionata copre l’Arena privata
  prevista per il backend iniziale. Il contratto va confermato
  prima dell'integrazione P12.

## Limiti e verifiche

P11 consegna l’API e il runner con concorrenza limitata. P12 consegna
l’interfaccia. P13 gestisce il deployment e i backup operativi.
L’ancora salva il confronto con l’ultima testa nota se cambia il
solo file. Un operatore con controllo su DB e storage può alterare
entrambi. Il timeout decisionale rimane quello del runtime. Le
quote configurate e i limiti effettivi vanno misurati nel demo
CP11 e registrati nel report.

## Accettazione

Gate finale 2026-12-02: recheck indipendente **PASS** su `39f43fd`
(review `2293583`). CI `46956424246`: Quality 3.12/3.14 (1.174 passed),
migrazioni e integrazione PostgreSQL, suite Arena e demo CP11 strict verdi;
secret scan e dependency inventory verdi. Il reviewer ha verificato con P10 i
report completi dell'artifact `15646827299`: clone 224/224 e mixed
1.680/1.680 rigiocati, otto entrant distinti, zero forfeit; holdout di test
224/224 e certificato. Sign-off umano: le decisioni di questo ADR sono
**accettate**. Il merge `p11-arena-backend` → `main` segue questo record.
