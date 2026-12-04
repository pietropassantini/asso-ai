# Come si costruisce un agente ASSO

L'obiettivo delle prime cinque giornate è trasformare una decisione di
Scopone in un programma che si può controllare, confrontare e infine
addestrare. Parti da un agente casuale funzionante, poi introduci una
strategia a pesi. Quando puoi misurare gli effetti delle tue scelte,
sostituisci i pesi manuali con un modello addestrato dai dati.

Apri le [lezioni interattive](teoria/index.html) nel browser dopo aver
estratto il kit. Puoi provare i calcoli e controllare la comprensione offline.

## Il turno, dal tavolo alla decisione

1. **Il motore mantiene lo stato della partita.** Conosce le carte, applica
   le regole e genera l'elenco delle mosse legali del giocatore di turno.
2. **Il protocollo costruisce un'osservazione per quel posto.** L'agente
   riceve la propria mano, le informazioni pubbliche e gli id delle mosse
   legali. Le carte coperte restano nel motore.
3. **La politica sceglie un id.** Può estrarlo a caso (giorno 1) oppure
   assegnare un punteggio a ogni candidato. L'encoder prepara una riga di
   caratteristiche numeriche, o *feature*, per ciascuna azione legale.
   Lo scorer usa pesi definiti dall'autore (giorno 2) o appresi (giorni 3–5).
4. **Il motore applica la mossa.** La partita prosegue con una nuova
   osservazione. Conservando la distribuzione iniziale e la sequenza di mosse
   puoi rieseguire la partita e verificare lo stato finale.

Una smazzata senza errori verifica il contratto. Una misura di forza
richiede confronti ripetuti su distribuzioni controllate. L'addestramento
ha a sua volta un obiettivo preciso. Nell'imitazione, il modello impara a
dare uno score alto alla mossa scelta dal teacher.

## Strumenti e perché li introduciamo

| Quando | Strumento | Compito |
|---|---|---|
| Giorno 1 | Python 3.12+, terminale, editor | Scrivi ed esegui una funzione di scelta. Leggi osservazioni, sequenze di azioni ed errori. |
| Preparazione locale | `venv` e `pip` | Isola l’ambiente Python e installa le dipendenze del corso. Il workspace P13 è già predisposto. |
| Giorno 1 | Motore, protocollo, SDK e CLI `asso` | Usa regole già implementate, ricevi una vista per posto e prova l'agente in partita. |
| Dal giorno 1 | `unittest`, JSON, seed e replay | Controlla legalità e ripetibilità. Conserva parametri, risultati e prove. |
| Giorno 2 | Encoder ASSO, pesi JSON e benchmark paired | Rappresenta le mosse con numeri, assegna score e confronta le politiche sulle stesse distribuzioni a squadre scambiate. |
| Giorni 3–4 | NumPy | Esegui lo stesso calcolo su tutti i candidati, controlla le forme delle matrici e verifica manualmente i gradienti. |
| Giorno 5 | `asso.lab` e PyTorch CPU | Genera esempi dal teacher, separa le distribuzioni, aggiorna i pesi con i gradienti calcolati da PyTorch. |
| Giorno 5 | ONNX, pacchetto `.asso`, runtime ASSO | Esporta il calcolo appreso e verifica che assegni score compatibili con il contratto, anche fuori dall'ambiente di training. |

Apri i notebook con il runner del corso (`python -m academy.notebook` con
l'id del giorno) o con Jupyter se già disponibile. Per la parte teorica
bastano questo materiale, carta e penna. L'[avvio del laboratorio](README.md#avvio)
descrive l'ambiente Python. Il training e l'inferenza strict del quinto
giorno si svolgono sulla postazione Linux CPU assegnata dal docente.

## Il percorso da studiare

| Giorno | Domanda | Dispensa |
|---|---|---|
| 1 | Quale informazione riceve l'agente e quale risposta è valida? | [Agente, ambiente e azioni legali](day01/dispensa.md) |
| 2 | Come trasformo una preferenza in una scelta misurabile? | [Feature, pesi e benchmark](day02/dispensa.md) |
| 3 | Come ottengo uno score per mossa con una rete? | [Calcolo in avanti con NumPy](day03/dispensa.md) |
| 4 | Come cambio i parametri usando l'errore? | [Loss, backpropagation e validazione](day04/dispensa.md) |
| 5 | Come apprendo dalle mosse di un teacher e porto il modello in partita? | [Imitazione, export e inferenza](day05/dispensa.md) |

© ASSO AI Championship contributors · CC BY 4.0.
