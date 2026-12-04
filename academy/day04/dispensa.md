# Dispensa · Loss, gradienti e backpropagation

La missione usa la rete A=tanh(XW₁+b₁), Y=AW₂+b₂. La loss MSE è
la media del quadrato dell'errore E=Y−target. Con un solo output, la
derivata rispetto a Y vale 2E/N. Calcola il gradiente di W₂ da A e dal
gradiente d'uscita. Risali verso il primo strato con W₂ trasposta e la
derivata di tanh, che vale 1−A². I bias accumulano il gradiente su tutte
le righe.

La differenza centrale stima ∂L/∂w tramite (L(w+ε)−L(w−ε))/(2ε).
Perturba un parametro alla volta, mantenendo gli altri e i dati fissi.
Confronta prima di avviare l'ottimizzazione. Valori estremi di ε soffrono
di errore di approssimazione o cancellazione.

Alleniamo su un piccolo problema numerico con target continui. La
validazione misura la previsione su righe tenute fuori dagli aggiornamenti.
Nel giorno 5 passeremo a una decisione discreta fra mosse legali, con una
loss per gruppo di candidati.

© ASSO AI Championship contributors · CC BY 4.0.
