# ASSO AI Championship — PRD v0.1

Stato: DRAFT, da approvare. Destinazione proposta: `docs/PRD.md` nel futuro repository `asso`.

## 1. Visione e perimetro
Corso professionale di 80 ore (10 giornate da 8 ore) per programmatori senza prerequisiti ML. Ogni discente costruisce un modello decisionale originale per lo Scopone scientifico, lo addestra, lo esporta e lo confronta in tornei. Nessuna promessa di raggiungere il livello di un esperto umano. Il corso valuta comprensione e metodo oltre alla forza di gioco.

P0: Engine, Protocol, SDK, Runtime, formato .asso, Lab, Bench, Arena, Academy, deployment e pilot. P1: Hub pubblico, gioco umano online, GPU runtime, modelli ricorrenti avanzati, altri giochi. Nessuna scommessa o premio monetario previsto.

## 2. Architettura e requisiti
- Engine Python puro, headless, deterministico, autorità esclusiva sullo stato completo e sulle mosse legali. Regolamento versionato: 4 giocatori, coppie opposte, 40 carte, 10 a testa, tavolo inizialmente vuoto. Formalizzare priorità presa di pari valore, combinazioni, ultima presa, scope finali, primiera, pareggi, carte residue e fine partita prima di implementare.
- Protocol versionato: osservazione per posto, mano propria, tavolo, storico pubblico ordinato, punteggi pubblici, posizione e azioni legali. Mai mani altrui, seed di valutazione o stato RNG. Azione = carta giocata e insieme di carte catturate, identificatore canonico. Stato del modello separato per posto e smazzata.
- SDK Python: agent interface, encoder, replay, export, test di conformità, adapter multi-agente. Il motore non dipende dal runtime.
- Runtime: NumPy didattico e ONNX Runtime CPU ufficiale. Input canonico osservazione + mossa candidata, batch di N mosse, output N score finiti; argmax con tie-break documentato. Encoder ufficiale versionato; personalizzazione tramite operazioni dichiarative consentite o grafo ONNX, non Python arbitrario in torneo. Supporto ricorrente opzionale dopo MVP. Nessuna strategia nel runtime.
- .asso: ZIP con manifest.json, model.onnx, encoder.json opzionale, model-card.md e checksums.sha256. Versioni formato/regole/protocollo, hash, forme e tipi input/output, precisione, limiti. Metadati dichiarati non equivalgono a risultati certificati. Rifiutare path traversal, symlink, zip bomb, file esterni, operatori custom, grafi non conformi. Worker isolato senza rete, filesystem minimo, limiti CPU/RAM/tempo; nessun pickle non fidato.
- CLI: inspect, validate, play, match, bench, serve. REST per inferenza e sessioni con autenticazione e quote; benchmark embedded senza HTTP. Arena con FastAPI, Angular e PostgreSQL; replay, leaderboard, caricamento, gestione edizioni e ruoli. Docker per laboratori. Hub pubblico differito.
- Lab: NumPy, PyTorch, dataset sintetici, split per smazzata, imitation learning, RL con transizioni fra turni dello stesso agente, reward di squadra, self-play con pool congelato. Log di seed, hash, configurazione, versioni e budget. CPU obbligatoria come percorso base; Sirio opzionale per esperimenti.

## 3. Governance degli agenti
Monorepo con `src/asso/{engine,protocol,sdk,runtime,lab,bench,arena}`, `web/`, `academy/`, `tests/`, `docs/`, `experiments/`, `infra/`. File obbligatori: AGENTS.md, BACKLOG.md, docs/ADR/, docs/steps/, reports/.
Stati: TODO → IN_PROGRESS → WAITING_INDEPENDENT_REVIEW → APPROVED → DONE; BLOCKED per impedimenti. Un agente implementa, un altro verifica in modo indipendente; approvazione umana per modifiche di scope, contratti, soglie o rilascio. Branch per step, main protetto, merge solo dopo gate. Nessun dato segreto nel repository.
Ogni prompt sotto è preceduto da questo contratto comune: leggi PRD, AGENTS.md, ADR e backlog; verifica dipendenze e commit; implementa solo lo step assegnato; aggiungi test positivi, negativi e regressione; esegui suite, lint e type check; registra comandi, esiti, hash e limiti in reports/<step>.md; aggiorna backlog; non dichiarare PASS senza evidenza; fermati in WAITING_INDEPENDENT_REVIEW. Il revisore ripete i test, verifica requisiti e rischi, registra PASS/FAIL con rilievi bloccanti. Nessun merge automatico su FAIL.

## 4. Roadmap operativa

### P00 — Bootstrap e sanificazione
Difficoltà stimata: 2/10. Dipendenze: —. Stato: TODO.

**Prompt agente:** Inizializza monorepo, ambienti Python bloccati, CI, licenze, ADR, backlog e template prompt/review.

**Checkpoint CP00:** Clone pulito installabile; CI verde; secret scan e inventario dipendenze; nessun codice estraneo.

### P01 — Regolamento e specifiche
Difficoltà stimata: 5/10. Dipendenze: 00. Stato: TODO.

**Prompt agente:** Formalizza variante, punteggi, turni, casi limite e contratti; crea fixture manuali da far approvare a un esperto.

**Checkpoint CP01:** Fixture con prese multiple, priorità, primiera, ultima mossa e pareggi approvate; rules_version congelata.

### P02 — Engine
Difficoltà stimata: 5/10. Dipendenze: 01. Stato: TODO.

**Prompt agente:** Implementa motore puro, generatore azioni, punteggio, replay e RNG iniettato.

**Checkpoint CP02:** 10.000 smazzate casuali senza perdita/duplicazione carte; 40 mosse per smazzata; replay identico; fixture tutte PASS.

### P03 — Protocol e SDK
Difficoltà stimata: 6/10. Dipendenze: 02. Stato: TODO.

**Prompt agente:** Implementa viste per posto, serializzazione, encoder canonico, interfaccia agente e adapter multi-agente.

**Checkpoint CP03:** Test di non interferenza: stati con mani nascoste diverse ma stessa osservazione producono identico input; azioni stabili; test contratti.

### P04 — Baseline
Difficoltà stimata: 5/10. Dipendenze: 03. Stato: TODO.

**Prompt agente:** Crea Random, Greedy e Classic con euristiche documentate e seed controllati.

**Checkpoint CP04:** Tutte mosse legali; riproducibilità; confronto paired su seed di sviluppo; nessuna forza presunta.

### P05 — Runtime e formato
Difficoltà stimata: 7/10. Dipendenze: 03. Stato: TODO.

**Prompt agente:** Implementa loader .asso, backend NumPy/ONNX, scoring batch, selezione e validazione, CLI inspect/validate.

**Checkpoint CP05:** Parità NumPy/ONNX entro tolleranza FP32 proposta 1e-5 assoluta + 1e-4 relativa; test NaN, shape, archive malevoli, timeout e isolamento.

### P06 — CLI e server
Difficoltà stimata: 5/10. Dipendenze: 04,05. Stato: TODO.

**Prompt agente:** Implementa play/match/bench/serve, sessioni e metriche, auth e quote.

**Checkpoint CP06:** Test end-to-end CLI/REST; reset sessioni; nessuna contaminazione tra posti; errori documentati.

### P07 — Dataset e training supervisionato
Difficoltà stimata: 6/10. Dipendenze: 04,05. Stato: TODO.

**Prompt agente:** Genera dataset da baseline, split per smazzata, rete NumPy didattica e modello PyTorch esportabile.

**Checkpoint CP07:** Zero overlap fra split; loss e metriche registrate; modello esportato gioca legalmente; confronto con Random e Classic.

### P08 — Reinforcement learning
Difficoltà stimata: 8/10. Dipendenze: 07. Stato: TODO.

**Prompt agente:** Implementa DQN con azioni candidate, reward di squadra, replay e transizioni coerenti; confronta con baseline congelate.

**Checkpoint CP08:** Training riproducibile su CPU; almeno 3 seed di training; report di qualità e tempi; nessuna promessa di miglioramento senza evidenza.

### P09 — Self-play e cooperazione
Difficoltà stimata: 9/10. Dipendenze: 08. Stato: TODO.

**Prompt agente:** Implementa pool avversari/compagni, checkpoint, valutazione mixed e memoria pubblica; addestra ASSO Zero.

**Checkpoint CP09:** Ciclo completo, test di separazione dello stato, ablation storico, confronto con almeno 3 compagni e avversari esclusi dal training.

### P10 — Bench ufficiale
Difficoltà stimata: 8/10. Dipendenze: 04,05,09. Stato: TODO.

**Prompt agente:** Congela protocollo statistico e budget prima della valutazione; implementa paired deals, rotazione posti, report e rating.

**Checkpoint CP10:** Simmetria, test di permutazione, CI per blocchi di distribuzione, seed riservati, hash e replay; nessun tuning su holdout.

### P11 — Arena backend
Difficoltà stimata: 7/10. Dipendenze: 10. Stato: TODO.

**Prompt agente:** Implementa registry privato, upload, worker isolati, scheduler, tornei clone/mixed, audit e gestione errori.

**Checkpoint CP11:** Torneo completo con 8 modelli demo; job idempotenti, recovery, quote e test di isolamento; risultati verificabili.

### P12 — Arena UI
Difficoltà stimata: 6/10. Dipendenze: 11. Stato: TODO.

**Prompt agente:** Realizza UI Angular per iscrizione, upload, replay, classifiche, risultati e dashboard docente.

**Checkpoint CP12:** Flussi E2E discente/docente; accessibilità base; replay non rivela mani durante partita attiva; risultati coerenti col backend.

### P13 — Infrastruttura e laboratori
Difficoltà stimata: 7/10. Dipendenze: 07,11. Stato: TODO.

**Prompt agente:** Crea immagini Docker, workspace persistenti, quote, backup, monitoring e guida installazione CPU.

**Checkpoint CP13:** Installazione pulita su macchina 4 core/8 GB; prova ripristino; test concorrenza per classe pilota proposta di 12 discenti.

### P14 — Academy: giornate 1–5
Difficoltà stimata: 6/10. Dipendenze: 07,13. Stato: TODO.

**Prompt agente:** Produci teoria, esempi separati dal problema, starter kit, test, quiz e rubriche per le prime cinque giornate.

**Checkpoint CP14:** 5 pacchetti completi da 8 ore; test automatici; soluzioni docente separate; Rookie e Neural Cup eseguibili.

### P15 — Academy: giornate 6–10
Difficoltà stimata: 8/10. Dipendenze: 09,10,13,14. Stato: TODO.

**Prompt agente:** Produci materiale RL, self-play, memoria, cooperazione e deployment; prepara checkpoint di recupero e tornei.

**Checkpoint CP15:** 5 pacchetti completi; ogni laboratorio eseguibile entro finestra; percorso base senza GPU; Evolution e Grand Championship pronti.

### P16 — Validazione integrata
Difficoltà stimata: 8/10. Dipendenze: 12,15. Stato: TODO.

**Prompt agente:** Esegui dry-run completo, test di carico, sicurezza e riproducibilità; misura tempi reali e correggi problemi.

**Checkpoint CP16:** Nessun difetto critico/alto aperto; restore verificato; benchmark preregistrato; tutti i laboratori e tornei completabili.

### P17 — Pilot didattico
Difficoltà stimata: 8/10. Dipendenze: 16. Stato: TODO.

**Prompt agente:** Conduci corso pilota con programmatori senza ML; registra tempi, blocchi, comprensione e feedback.

**Checkpoint CP17:** Proposta: almeno 80% dei partecipanti completa i checkpoint base; nessuna giornata supera 8 ore; correzioni e nuova prova se necessario.

### P18 — Release Course Ready
Difficoltà stimata: 5/10. Dipendenze: 17. Stato: TODO.

**Prompt agente:** Congela release, materiale docente/discente, immagini, modelli, runbook, calendario e protocollo torneo.

**Checkpoint CP18:** Checklist finale firmata da responsabile tecnico e docente; tag v1.0; artefatti con hash; piano supporto e rollback.

## 5. Protocollo benchmark (proposta da congelare in P10)
Unità primaria: differenza punti di squadra per smazzata. Secondarie: vittorie/pareggi/sconfitte, punteggio medio, Elo con pareggio 0,5, latenza p50/p95, RAM, errori. Clone: A+A contro B+B; mixed: rotazioni bilanciate con partner e avversari diversi. Ogni distribuzione viene riutilizzata con scambio squadre e rotazione posti/mazziere secondo schema preregistrato. Analisi per blocchi di distribuzione, non trattare repliche correlate come indipendenti. Pilot su 1.000 distribuzioni, poi dimensionamento in base a varianza e differenza minima rilevante; intervalli 95% e correzione confronti multipli quando applicabile. Holdout privato, modello congelato per hash, nessuna selezione sul test. Rating separati per clone/mixed; punti e incertezza sempre visibili. Torneo spettacolo separato dalla classifica scientifica.
Budget iniziali da misurare: 1 core per worker, 512 MiB RAM, 100 ms per decisione, modello massimo 20 MiB; budget training uguale per discente, misurato e pubblicato prima del corso. Timeout/mossa invalida: sconfitta tecnica secondo regole pubblicate, audit e possibilità di contestazione. Non usare fallback silenzioso. Rookie Cup ammette agenti deterministici in worker isolati separati; tornei neurali richiedono .asso. Niente accesso alla rete o stato condiviso tra compagni.

## 6. Academy — 80 ore
Ogni giornata: 1,5h teoria, 1,5h esempio guidato, 1h laboratorio, 2h missione, 1h ottimizzazione, 1h checkpoint/benchmark. Pausa pranzo esclusa. Esempi guidati su problemi differenti dallo Scopone quando possibile. Checkpoint base funzionali, sfide avanzate non obbligatorie; non penalizzare risultati sperimentali negativi ben documentati.

| Giorno | Concetti | Missione e checkpoint base | Ottimizzazione libera |
|---|---|---|---|
| 1 | Agenti, osservazioni, azioni, Python | Agente casuale; 1.000 smazzate valide | Rappresentazione stato |
| 2 | Euristiche, probabilità, feature | Agente deterministico; confronto paired con Random | Strategia e pesi; Rookie Cup |
| 3 | Neurone, matrici, attivazioni | Forward MLP NumPy; test numerici | Architettura e input |
| 4 | Loss, gradienti, backprop | Addestrare rete; verificare gradienti e validation | Ottimizzatore e loss |
| 5 | PyTorch, dataset, imitation | Modello supervisionato esportato e giocabile | Dati, architettura; Neural Cup |
| 6 | RL, reward, DQN | Ciclo RL e confronto con modello precedente | Reward e iperparametri |
| 7 | Self-play, pool, checkpoint | Ciclo self-play riproducibile | Selezione avversari; Evolution Cup |
| 8 | Informazione incompleta, memoria | Confronto con/senza storico | Feature, GRU opzionale |
| 9 | Cooperazione, generalizzazione | Test con 3 tipi di partner e avversari nuovi | Training mixed, pianificazione opzionale |
| 10 | Export, inferenza, statistica | Validazione .asso e consegna | Tuning su sviluppo; Grand Championship |

Ogni pacchetto contiene lesson.md, dispensa, script video, notebook guidato, starter, test, quiz con chiavi separate, challenge, benchmark, journal template, guida docente e checkpoint di recupero. Soluzioni ottimali non distribuite. Valutazione: checkpoint 30%, comprensione 20%, metodo 20%, torneo 20%, originalità 10%. Premio campione separato dall'attestato. Per il torneo usare ranking pubblicato e per il voto una rubrica assoluta per evitare dipendenza dalla forza della classe.

## 7. Rischi e decisioni aperte
- Regolamento locale: approvazione esperto P01; nessuna variante implicita.
- RL non converge: percorso supervisionato sempre disponibile; ridurre scope avanzato, non falsificare risultati.
- Tempi CPU: profiling P07–P09, checkpoint intermedi, batch e budget; Sirio disponibile solo come opzione da verificare.
- Leakage e overfitting: split per distribuzione, holdout privato, test di non interferenza, freeze.
- Modelli ostili: sandbox e limiti anche per ONNX, review sicurezza P16.
- Integrazione con piattaforma learning aziendale: adapter futuro; MVP autonomo, non bloccato da progetto esterno.
- Licenze carte/immagini e dataset: usare asset originali o con licenza verificata.
- Durata progetto, numero discenti, soglie di performance e risorse sono proposte, non misure. Stima preliminare 12–16 settimane di sviluppo con attività parallele, escluso pilot esteso di 10 settimane; ricalcolare dopo P02 e P09.

## 8. Definition of Course Ready
Tutti i CP00–CP18 approvati; 10 giornate complete; installazione riproducibile; modelli baseline e almeno un modello neurale funzionante; pipeline RL e self-play dimostrate senza richiedere superiorità su Classic; protocollo torneo congelato e verificato; sicurezza e backup testati; pilot completato; guida docente, supporto e release firmati. Se un gate fallisce, stato NOT READY. Nessun risultato sperimentale è ancora disponibile in questa versione del PRD.
