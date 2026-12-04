# Giorno 1 · Agenti, osservazioni e azioni

**Prerequisiti.** Funzioni, liste e test di base. Avvia il laboratorio Python.

| Minuti | Attività | Risultato atteso |
|---:|---|---|
| 90 | [Teoria](dispensa.md) | Spiega lo stato autorevole del motore, la vista per posto e il contratto dell'agente. |
| 90 | Esempio guidato (`guided.ipynb`) | Segui il notebook sul robot di magazzino. Nomina le azioni ammissibili prima di estrarre. |
| 60 | Laboratorio | Gioca una smazzata con `asso play --seat-agent random --opponents random --seed 7`. Osserva i 40 turni e il digest. |
| 120 | Missione (`starter.py`) | Completa `RandomPolicy.act`, usando il generatore già derivato per posto e smazzata. Gestisci la vista terminale. |
| 60 | [Ottimizzazione](challenge.md) | Prova a rendere più leggibile il codice di selezione e misura due seed, con lo stesso budget. |
| 60 | [Checkpoint](benchmark.md) | Esegui i test e compila il [quiz](quiz.md). |

**Consegna.** Starter, esito dei test, JSON di 1.000 smazzate e journal con seed e digest.

**Accettazione.** 1.000 smazzate concluse, 40 mosse ciascuna, stato finale valido e replay verificabile. Lo stesso seed produce lo stesso digest.

Durante la teoria apri la [lezione interattiva](../teoria/giorno-1.html).
Avvia l'esempio in shell con `python -m academy.notebook 01`.
Per il ripasso usa lo [script video](video.md). Registra le prove nel
[journal](../journal.md) e valuta la consegna con la [rubrica](../rubric.md).

© ASSO AI Championship contributors · CC BY 4.0.
