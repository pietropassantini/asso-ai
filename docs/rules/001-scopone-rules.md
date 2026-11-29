# Scopone — Regola (specifiche P01)
Stato: **DRAFT — in attesa di approvazione esperto** (gate PRD §7: "Regolamento
locale: approvazione esperto P01; nessuna variante implicita").
Rules version proposta: `scopone-0.1.0-draft`.
Questa specifica formalizza il regolamento minimo per l'engine P02. Le sezioni
contrassegnate **DRAFT** sono decisioni da approvare; non sono vincolanti per
l'engine finché il gate non è attraversato.
## 1. Materiale
- Deck: 40 carte uniche = 4 semi (Spade, Cuori, Fiori, Quadri) × 10 ranghi
  (2, 3, 4, 5, 6, 7, 8, 9, 10, Assi). Assi tra i ranghi più alti (valore 11).
- Valori carte: rango 2 → 2, ..., rango 10 → 10, Assi → 14 (DRAFT).
- 10 carte a testa, 4 giocatori in posizioni 1..4. Coppie opposte: (1,3) vs
  (2,4) — teams A vs B. Nessun cartezzo duplicato.
## 2. Flusso di una smazzata
1. Distribuzione: 40 carte, 10 a testa, ordine casuale determinato da RNG iniettato.
2. Il giocatore pos. 1 (mazziere iniziale della prima presa, "mazziere")
   gioca la prima carta della presa ("trick"). Il mazziere è il giocatore
   che ha vinto la presa precedente; nella prima presa è sempre pos. 1.
3. La presa prosegue in senso orario: ogni giocatore deve giocare la carta dello
   stesso semi se la ricopre ("follow suit"); altrimenti gioca una carta qualsiasi.
4. La presa termina quando 4 carte sono giocate (1 per giocatore).
\nSe una presa non si completa (mai: il mazzo ha 40 carte = 10 prese da 4 carte),
la smazzata termina dopo la 10ª presa.
## 3. Presa e priorità
- Vince la presa la carta di **valore più alto dello semi iniziale** della presa
  (priorità su assi a valore 14).
- **Presa di pari valore (DRAFT):** se più carte dello semi iniziale hanno lo
  stesso valore, vince la presa quella giocata **per prima** nel cronologico
  della presa (prevalenza temporale). Motivazione: deterministico, verificabile,
  non esige ordinamento silenzioso.
- Carte di semi diverso dal semi iniziale non influenzano la presa.
- **Combo di pari valore:** se un giocatore vince ≥ 2 prese consecutive nella
  smazzata, conta come "presa multiple" (DRAFT).
## 4. Score
- Ogni presa vale il totale dei valori delle carte catturate.
- Punteggio finale smazzata = somma delle prese vinti per i membri della squadra.
- **Primiera (DRAFT):** il team che prende la **prima presa** della smazzata
  aggiunge +5 punti bonus (contro le prese). Se pos. 1 (mazziere iniziale)
  vince la prima presa, il bonus va a pos. 1's team.
- **Pareggi:** se le due squadre arrivano a punteggio totale uguale, il punteggio
  smazzata è 0 (nessuna penalità) e la smazzata si segna "pareggio".
- **Carte residue:** nessuna. Il mazzo è vuoto al termine della smazzata
  (40 carte = 10 prese × 4 carte). Non esiste un insieme di carte residue.
- **Fine smazzata:** dopo la 10ª presa, si sommano i punteggi e si confronta
  il totale di squadra.
## 5. Case limite
- Il giocatore che gioca la **prima carta** gioca sempre prima in orario; se
  sbaglia carta (non follow suit), la carta è comunque accettata come legale
  se nessuna carta dello semi è disponibile — altrimenti la mossa è **illegale**
  (vedi P02). La specifica non fissa l'engine; solo il vincolo logico.
- **Ultima mossa:** il giocatore che gioca la 40ª carta conclude la presa n°10.
  Non esistono carte residue: nessuna mossa ulteriore è legale.
- **Pareggi in ultima presa:** se ultima presa dà pari punteggio finale e altri
  eventi hanno equalizzato, la smazzata finisce con pareggio (vedi §4).
- **Mazziere iniziale:** pos. 1 in ogni smazzata, ma la presa successiva parte
  dal vincitore della presa precedente.
## 6. Intercambi tetto — decisioni da approvare (DRAFT)
1. Valore dell'Asso (14 vs rank 11).
2. Sostituire "primiera" con un bonus semplice o rimuoverla.
3. Presa di pari valore → prevalenza temporale vs valore temporale invertito.
4. Premi velocità / match-point (per torneo) — da gestire in P10.
## 7. Terminologia
- Smazzata: partita singola, 1 mazzo, 10 prese, 40 carte.
- Presa: 1 trick = 1 carta per giocatore (4 carte), 1 vincitore.
- Mazziere: giocatore che gioca per primo in una presa.
- Squadra: pos. (1,3) vs pos. (2,4).
