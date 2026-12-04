# Dispensa · Euristiche e confronto paired

Una feature è una misura ricavata dalla vista pubblica. Il progetto codifica
una riga per ciascun candidato: le colonne `action_capture:<id>` indicano le
carte catturate e i flag indicano presa e scopa. Cerca i nomi dall'encoder,
così l'esercizio resta allineato al contratto versionato.

Una somma pesata può premiare una presa e penalizzare una carta giocata.
Un peso non specificato vale zero. La politica è deterministica quando
a parità di score sceglie la prima azione in ordine canonico. Lo starter
per la Cup permette pesi interi tra −100 e 100 sulle sole feature d'azione.
Il file di esempio distingue soltanto presa e scarto.

Per confrontare una politica con una scelta casuale, puoi usare il valore
atteso sullo stesso insieme di azioni. Se tre azioni hanno utilità 2, 1
e −3, una scelta uniforme ha utilità media 0. La politica che sceglie 2
ha utilità stimata 2 per quel turno. Il modello di utilità può trascurare
la risposta dell'avversario. Verificalo nel gioco prima di trarre conclusioni.

Il confronto paired ripete una distribuzione scambiando le squadre. Per ogni
blocco calcola la differenza dal punto di vista del medesimo agente. Due
orientamenti della stessa distribuzione condividono informazione. Un vantaggio
su pochi seed pubblici è un risultato descrittivo di sviluppo.

© ASSO AI Championship contributors · CC BY 4.0.
