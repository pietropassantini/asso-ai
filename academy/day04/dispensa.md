# Lezione teorica · Loss, gradienti e backpropagation

Al termine saprai collegare errore, gradiente e aggiornamento,
controllare un gradiente con differenze finite e leggere train e
validation separatamente.

## 15 min · Dare una direzione all'apprendimento

Il forward del giorno 3 trasforma feature e parametri in score.
Per addestrare un modello serve anche un obiettivo. La **loss** misura
quanto l'uscita si discosta dal target, secondo il criterio scelto.
Per questo esercizio il target è un numero e usiamo la media degli
errori quadratici (MSE). Nel giorno 5 il target sarà l'indice della
mossa scelta dal teacher.

Il **gradiente** indica come cambia la loss spostando ciascun parametro.
L'ottimizzatore decide l'aggiornamento. Nella discesa del gradiente
sottrai dal parametro il gradiente moltiplicato per il learning rate.

## 20 min · Un aggiornamento scalare

Supponi che un sensore legga x=2, che il target sia 4 e che il modello
abbia un solo peso, w=1,5. Predizione y=xw=3. La loss è (3−4)²=1.
Per la regola della catena, dL/dw = 2(y−4)x = −4.

| Passo | Peso | Predizione | Loss |
|---|---:|---:|---:|
| Iniziale | 1,5 | 3 | 1 |
| Dopo un aggiornamento con learning rate 0,1 | 1,9 | 3,8 | 0,04 |
| Ripartendo dall'iniziale con learning rate 1 | 5,5 | 11 | 49 |

Un gradiente negativo richiede di aumentare il peso in discesa. Un
learning rate troppo grande può superare il punto di loss minima.

## 25 min · Risalire una rete con la regola della catena

Oggi usiamo lo strato nascosto tanh. La funzione tanh mappa ogni
pre-attivazione tra −1 e 1 e ha derivata 1−tanh(z)². Posto
A=tanh(XW₁+b₁), Y=AW₂+b₂ ed E=Y−target, la loss è la media di E².
Con un solo output e N righe, la derivata rispetto a Y è G₂=2E/N.

1. Dall'ultimo strato ottieni il gradiente di W₂ con AᵀG₂ e quello
   di b₂ sommando G₂ sulle righe.
2. Propaga G₂ alle attivazioni moltiplicando per W₂ᵀ.
3. Per ottenere G₁, moltiplica elemento per elemento per 1−A².
4. Risali a W₁ con XᵀG₁ e a b₁ sommando G₁ sulle righe.

Ogni gradiente deve avere la forma del parametro aggiornato. NumPy
permette di seguire questi passaggi, quindi lo starter chiede di
calcolarli esplicitamente come esercizio.

## 20 min · Verificare che il gradiente e la misura abbiano senso

Per controllare un peso calcola (L(w+ε)−L(w−ε))/(2ε), lasciando fissi
input, target e tutti gli altri parametri. Con il sensore dell'esempio
e ε=0,01 ottieni (0,9604−1,0404)/0,02 = −4. Confronta l'approssimazione
con la derivata analitica. Valori estremi di ε soffrono di errore di
approssimazione o cancellazione.

Le righe di **training** partecipano al calcolo del gradiente. Quelle
di **validation** misurano il comportamento a parametri fissi su
esempi trattenuti. Se la loss train scende ma quella validation sale,
registra l'esito e discuti adattamento eccessivo ai dati train, dati
poco rappresentativi o altri fattori. Un singolo esempio trattenuto
serve come esercizio di metodo e permette conclusioni limitate.

## 10 min · Prima della pratica

Prevedi la direzione dell'aggiornamento per una predizione troppo alta
con x positivo. Evidenzia la somma sulle righe per i bias e individua
dove entra la derivata di tanh. Nel notebook confronta una derivata
calcolata e una misurata prima di addestrare la rete della missione.

© ASSO AI Championship contributors · CC BY 4.0.
