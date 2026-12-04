# Lezione teorica · Euristiche e confronto paired

Al termine saprai tradurre una preferenza di gioco in feature e pesi,
spiegare la scelta di uno scorer e costruire un confronto con Random.

## 15 min · Perché serve una baseline

Il giorno 1 hai prodotto mosse legali e ripetibili. Ora vuoi verificare
un'ipotesi strategica, per esempio che favorire le prese migliori la
differenza di punti. Formula l'ipotesi prima di giocare. Fissa la baseline
Random, le distribuzioni, la metrica e i parametri da cambiare. Così un
risultato sfavorevole può indicarti dove rivedere la tua ipotesi.

## 20 min · Dall'azione alle feature

Una **feature** è una misura ricavata dall'osservazione e dal candidato.
L'encoder canonico mette una mossa per riga. L'id in posizione i deve
corrispondere alla riga i durante tutto il percorso di scoring.
Le colonne `action_capture:<id>` indicano le carte catturate.
`action_is_capture` e `action_is_scopa` sono flag già calcolati dal progetto.

Per la Rookie Cup lavori con le feature d'azione. Verifica i nomi in
`asso.sdk.encoder.ACTION_FEATURE_NAMES`. I pesi delle feature omesse
valgono zero. Il formato della Cup accetta pesi interi tra −100 e 100.

## 25 min · Dal punteggio alla decisione

Calcola lo score sommando ogni feature moltiplicata per il suo peso.
Questa tabella usa mosse simboliche già dichiarate legali dal motore.
Supponiamo che A valga una presa senza scopa, B una presa con scopa e C
uno scarto. Assegniamo peso 2 alla presa e peso 3 alla scopa.

| Id in ordine canonico | Presa | Scopa | Score |
|---|---:|---:|---:|
| A | 1 | 0 | 2 |
| B | 1 | 1 | 5 |
| C | 0 | 0 | 0 |

La politica sceglie l'id con score massimo (*argmax*). L'agente sceglie B.
Se azzeri il peso della scopa, A e B pareggiano a 2. Il tie-break restituisce
A perché viene prima nell'ordine canonico. **Prova in aula.** Cambia il
segno del peso della presa, azzera il peso della scopa e spiega la nuova
scelta prima di ricalcolare.

Con queste tre mosse Random ha score medio (2+5+0)/3, usando i pesi
originali. Quel valore descrive l'utilità definita dall'autore in questo
turno. Per sapere se una regola aiuta a Scopone serve la metrica di gioco.

## 20 min · Isolare il contributo della strategia

Il confronto *paired* usa la stessa distribuzione scambiando i posti delle
due squadre. Per ogni prova leggi il differenziale dal lato del tuo agente.

| Prova sulla stessa distribuzione | Differenziale dal lato della squadra con lo scorer |
|---|---:|
| Prima assegnazione | +4 |
| Squadre scambiate | −2 |
| Media della coppia | +1 |

È una coppia di risultati legati alla stessa mano. Ripeti su più
distribuzioni e conserva le differenze per coppia insieme alla media.
Un risultato su pochi seed di sviluppo dipende dalle mani provate.
Se cambi i pesi usando quei risultati, tieni separato il prossimo
insieme di verifica.

## 10 min · Strumenti e passaggio al laboratorio

L'encoder produce le righe. `weights.json` rende visibili i parametri.
Lo starter `choose` calcola la scelta. `academy.practice 02` confronta
la politica con Random attraverso assegnazioni paired e riporta il risultato.
Prima di passare al notebook sui percorsi urbani, scrivi una feature,
l'effetto atteso di un suo peso e il caso che verificherà il tie-break.

© ASSO AI Championship contributors · CC BY 4.0.
