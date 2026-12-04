# P14 — Academy: giornate 1–5

**Stato** `DONE` · **Branch** `p14-academy`

Base `0a5a9990d933b83134a186c4a86f67a3ee55a9f6`. P07 DONE (`40fecec`),
P13 APPROVED e integrato (`0a5a999`). Entrambi gli ancestor sono verificati
su `origin/main`. PRD §4 CP14, §5–6, ADR-0002/0005/0007/0009/0012/0015.

## Consegna iniziale · `eefc173`

Tree Git di `academy/` verificato: `f53d607c444b2debc55306cd664576a4339a6edd`.

Cinque pacchetti da 480 minuti con dispensa, script video, notebook guidato su
un problema distinto, starter, checkpoint automatici, quiz, sfida e benchmark.
Journal e rubrica sono condivisi. La guida docente contiene chiavi, soluzioni e
recuperi. Lo ZIP riproducibile con 54 file è stato estratto in un percorso
indipendente dal repository ed eseguito via shell con Python. SHA-256 dello ZIP
finale `3f5810edf80148f2e4e03625f822da52541e844f2edbe8275b0f9af933b2a4e8`.

Per la Rookie Cup i discenti consegnano un JSON di pesi interi sulle feature
delle azioni. Il compilatore produce un modello deterministico stateless. I
test coprono schema, ordini e parità degli score. Per la Neural Cup si
consegnano modelli `.asso`. I due percorsi riusano P05/P10 con un worker
strict per entrante, istanze per posto e smazzata, rotazione e scambio delle
squadre, replay e audit dei forfeit. La graduatoria d'aula si calcola sul
namespace di sviluppo.

## Evidenze di esecuzione

| Prova | Configurazione e risultato |
|---|---|
| Giorno 1 | Soluzione di recupero con `academy.practice.soak(1000, 23)`: Due run con digest identico. 1.000 smazzate, 40.000 mosse, stati finali validi e replay verificati. Digest `e16c747aac3d004cb73031fc9d76f4aa484c95932bebf987e6777486075d004d`. |
| Giorno 2 | Soluzione di recupero con `academy.practice.paired(Path("academy/day02/weights.json"), 32, 100)`: 64 smazzate, 32 coppie con distribuzione comune. Digest `8f62c347ecd2b6f540aea0ba16fe77458f1ddb10e83cced34575ca605f327e1b`. |
| Giorni 3–4 | Checkpoint con soluzioni docente: forme, singolo candidato, input errati, differenze centrali su tutti i parametri, discesa della loss train e validation su una riga separata. |
| Giorno 5 | `generate` con Classic, seed 45000, 24 mani, 960 decisioni; audit con split seed 13, validation 0,25: 18/6 distribuzioni disgiunte. SHA-256 dataset `45e494925278ddd1bb7fb58d5e61dc7a2abce15a3aecd665774d9b8c310972d5`. |
| PyTorch CPU | `train --backend torch`, seed 71 e 72, 3 epoche, strato 16, batch 16. Pacchetti `51a819c58cef5e2df147df4c327ee5b51062735882aa5dd75b53bc815991aad5` e `f89346b13970863917fa4375154e61eec50a853a06574dbdb2c65f5ff53e826a`. |
| Gioco ed export | `asso validate` sul seed 71 in strict: accordo argmax 100% su 80 osservazioni, scarto massimo assoluto 4,77e-6. `asso play` con seed 47000: 40 mosse e digest `cd2ed5aa72bc26ec6871ce6eac0ebed0e6899f812b96b65de9a04536f0426493`. `asso.lab compare` ha completato 16 smazzate per baseline, Random e Classic. |
| Rookie Cup | `academy.teacher.cups rookie`, 2 entranti, 2 distribuzioni da indice 100, zero forfeit. `asso.bench verify`: 16/16 replay, digest `cea76360d1d2bff98cddd947f13e07091e8e0c942beedcda281f8929b7ce466a`. |
| Neural Cup | `academy.teacher.cups neural`, 2 entranti, 2 distribuzioni da indice 101, zero forfeit. `asso.bench verify`: 16/16 replay, digest `baf25a42b005f4e0badf71ef9b8ef31f0934e7f196ae86e3a30c114ea75bd0b8`. |

I comandi della prova docente sono in [academy/teacher/README.md](../academy/teacher/README.md)
e quelli del training discente in [academy/day05/benchmark.md](../academy/day05/benchmark.md).
Le prove delle missioni hanno innestato in memoria le soluzioni in
`academy.teacher.solutions`, come nel test `complete_starters`. I cinque
notebook sono stati lanciati dalla directory estratta con
`python -m academy.notebook 01` fino a `05`.

## Qualità

- Ambiente Linux, Python 3.12.16, NumPy 2.5.5, PyTorch 2.15.0+cpu e
  ONNX Runtime 1.32.0. Installazione `pip install -e '.[dev,lab,arena]'
  --extra-index-url https://download.pytorch.org/whl/cpu`; 54 distribuzioni
  in `pip freeze --exclude-editable`, `pip check` verde. Nessun nuovo pin.
- `python -m pytest`: 1.338 passati, 8 skip e 18 deselezionati dalla configurazione standard.
- `python -m pytest tests/test_academy_p14.py`: 24 test. Verifica automatica
  del kit, dei cinque notebook, dei checkpoint con riferimento positivo e
  casi negativi, dei pesi invalidi e delle due Cup con replay.
- `ruff check .`, `ruff format --check .`, `mypy` e
  `mypy --explicit-package-bases src tests academy` verdi.
- `tests/test_secrets.py` e `gitleaks git --redact --exit-code 1 .` verdi.
  Gitleaks 8.30.1 verificato con il checksum del workflow, 179 commit analizzati.

## Integrazione teorica

Il [percorso di costruzione dell'agente](../academy/teoria.md) introduce
il contratto tra motore e politica, la progressione da Random a scorer
appreso e gli strumenti necessari per ogni fase. Le cinque dispense
seguono i 90 minuti di teoria già previsti per giornata. Includono
spiegazioni, esempi svolti a lavagna e domande di comprensione prima del
laboratorio. Il piano docente rimanda alle dispense.

Tree Git di `academy/`: `fdc7e489b6828ac36ac786c0822a700003699805`.
Lo ZIP discente contiene 55 file. SHA-256
`60de810f83ec33442c077d9a36b1ea4f7a9422ac127df9bed4548c05c31629dc`.

- `python -m pytest tests/test_academy_p14.py tests/test_secrets.py`: 25
  passati. Il test dello ZIP verifica indice, cinque rimandi alle dispense,
  durata teorica di 90 minuti al giorno e assenza di materiale docente.
- Rimandi controllati nel kit estratto e notebook 01–05 eseguiti dalla
  directory di estrazione. Verificati i calcoli d'esempio su differenza
  centrale, aggiornamento del peso e cross-entropy.
- `ruff check .`, `ruff format --check .`, `mypy` e
  `mypy --explicit-package-bases src tests academy` verdi.

I 90 minuti indicano il programma di docenza. La durata effettiva in aula
si misura nel pilot.

## Lezioni HTML interattive

Il kit apre da `academy/teoria/index.html`. Le cinque lezioni usano CSS
e JavaScript locali. Simulano osservazione e politica, scoring e
pareggio canonico, forward a batch variabile, gradient descent,
softmax e split per distribuzione. Ogni giornata comprende una
verifica di comprensione con feedback.

Tree Git di `academy/`: `baade8512a1790a74a7ebcb8d4d45c7381db76b3`.
Lo ZIP generato con `python -m academy.teacher.distribute` contiene 63
file. SHA-256 `82d55cb00a857446f0bf032a844529340ff4bd21227e1a368d59e96edd414338`.

- Chromium 158 su `file://`, dalla cartella estratta e in modalità
  offline. Verificate le sei pagine a 1280 e 360 px, le risposte corrette
  ed errate dei cinque quiz, la scelta ripetibile, il caso senza mosse,
  il pareggio dopo riordino, il singolo candidato, due learning rate,
  la loss con target variabile e lo split valido o rifiutato. Nessuna
  richiesta di rete o errore JavaScript.
- `node --check academy/teoria/lezioni.js` verde.
  `python -m pytest tests/test_academy_p14.py tests/test_secrets.py`:
  25 passati. Il test dello ZIP controlla anche i rimandi e gli asset
  delle sei pagine. Ruff e mypy verdi.

## Esito della revisione e autorizzazione · 2026-12-04

Pietro ha comunicato il PASS di P14 e autorizzato il merge sul commit
`49a99e4`. La CI #154 ha fallito nei due job Quality, in Arena PostgreSQL
e in Infrastructure. FastAPI 0.165.0 passa al logger argomenti posizionali
che OpenTelemetry API 1.46.0 richiede come keyword. Gli extra `dev` e
`arena` fissano OpenTelemetry API a 1.45.3, la versione dell'ambiente
locale con cui sono stati verificati i checkpoint. Il pin è incluso nel
gate CI prima del merge. Il backlog conserva la chiusura di P13 su `main`.

## Limiti aperti

L'esecuzione documentata usa un host Linux. La misura del training CPU ha
raggiunto 443.572 KiB di RSS di picco (`resource.RUSAGE_CHILDREN`), circa
433 MiB. Il limite provvisorio di P13 è 384 MiB. La guida docente assegna
training e inferenza strict a una postazione Linux CPU per il giorno 5. Rimangono da ripetere l'estrazione
nel container P13 e le misure di aula su 4 core e 8 GiB. La prova a due
entranti copre il flusso dei tornei didattici su distribuzioni pubbliche.
Tempi d'aula, carico della classe e rendimento strategico richiedono le
rispettive verifiche. La PR #1 ha integrato P14 in `main` al commit `7f6b158`.

## Integrazione su main · 2026-12-04

La [CI #155](https://github.com/pietropassantini/asso-ai/actions/runs/47400254696)
e la [CI #156 della PR](https://github.com/pietropassantini/asso-ai/actions/runs/47400311831)
sono verdi sul commit `e4a52f9`. In locale, `python -m pytest` ha
completato 1.338 test, con 8 skip e 18 deselezionati. `pip check`,
Ruff e mypy sono verdi. Il merge della PR #1 è `7f6b158` e ha
lo stesso tree verificato del branch di integrazione.
