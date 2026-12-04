# Giorno 5 · Imitazione supervisionata ed export

**Prerequisiti.** Forward, loss e split del giorno 4. Ambiente CPU con extra lab.

| Minuti | Attività | Risultato atteso |
|---:|---|---|
| 90 | [Teoria](dispensa.md) | Spiega dataset da demonstrator, gruppi di azioni legali, cross-entropy e pacchetto .asso. |
| 90 | Esempio guidato (`guided.ipynb`) | Segui il notebook del dispatch di assistenza. Prova softmax su richieste con candidati di numerosità diversa. |
| 60 | Laboratorio | Genera 8 smazzate di prova. Leggi i metadati e ricostruisci lo split per identità di distribuzione. |
| 120 | Missione (`starter.py`) | Completa l'audit dello split, genera il dataset e addestra un proprio modello PyTorch. Valida e gioca una smazzata. |
| 60 | [Ottimizzazione](challenge.md) | Modifica un iperparametro o il teacher. Confronta Random e Classic sulle stesse distribuzioni di sviluppo. |
| 60 | [Checkpoint](benchmark.md) | Esegui i test e compila il [quiz](quiz.md). |

**Consegna.** Audit split, log PyTorch, .asso con hash, replay e due risultati paired. Presenta il modello alla Neural Cup.

**Accettazione.** Split disgiunto per distribuzione, metriche finite, export conforme e 40 mosse legali in strict isolation. Nessun requisito di vittoria.

Durante la teoria apri la [lezione interattiva](../teoria/giorno-5.html).
Avvia l'esempio in shell con `python -m academy.notebook 05`.
Per il ripasso usa lo [script video](video.md). Registra le prove nel
[journal](../journal.md) e valuta la consegna con la [rubrica](../rubric.md).

© ASSO AI Championship contributors · CC BY 4.0.
