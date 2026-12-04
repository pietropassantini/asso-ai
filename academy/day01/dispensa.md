# Dispensa · Agenti, osservazioni e azioni

Un agente riceve una vista relativa al proprio posto e restituisce un id
canonico. La vista contiene mano propria, tavolo, punteggi e mosse legali.
Il motore mantiene le mani altrui e applica le regole. Un ramo che inventa
un id interrompe la partita e produce un errore osservabile.

Con k mosse legali l'agente uniforme assegna probabilità 1/k a ciascuna.
Una sorgente di casualità per posto e smazzata rende ripetibile la sequenza
senza condividere uno stato mutabile tra compagni. Il seed della distribuzione
e il seed della strategia ricoprono due ruoli diversi. Se l'insieme è vuoto,
l'agente segnala l'errore.

Un replay applica al medesimo stato iniziale la sequenza registrata.
Il controllo del digest verifica che lo stato finale ricostruito combaci.
Una smazzata completa conta 40 mosse, una per carta giocata.

© ASSO AI Championship contributors · CC BY 4.0.
