# Script video · Forward di una rete neurale

| Tempo | A schermo | Voce e azione |
|---|---|---|
| 00:00–01:00 | Richiesta di biblioteca con feature 3 e 1 | «Parto da due misure, moltiplico per 2 e −1 e aggiungo −2. Il valore prima dell'attivazione è 3.» |
| 01:00–04:00 | Forme X [N,D], W [D,H], b [H] | «Ogni riga rappresenta un candidato. Il prodotto calcola H valori per riga. Aggiungo lo stesso bias su tutte le righe.» Evidenzia l'asse delle righe. |
| 04:00–07:00 | Esempio ReLU e score finale negativo | «La ReLU azzera le preattivazioni negative. L'ultimo strato è affine e può produrre score negativi.» Fai prevedere due score prima del run. |
| 07:00–09:00 | Assert su batch da una riga e forme errate | «Con un candidato lo score rimane un vettore di lunghezza uno. Un bias in forma errata può passare il broadcast. Per questo controlliamo le forme.» |

© ASSO AI Championship contributors · CC BY 4.0.
