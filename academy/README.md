# ASSO Academy · Giorni 1–5

Percorso di 40 ore per programmatori. Servono dimestichezza con funzioni, test
e terminale. Le giornate introducono progressivamente Python, NumPy e PyTorch.
Ogni giorno dedica 90 minuti alla teoria, 90 all'esempio guidato, 60 al
laboratorio, 120 alla missione, 60 all'ottimizzazione e 60 al checkpoint.
Il pranzo è escluso dalle otto ore.

| Giorno | Tema | Consegna |
|---|---|---|
| [1](day01/lesson.md) | Agente casuale | 1.000 smazzate legali e replay verificati |
| [2](day02/lesson.md) | Euristiche | Scorer deterministico, confronto paired e Rookie Cup |
| [3](day03/lesson.md) | Rete neurale | Forward vettoriale e verifica numerica |
| [4](day04/lesson.md) | Apprendimento | Backprop, differenze finite e curve train/validation |
| [5](day05/lesson.md) | Imitazione | Modello PyTorch, export e Neural Cup |

Inizia da [Come si costruisce un agente ASSO](teoria.md). Presenta il flusso
completo, gli strumenti e il motivo per cui entrano nel percorso. Ogni
giornata ha una dispensa teorica di 90 minuti prima del notebook. Per
provare i concetti nel browser, apri le [lezioni HTML](teoria/index.html)
dalla cartella estratta. CSS e JavaScript sono inclusi nel kit.

## Avvio

Nel laboratorio P13, estrai lo ZIP del docente in una directory del workspace
ed entra nella directory che contiene `academy/`. Da un clone completo puoi
operare nella radice del repository. Per l'ambiente locale usa Python 3.12+ e,
dalla radice del repository, installa le dipendenze CPU già fissate dal progetto.

```bash
python -m pip install -e '.[lab]' --extra-index-url https://download.pytorch.org/whl/cpu
```

Per ogni giorno apri `lesson.md`, leggi la dispensa teorica, esegui il
notebook guidato e poi lavora su `starter.py`. Il notebook contiene un esempio su un altro problema. Puoi usare
Jupyter se già disponibile oppure eseguirlo senza installare nulla nel workspace.

```bash
python -m academy.notebook 01
python -m unittest -v academy.day01.checkpoint
```

I test del checkpoint esercitano il tuo starter e falliscono fino al completamento.
Usa sempre `python -m …` dalla directory che contiene `academy/`. Scrivi gli
artefatti in `var/p14/` o in un'altra directory di lavoro e compila il
[journal](journal.md) per documentare il metodo. La [rubrica](rubric.md) serve
per l'autovalutazione. Consulta il docente per i checkpoint di recupero.

Testi e notebook originali © ASSO AI Championship contributors · CC BY 4.0.
Il codice Python e la configurazione di esempio sono MIT (LICENSE).
