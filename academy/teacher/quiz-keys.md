# Chiavi dei quiz · uso docente

## Giorno 1

1. Mano propria, carte sul tavolo, storico e punteggi pubblici, posizione e azioni legali. Le mani altrui restano nel motore.
2. 1/4 per mossa se l'estrazione è uniforme.
3. Servono anche seed della politica, ordine dei candidati, versione di regole e codice, e posizione nella sequenza. Il seed della distribuzione governa lo stato iniziale.

## Giorno 2

1. Uno score, dato dalla somma dei prodotti fra feature d'azione e pesi.
2. Le carte della distribuzione restano uguali. Cambia la squadra che occupa ciascuna coppia di posti.
3. L'id nella prima posizione canonica fra i massimi.

## Giorno 3

1. X è [N,D], W₁ [D,H], b₁ [H]. L'intermedio è [N,H].
2. 0, 0 e 3.
3. Serve a mantenere una corrispondenza uno-a-uno tra score e id anche con N=1.

## Giorno 4

1. Per un unico output per riga, 2(score−target)/N.
2. Tutti gli altri parametri, le righe e i target. Il coordinato esaminato cambia di ±ε.
3. Il training aggiorna i pesi. La validazione misura la generalizzazione su dati separati.

## Giorno 5

1. Ogni osservazione ha un numero proprio di azioni legali e usa solo i logit di quelle azioni.
2. Righe della stessa distribuzione possono apparire da entrambi i lati dello split, dando una stima distorta.
3. La validazione verifica il pacchetto, i contratti e la parità numerica sul campione. Il replay verifica la sequenza di mosse e lo stato ricostruito.

© ASSO AI Championship contributors · CC BY 4.0.
