# Lezione teorica · Agenti, osservazioni e azioni

Al termine saprai descrivere il contratto di un agente, progettare una
politica casuale e dire come verificarla prima di scrivere codice. Per il
quadro delle cinque giornate, leggi [Come si costruisce un agente ASSO](../teoria.md).

## 15 min · Dal problema alla prima politica

Immagina che il motore ti chieda quale carta giocare, con quali eventuali
carte catturate. Per progettare un agente separa quattro domande.

| Domanda | Nel caso ASSO |
|---|---|
| Chi stabilisce che una mossa è possibile? | Il motore genera le mosse legali secondo le regole dello Scopone. |
| Quali dati ricevo? | Un'osservazione del mio posto, con la mia mano, il tavolo, le informazioni pubbliche e le azioni legali. |
| Che cosa restituisco? | L'id canonico di una delle azioni ricevute. |
| Come misuro il risultato? | Prima legalità e ripetibilità, poi punti di squadra rispetto a una baseline. |

Una **politica** è il criterio che trasforma l'osservazione in una scelta.
L'estrazione uniforme è già una politica implementabile. Serve da
baseline per capire se una regola più elaborata porta un beneficio.

## 20 min · Stato, osservazione, azione e id

Lo **stato** contiene tutta la partita, comprese le mani coperte. Il
motore costruisce l'**osservazione** prima del turno. Due distribuzioni
diverse delle carte coperte possono produrre la stessa osservazione.
Una politica che usa solo i dati ammessi ha quindi a disposizione lo
stesso input in entrambi i casi.

Un'azione specifica la carta giocata e l'insieme di carte eventualmente
catturate. Con la stessa carta possono esserci più prese legali. Scegliere
una carta lascia allora la decisione incompleta. L'id canonico individua
la mossa completa nell'osservazione. L'agente delega al motore il controllo
di legalità e l'aggiornamento della partita.

**Domanda in aula.** Se il motore offre tre id di mossa e due riguardano
la stessa carta giocata, quale probabilità ha quella carta in una
politica uniforme sulle *mosse*? Conta gli id che la rappresentano. La
risposta è 2/3, mentre ogni singola mossa ha probabilità 1/3.

## 25 min · Progettare l'agente prima del codice

Scrivi il comportamento come una tabella di casi. L'interfaccia SDK è
`Agent.act(observation)`; il primo starter implementa `RandomPolicy.act`.

| Candidati | Comportamento atteso |
|---|---|
| Uno | Restituisci l'unico id consentito. |
| Più di uno | Estrai un indice uniforme tra 0 e k−1, con k lunghezza della lista. |
| Nessuno | Riconosci lo stato senza mosse. Il metodo di scelta dello starter deve segnalare l'errore se viene invocato su questa vista. |

Il seed della **distribuzione** determina come sono assegnate le carte.
Il seed della **politica** governa l'estrazione delle mosse. Per ripetere
una prova tieni fissi anche posto, smazzata, osservazioni e ordine dei
candidati. Il generatore dello starter è derivato per posto e smazzata.
Così ciascun agente possiede il proprio stato casuale e le prove si possono
ripetere senza dipendere dalle estrazioni di un altro agente.

**Lavagna.** Disponi tre cartoncini con id simbolici A, B, C. Usa un dado,
con 1–2 assegnati ad A, 3–4 a B e 5–6 a C. Ripeti dopo avere scambiato le
posizioni dei cartoncini e osserva che lo stesso tiro indica un id diverso.

## 20 min · Strumenti e prime prove

- **Python e SDK ASSO.** Il metodo di scelta legge l'osservazione e
  restituisce un id. Le regole, le carte e l'applicazione della mossa
  sono già disponibili nel motore.
- **`unittest`.** Un test con un solo candidato fissa il caso minimo.
  Un test con più candidati controlla l'appartenenza dell'id alla lista.
  Un test terminale controlla la gestione dell'assenza di mosse.
- **CLI e replay.** Lancia una smazzata fissando un seed, poi rileggi la
  sequenza di azioni. Il replay applica le mosse registrate allo stesso
  stato iniziale. Il digest aiuta a confrontare lo stato ricostruito e
  quello atteso. Una smazzata completa conta 40 mosse, una per carta.
- **JSON e journal.** Conserva seed, versione dell'agente, comando ed esito
  per poter spiegare e ripetere la prova.

## 10 min · Prima della pratica

Disegna il flusso motore → osservazione → politica → id → motore. Nomina
una responsabilità per passaggio. Scrivi quale prova cercherà un id
illegale, quale controllerà la ripetibilità e quale verifica che la
partita arrivi in fondo. Poi applica lo stesso schema al robot del notebook.

© ASSO AI Championship contributors · CC BY 4.0.
