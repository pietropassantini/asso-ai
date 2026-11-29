# Regolamento Scopone scientifico — specifica P01

Stato: **APPROVATO (gate esperto attraversato il 2026-11-29, ADR-0003)**.

Rules version: **`scopone-0.1.0` (congelata)** — approvata con tutte le
decisioni locali di §11 così come definite; ogni modifica futura richiede una
nuova `rules_version` e una nuova approvazione umana (ADR + sign-off).

Questa specifica formalizza la variante **Scopone scientifico** per l'engine
(P02) e il protocollo (P03). Lo Scopone scientifico è un gioco di **presa**
(fishing game), non un gioco di "trick": la carta giocata cattura carte dal
tavolo per pari valore o per somma; se non cattura, si deposita sul tavolo.
Il tavolo parte **vuoto**: tutte e 40 le carte sono distribuite prima della
prima mossa (PRD §2: "tavolo inizialmente vuoto").

## 1. Materiale e mazzo

- Mazzo italiano di **40 carte uniche**: 4 semi × 10 ranghi.
- Semi: **Denari (D), Coppe (C), Spade (S), Bastoni (B)**.
- Ranghi e **valori di presa**: Asso (A) = 1, 2 = 2, …, 7 = 7,
  Fante (8) = 8, Cavallo (9) = 9, Re (10) = 10. Il valore di presa coincide
  con il numero indicato; non esistono valori 11 o 14.
- **Identificatore canonico della carta** (contratto §10):
  `"<rank><suit>"`, es. `7D` = sette di denari, `AC` = asso di coppe,
  `8S` = fante di spade, `10B` = re di bastoni. 40 identificatori unici.
- 4 giocatori in posizioni 1–4. **Squadre opposte**: squadra A = pos 1 e 3;
  squadra B = pos 2 e 4.

## 2. Posti, rotazione e mazziere

- L'ordine di gioco è **antiorario** (tradizione italiana, §11.2):
  il turno passa 1 → 2 → 3 → 4 → 1.
- Prima smazzata: mazziere = **pos 4**; il mazziere avanza di un posto per ogni
  smazzata successiva (4 → 1 → 2 → 3 → 4 …) (§11.3).
- La mano inizia dal giocatore **a destra del mazziere** (posizione successiva
  a quella del mazziere nell'ordine di gioco): nella prima smazzata è **pos 1**.
- Il mazziere **distribuisce** le carte; non conduce necessariamente il gioco.

## 3. Distribuzione

- Le 40 carte sono distribuite **tutte prima della prima mossa**:
  **10 carte per giocatore**; il **tavolo è inizialmente vuoto**.
- La distribuzione è deterministica: mazzo mescolato da RNG iniettato (P02);
  l'ordine fisico di distribuzione non influenza lo stato di gioco (le mani
  sono insiemi di carte, non sequenze).

## 4. Turno: giocata, cattura e priorità

Nel proprio turno il giocatore gioca **una** carta dalla mano. Regole di
cattura, in ordine di priorità:

1. **Presa di pari valore (priorità).** Se sul tavolo c'è una carta con lo
   stesso valore di presa della carta giocata, il giocatore **deve catturare
   esattamente quella carta**: carta giocata e carta catturata vanno insieme
   nella pila della squadra. È **illegale** scegliere invece una combinazione a
   somma, catturare più di una carta di pari valore o depositare. Per
   l'invariante §12 sul tavolo non possono mai esserci due carte dello stesso
   valore, quindi la "scelta tra più carte di pari valore" non si presenta
   mai in questa variante.
2. **Combinazioni a somma.** Altrimenti, se esiste almeno un sottoinsieme
   **non vuoto** di carte del tavolo la cui somma dei valori è esattamente il
   valore della carta giocata, il giocatore **deve catturare** uno di questi
   sottoinsiemi (scelta libera). Carta giocata e carte catturate vanno nella
   pila della squadra; le carte non catturate restano sul tavolo.
3. **Deposizione.** Altrimenti la carta giocata si deposita scoperta sul
   tavolo.

**La cattura è obbligatoria** (§11.9): se per una carta esiste almeno una
cattura possibile, depositarla è una mossa illegale.

## 5. Scope

- **Scopa**: cattura che **svuota il tavolo** (la carta giocata cattura tutte
  le carte presenti su un tavolo non vuoto). Vale **1 punto** per la squadra,
  registrato immediatamente come contatore di scope.
- **Scope finali** (§11.4): la cattura che vuota il tavolo con l'**ultima
  carta della smazzata** (mossa 40) **non vale scopa**: le carte si catturano
  normalmente, ma il punto scope non è assegnato.
- La raccolta delle carte residue a fine smazzata (§6) **non è** una scopa.

## 6. Fine smazzata, ultima presa e carte residue

- La smazzata termina dopo la **mossa 40** (10 carte × 4 giocatori).
- **Carte residue**: le carte rimaste sul tavolo a fine smazzata vanno alla
  squadra dell'**ultima presa** (l'ultimo giocatore che ha catturato durante
  la smazzata). Questa raccolta non vale scopa (§5).
- **L'ultima presa è sempre definita**: con la cattura obbligatoria e
  l'invariante del tavolo (§12), entro l'11ª carta giocata avviene almeno una
  cattura; una smazzata non può terminare senza prese.

## 7. Punteggio della smazzata

A fine smazzata si assegnano i punti; ogni categoria assegna al più 1 punto a
una sola squadra e a **parità nella categoria nessun punto**:

| Categoria | Regola | Punto |
|---|---|---|
| **Carte** | squadra con più carte catturate (su 40) | 1 se > 20; 20–20 → nessuno |
| **Denari (ori)** | squadra con più carte del seme Denari (su 10) | 1 se > 5; 5–5 → nessuno |
| **Settebello** | squadra che ha catturato `7D` | 1 |
| **Primiera** | somma dei valori primiera (tabella sotto) | 1 se maggiore; pari → nessuno |
| **Scope** | una per ciascuna scopa (§5) | 1 per scopa |

**Tabella primiera** — per ogni seme si somma il valore della migliore carta
catturata dalla squadra in quel seme; **seme mancante → 0** (§11.5):

| Carta | 7 | 6 | Asso | 5 | 4 | 3 | 2 | Fante/Cavallo/Re |
|---|---|---|---|---|---|---|---|---|
| Valore | 21 | 18 | 16 | 15 | 14 | 13 | 12 | 10 |

- **Pareggio di smazzata**: i punti totali delle categorie possono risultare
  uguali (es. 2–2); la smazzata è registrata come **pareggio**: i punti sono
  comunque assegnati a entrambe le squadre e si sommano ai punti partita.

## 8. Partita: obiettivo e pareggi

- **Target** (§11.1): la partita termina quando una squadra raggiunge **21
  punti** cumulati di smazzata (alternative 11/16/31 valutate e non
  adottate).
- **Chiusura della partita**: a fine smazzata, se almeno una squadra ha
  raggiunto il target e una delle due è **strettamente in vantaggio**
  sull'altra, la partita termina subito a favore della squadra in vantaggio
  (es. 23–18, o 22–21: entrambe oltre il target ma A in vantaggio → vince
  A). I punti non si contendono oltre la smazzata conclusiva.
- **Pareggio a target**: se entrambe le squadre raggiungono o superano il
  target alla fine della stessa smazzata **a parità di punti** (es. 22–22),
  si giocano smazzate aggiuntive (**a oltranza**) finché a fine smazzata una
  squadra non è strettamente in vantaggio (§11.10).

## 9. Casi limite

- Carta giocata con pari valore **e** combinazione a somma disponibile →
  vince la pari valore (§4.1; fixture FIX-002).
- Più combinazioni a somma disponibili → scelta libera (§4.2; FIX-003).
- Mossa 40 che svuota il tavolo → cattura valida, **nessuno** scope (§5;
  FIX-005).
- Tavolo vuoto a fine smazzata → nessuna carta residua (FIX-005); tavolo non
  vuoto → residue all'ultima presa (§6; FIX-006).
- Smazzata senza scope → possibile e regolare.
- Non esistono carte "residue" nel mazzo: in ogni momento le 40 carte sono
  partizionate tra mani, tavolo e pile (§12).

## 10. Contratti minimi (per P02/P03)

**Carta** (encoding canonico): `rank ∈ {A, 2, 3, 4, 5, 6, 7, 8, 9, 10}`,
`suit ∈ {D, C, S, B}`, `card_id = rank + suit`. Invariante: 40 ID unici.
Valori di presa: A=1, 2…7 come da rango, 8=8, 9=9, 10=10.

**Azione (mossa legale)**:

```json
{"card": "7D", "capture": ["3C", "4S"]}
```

- `capture` = elenco delle carte del tavolo catturate insieme alla carta
  giocata; elenco **vuoto** ⇒ deposizione.
- Generazione delle mosse legali per il giocatore di turno: per ogni carta in
  mano, §4 (priorità pari valore → combinazioni a somma → deposizione). Se
  esiste una cattura per una carta, la deposizione con quella carta non è
  legale.

**Stato** (campi minimi dell'engine):

```json
{
  "rules_version": "scopone-0.1.0",
  "match": {
    "hand_number": 1,
    "target_score": 21,
    "game_points": {"team_a": 0, "team_b": 0}
  },
  "hand": {
    "dealer": 4,
    "turn": 1,
    "move_number": 1,
    "hands": {"pos1": [], "pos2": [], "pos3": [], "pos4": []},
    "table": [],
    "captured": {"team_a": [], "team_b": []},
    "scope": {"team_a": 0, "team_b": 0},
    "last_capturing_team": null
  }
}
```

**Effetto dell'azione** (per il protocollo): la carta esce dalla mano; le
carte in `capture` escono dal tavolo ed entrano (con la carta giocata) nella
pila della squadra; con `capture` vuoto la carta entra nel tavolo; se la
cattura svuota il tavolo e la mossa non è la 40 → `scope[squadra] += 1`; se la
mossa cattura → `last_capturing_team = squadra`; a fine smazzata le eventuali
residue del tavolo vanno alla pila di `last_capturing_team` e si calcola il
punteggio di §7.

## 11. Decisioni locali approvate (gate esperto 2026-11-29)

Ogni voce è stata approvata con il valore indicato; una modifica futura
richiede una nuova `rules_version` + ADR + approvazione umana:

1. Target partita: **21** (alternative 11/16/31 — non adottate).
2. Ordine di gioco **antiorario** con posti numerati in ordine di gioco.
3. Mazziere della prima smazzata: **pos 4**; rotazione di un posto per smazzata.
4. Scope sull'ultima carta (mossa 40): **non conta**.
5. Primiera con seme mancante: **0**.
6. **Asso piglia tutto**: escluso.
7. **Napola/Napoletana** (A-2-3 di denari, punti extra): esclusa.
8. **Re bello**: escluso.
9. Cattura obbligatoria quando possibile: **sì**.
10. Pareggio a target: **oltranza**.

## 12. Invarianti (verificabili in P02)

1. **Partizione delle 40 carte**: in ogni istante mani + tavolo + pile
   contengono esattamente le 40 carte uniche (nessuna carta persa, nessuna
   duplicata).
2. **Valori distinti sul tavolo**: per §4.1 la cattura di pari valore è
   obbligatoria, quindi non possono mai trovarsi sul tavolo due carte con lo
   stesso valore di presa; il tavolo contiene al più 10 carte.
3. **Presa obbligatoria**: una deposizione con cattura disponibile è illegale.
4. **40 mosse per smazzata**; a fine smazzata `last_capturing_team` è sempre
   definito (§6).

## 13. Terminologia

- **Smazzata** (mano): una distribuzione completa del mazzo; 40 mosse.
- **Partita**: sequenza di smazzate fino al target (§8).
- **Presa/cattura**: carta giocata + carte rimosse dal tavolo (§4).
- **Combinazione**: sottoinsieme di carte del tavolo con somma uguale al
  valore della carta giocata.
- **Scopa**: cattura che svuota il tavolo (§5).
- **Mazziere**: distribuisce le carte; non coincide con chi apre il gioco.
- **Squadra A / B**: posizioni (1, 3) / (2, 4).

## 14. Fixture e approvazione

Le fixture (`docs/rules/fixtures/fixtures.json`) sono snapshot di stato
**consistenti** con i contratti §10 — partizionano sempre le 40 carte uniche
tra mani, tavolo e pile e mantengono la corrispondenza tra numero di mossa e
dimensione delle mani — ma non sono necessariamente raggiungibili da una
partita giocata dall'inizio: servono da vettori di test puntuali per l'engine
P02. Coprono: prese multiple, priorità del pari valore, combinazioni, scope,
ultima mossa (scope finali), carte residue, primiera e pareggi. Ogni campo
`expected` è verificabile a macchina (numeri, elenchi di ID carta, booleani;
niente prosa libera). Le fixture sono **APPROVATE** (gate esperto
2026-11-29, ADR-0003): `approved_by` / `approved_at` valorizzati;
`rules_version` congelata a `scopone-0.1.0` (CP01).
