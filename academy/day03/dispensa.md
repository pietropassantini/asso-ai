# Lezione teorica · Forward di una rete neurale

Al termine saprai spiegare che cosa calcola uno strato, seguire uno score
fino all'id di mossa e verificare a mano un batch NumPy.

## 15 min · Dal peso scelto a mano al modello

Lo scorer del giorno 2 assegna a ciascuna feature un contributo lineare.
Una rete può costruire combinazioni intermedie: per esempio una presa può
avere valore diverso quando è accompagnata dalla possibilità di scopa.
Lo strato nascosto ricalcola queste combinazioni a partire dalle feature.
Oggi fissiamo i parametri e calcoliamo le uscite. Il giorno 4 vedremo come
modificarli in funzione di una loss.

## 20 min · Dalla mossa al tensore

Una **riga** rappresenta una coppia osservazione–azione. Il numero N di
candidati cambia da turno a turno, mentre D è il numero di feature
dell'encoder. Con H unità nascoste, le forme indicano quali prodotti
matriciali sono ammessi.

| Simbolo | Forma | Contenuto |
|---|---|---|
| X | [N,D] | Righe delle mosse legali nell'ordine degli id |
| W₁, b₁ | [D,H], [H] | Pesi e bias del livello nascosto |
| A | [N,H] | Attivazioni del livello nascosto |
| W₂, b₂ | [H,1], [1] | Pesi e bias dello strato di uscita |
| S | [N] | Uno score scalare per ogni azione |

Nel prodotto XW₁ l'asse delle feature si combina con i pesi. Il bias
si somma a ogni riga. L'attivazione ReLU calcola max(0, z) su ciascun
elemento. Lo strato finale è affine. Riduci la sola dimensione finale
da [N,1] a [N], così una partita con un candidato conserva la forma [1].

## 25 min · Un forward calcolato a mano

Supponi X con tre righe [1,0], [1,1] e [0,0]. Usa W₁ uguale alla
matrice identità 2×2, b₁ = [−0.5, −0.5], W₂ con colonna [2,3] e b₂ = [−1].
Nella notazione dei vettori il punto è il separatore decimale.

| Candidato | XW₁ + b₁ | ReLU | Score finale |
|---|---|---|---:|
| A | [0.5, −0.5] | [0.5, 0] | 0 |
| B | [0.5, 0.5] | [0.5, 0.5] | 1.5 |
| C | [−0.5, −0.5] | [0, 0] | −1 |

Per B lo score è 0,5 × 2 + 0,5 × 3 − 1 = 1,5. Il segno di C viene
dallo strato finale, quindi è lecito. Se le righe codificano mosse
nell'ordine A, B, C, la posizione del massimo restituisce B.
Ripeti con una sola riga e con B come ultima riga. Devono restare
coerenti score, dimensioni e associazione agli id.

## 20 min · Perché NumPy e come lo verifichiamo

NumPy esegue prodotti matriciali, somma i bias per broadcast e applica
ReLU a tutte le righe. Verifica le forme anche quando NumPy riesce a
completare il calcolo. Un bias con forma sbagliata può essere replicato
lungo l'asse inatteso e generare score plausibili ma errati.

Parti dal riferimento numerico della lavagna. Confronta gli score con
una tolleranza esplicita, poi confronta l'id scelto. Aggiungi un caso
con un solo candidato e un caso con righe permutate. Il contratto
dello starter rifiuta input non finiti, batch vuoti e forme errate.

## 10 min · Prima della pratica

Compila la tabella delle forme per N=4, D=2, H=3 e descrivi quale asse
mantiene l'ordine degli id. Indica dove applicherai l'attivazione e
dove manterrai gli score lineari. Passa poi all'esempio in biblioteca e
verifica una riga prima di vettorializzare il calcolo.

© ASSO AI Championship contributors · CC BY 4.0.
