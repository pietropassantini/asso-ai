# Lezione teorica · Imitazione supervisionata ed export

Al termine saprai spiegare come nascono gli esempi di training di un
agente, perché lo split avviene per distribuzione e come un modello
addestrato arriva a scegliere una mossa legale in partita.

## 15 min · Da chi impara l'agente

Il **teacher** è una politica di gioco, per esempio Classic. Quando
gioca, il laboratorio registra le feature dei candidati legali e
l'indice della mossa che il teacher ha scelto. Una decisione può
contenere tre mosse e quella successiva dieci. In entrambi i casi
il modello riceve una riga per mossa e restituisce uno score grezzo,
detto *logit*, per ciascuna riga.

| Unità | Esempio simbolico |
|---|---|
| Distribuzione iniziale | D42 |
| Decisione nel turno | Id legali A e B |
| Input | Due righe di feature, rispettivamente per A e B |
| Target | Posizione 0, perché il teacher ha scelto A |

L'imitazione supervisionata apprende dalle scelte osservate. Il teacher
può avere debolezze che si trasmettono al modello.

## 20 min · Loss e candidati variabili

Per il training, la **softmax** trasforma i logit della stessa
decisione in probabilità che sommano a 1. La **cross-entropy** del
turno è il logaritmo naturale negativo della probabilità attribuita
alla scelta del teacher. In inferenza l'argmax degli score individua
la stessa scelta massima.

| Logit per A, B | Probabilità per A | Loss se il teacher sceglie A |
|---|---:|---:|
| [2, 0] | circa 0,881 | circa 0,127 |
| [0, 2] | circa 0,119 | circa 2,127 |

Il secondo caso penalizza il modello perché attribuisce meno
probabilità al target. Ogni turno ha il proprio denominatore softmax.
Per un turno con un'unica azione la probabilità è 1 e la loss è 0.

## 25 min · Split per distribuzione e training

Le decisioni di una stessa smazzata condividono carte e storia. Se
metti alcune decisioni di D42 in train e altre in validation, le
partizioni condividono informazione e la misura può apparire migliore.
Metti intere distribuzioni da un solo lato e verifica che le identità
canoniche dei due gruppi siano disgiunte. Registra seed, digest del
dataset e configurazione per ricostruire la prova.

Il comando `python -m asso.lab generate` raccoglie gli esempi. Con
`python -m asso.lab train --backend torch`, PyTorch calcola automaticamente
i gradienti e l'ottimizzatore Adam aggiorna i parametri. Il ciclo riprende
i passaggi studiati il giorno 4: forward, loss, backpropagation e
aggiornamento dei pesi. Un'**epoca** è un passaggio
sui dati train. Registra loss e accuracy di validation per confrontare
gli esperimenti. L'accuracy misura quante volte il massimo score
corrisponde alla scelta del teacher.

**Domanda in aula.** Con due run che ottengono la stessa accuracy, si
può dedurre che giocheranno allo stesso modo? Confronta quali turni
sbagliano, la loss e poi i punti su distribuzioni di gioco comuni.

## 20 min · Dal training al modello giocabile

ONNX descrive le operazioni e i parametri del forward esportato. Il
pacchetto `.asso` contiene manifesto, modello ONNX, model card e
checksum. Il runtime riceve le feature canoniche con una riga per
azione legale e restituisce uno score per riga. La politica seleziona
l'id associato al massimo con il tie-break canonico.

| Controllo | Strumento | Evidenza |
|---|---|---|
| Origine ed esito del training | `python -m asso.lab generate`, audit e `train` | Dataset, identità disgiunte, configurazione, loss e hash |
| Contratto e parità di inferenza | `asso validate` | Esito sui controlli di formato e confronto numerico dei backend |
| Legalità e ripetibilità in partita | `asso play` e replay | Sequenza di 40 mosse e digest finale di una smazzata completa |
| Prestazione nel gioco | `python -m asso.lab compare` e Neural Cup | Risultati paired contro baseline o partecipanti su distribuzioni comuni |

Il test di parità numerica, la percentuale di mosse imitate e i punti
in partita rispondono a domande diverse. Raccogli tutte e tre le prove
prima di spiegare la prestazione del modello.

## 10 min · Prima della pratica

Disegna il flusso teacher → dataset → split → PyTorch → ONNX →
pacchetto ASSO → partita. Indica dove sono aggiornati i pesi, dove
l'agente vede i candidati legali e quale artefatto consegnerai. Nel
notebook usa la stessa loss su richieste con un numero diverso di candidati.

© ASSO AI Championship contributors · CC BY 4.0.
