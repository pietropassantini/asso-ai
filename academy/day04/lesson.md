# Giorno 4 · Loss, gradienti e backpropagation

**Prerequisiti.** Forward NumPy, derivata semplice e algebra matriciale del giorno 3.

| Minuti | Attività | Risultato atteso |
|---:|---|---|
| 90 | [Teoria](dispensa.md) | Distingui loss, derivata locale, regola della catena, SGD e validazione. |
| 90 | Esempio guidato (`guided.ipynb`) | Segui il notebook sulla taratura di un sensore. Confronta derivata analitica e differenze finite. |
| 60 | Laboratorio | Calcola a mano un aggiornamento scalare. Verifica l'effetto di un learning rate esagerato sul sensore. |
| 120 | Missione (`starter.py`) | Completa loss e gradienti per una piccola rete tanh. Allena solo sulle righe train e misura entrambe le loss. |
| 60 | [Ottimizzazione](challenge.md) | Varia inizializzazione o learning rate, uno alla volta. Riporta instabilità e risultati controintuitivi. |
| 60 | [Checkpoint](benchmark.md) | Esegui i test e compila il [quiz](quiz.md). |

**Consegna.** Gradienti, esito di differenze finite, log di train/validation e journal.

**Accettazione.** Gradienti con le forme dei parametri, accordo numerico sul caso fisso, loss train in calo e validation finita su righe separate.

Durante la teoria apri la [lezione interattiva](../teoria/giorno-4.html).
Avvia l'esempio in shell con `python -m academy.notebook 04`.
Per il ripasso usa lo [script video](video.md). Registra le prove nel
[journal](../journal.md) e valuta la consegna con la [rubrica](../rubric.md).

© ASSO AI Championship contributors · CC BY 4.0.
