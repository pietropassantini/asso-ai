# Dispensa · Forward di una rete neurale

Con N candidati e D feature, X ha forma [N,D]. Lo strato affine calcola
XW₁ + b₁ con W₁ [D,H] e b₁ [H]. NumPy replica lo stesso bias su tutte le
righe. ReLU restituisce zero per le componenti negative e l'identità
per le positive. Uno strato affine finale con W₂ [H,1] e b₂ [1] assegna
uno score a ciascun candidato e permette score negativi.

L'argmax confronta score della stessa decisione. L'uscita [N] conserva
l'ordine del batch. Con un solo candidato la forma rimane [1]. Un
controllo esplicito delle dimensioni individua bias sbagliati che NumPy
potrebbe replicare senza errore.

Un riferimento calcolato a mano serve a verificare ReLU, bias, ordine
degli assi e segno dell'uscita. Misura il tempo soltanto dopo aver
confrontato gli score con una tolleranza esplicita.

© ASSO AI Championship contributors · CC BY 4.0.
