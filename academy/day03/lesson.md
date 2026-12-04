# Giorno 3 · Forward di una rete neurale

**Prerequisiti.** Vettori, funzioni e checkpoint del giorno 2. NumPy nel laboratorio.

| Minuti | Attività | Risultato atteso |
|---:|---|---|
| 90 | [Teoria](dispensa.md) | Spiega neurone affine, dimensioni, ReLU e uscita lineare. |
| 90 | Esempio guidato (`guided.ipynb`) | Segui il notebook sul carico in biblioteca. Verifica una riga prima di vettorializzare due richieste. |
| 60 | Laboratorio | Ispeziona forme e broadcast nel notebook. Usa `encode_batch` su una vista di sviluppo e annota il numero di candidati. |
| 120 | Missione (`starter.py`) | Completa `forward` nello starter. Verifica batch di N righe, singolo candidato e input non validi. |
| 60 | [Ottimizzazione](challenge.md) | Confronta batch e ciclo per N=1 e N=32, verificando la stessa uscita prima di riportare i tempi. |
| 60 | [Checkpoint](benchmark.md) | Esegui i test e compila il [quiz](quiz.md). |

**Consegna.** Forward, test numerici, tabella forme e journal dell'esperimento.

**Accettazione.** Un valore finito per candidato nella forma [N]. Errore esplicito su batch vuoto, forme incompatibili o valori non finiti.

Durante la teoria apri la [lezione interattiva](../teoria/giorno-3.html).
Avvia l'esempio in shell con `python -m academy.notebook 03`.
Per il ripasso usa lo [script video](video.md). Registra le prove nel
[journal](../journal.md) e valuta la consegna con la [rubrica](../rubric.md).

© ASSO AI Championship contributors · CC BY 4.0.
