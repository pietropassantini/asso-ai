# Guida docente · Giorni 1–5

Distribuisci solo lo ZIP discente. Il repository sorgente contiene anche le
[chiavi dei quiz](quiz-keys.md) e le [soluzioni di recupero](solutions.py).
La separazione dello ZIP controlla la distribuzione in aula. Il materiale
sorgente rimane consultabile da chi accede al repository.

```bash
mkdir -p var/p14
python -m academy.teacher.distribute var/p14/student-kit.zip
```

Per P13, dopo aver preparato roster e container secondo `docs/install-cpu.md`,
copia lo ZIP in una directory del workspace del discente. Il sistema esegue il
notebook offline con Python, senza server Jupyter. Esempio per un singolo
workspace appena provisionato.

```bash
docker exec -i asso-lab-ada-lovelace sh -c 'umask 077; cat > /workspace/student-kit.zip' \
  < var/p14/student-kit.zip
docker exec asso-lab-ada-lovelace python -m zipfile -e /workspace/student-kit.zip /workspace/p14
docker exec -w /workspace/p14 asso-lab-ada-lovelace python -m academy.notebook 01
```

### Postazione CPU per il giorno 5

Prenota un host Linux con ambiente Python/Lab già installato e P05 strict
operativo. La prova PyTorch su host ha raggiunto circa 433 MiB di RSS per
processo. I workspace P13 hanno un limite provvisorio di 384 MiB e il loro
profilo Docker può impedire il probe strict di P05. Pianifica training ed
esecuzione strict sulla postazione CPU. Lascia i limiti P13 in vigore.

Fai estrarre lo ZIP in una directory di lavoro separata per ogni discente.
Il discente copia dal workspace il proprio starter completato e il journal,
attiva l'ambiente concordato, quindi lancia i comandi del
[benchmark del giorno 5](../day05/benchmark.md). Il docente può assegnare
turni sequenziali sulle postazioni disponibili. Il discente torna nel
workspace con dataset, pacchetto, log di training e report JSON. Per le
Cup il docente raccoglie soltanto i JSON Rookie o i pacchetti Neural e
lancia il runner da un clone del repository sull'host Linux.

## Conduzione e recupero

Apri il giorno 1 con [il percorso di costruzione dell'agente](../teoria.md).
Chiedi ai discenti di indicare quali componenti scriveranno e quali trovano
nel progetto. Nei primi 90 minuti di ogni giornata segui la dispensa
indicata in `lesson.md`. Parti dall'obiettivo, svolgi l'esempio a lavagna
e usa la prova di comprensione finale prima di aprire il notebook.
Apri [l’indice HTML](../teoria/index.html) dal kit estratto su un browser
locale e fai prevedere il risultato prima di muovere i controlli.
Durante il laboratorio chiedi al discente di predire l'output prima di eseguire il codice. Nella missione raccogli un test
rosso e chiedi quale parte del contratto abbia rilevato. Mantieni libera
l'ottimizzazione dopo il checkpoint base, con una sola variante per prova.
Usa la [rubrica](../rubric.md) per assegnare credito alla spiegazione e alla
riproducibilità. Fornisci il riferimento solo dopo un tentativo documentato.

| Giorno | Sblocco in aula | Rientro nel percorso |
|---|---|---|
| 1 | Fissa una vista con una sola mossa, poi passa a dieci. Fai distinguere seed della politica e della distribuzione. | Prova tre smazzate, poi completa il run da 1.000. `random_act` offre un riferimento. |
| 2 | Dai due righe con un solo flag diverso. Chiedi di predire il tie-break. | Riparti dal file `weights.json` e da `choose`. Riesegui le 32 coppie con pesi dichiarati. |
| 3 | Fornisci gli intermedi attesi per le due richieste in biblioteca. | Usa `forward` come riferimento e fai aggiungere un test da una sola riga. |
| 4 | Controlla prima un solo bias con differenze finite. | Usa `loss_and_gradients` per ricostruire il flusso. Riesegui il checkpoint e registra le due loss. |
| 5 | Verifica prima l'audit su 8 mani. In caso di ambiente indisponibile genera un pacchetto di recupero sul laboratorio docente. | Usa `audit_split` e il comando del benchmark. Con un pacchetto di recupero, il discente riprende dalla validazione e rifà il training quando possibile. |

Per il recupero del giorno 5 il docente può eseguire i comandi `generate` e
`train` del [benchmark](../day05/benchmark.md) su un host CPU, poi consegnare
`.assodset`, `.asso`, log e hash. Conserva nel journal la provenienza del
modello. La consegna individuale del training si verifica col suo log.

## Rookie Cup · Giorno 2

Chiedi un JSON dei pesi congelato più il journal paired. Il docente compila
i pesi in un modello lineare ONNX con l'encoder ASSO. Si accettano solo
feature d'azione, senza eseguire starter Python, plugin o codice dei discenti.
Ogni entrante ha un worker strict proprio e le quattro postazioni hanno
istanze agente distinte. I grafi non hanno memoria tra le decisioni.

Prova riproducibile con due configurazioni minime dalla radice del repository.

```bash
mkdir -p var/p14
printf '%s\n' '{"action_is_scopa": 1}' > var/p14/rookie-scopa.json
python -m academy.teacher.cups rookie --distributions 2 --start 100 \
  --entrant presa=academy/day02/weights.json --entrant scopa=var/p14/rookie-scopa.json \
  --out var/p14/rookie.json
python -m asso.bench verify var/p14/rookie.json
```

## Neural Cup · Giorno 5

Raccogli pacchetti `.asso` e log del training. Controlla con
`asso validate PACCHETTO --json` e registra l'hash del pacchetto ammesso.
Per una prova docente usa i comandi qui sotto. Per la gara sostituisci i due
modelli con i pacchetti dei partecipanti e ripeti `--entrant` per tutti.

```bash
mkdir -p var/p14
python -m asso.lab generate --teacher classic --seed 45000 --hands 24 --out var/p14/demo.assodset
for seed in 71 72; do
  python -m asso.lab train --backend torch --data var/p14/demo.assodset \
    --seed "$seed" --split-seed 13 --val-fraction 0.25 --epochs 3 --hidden 16 --batch 16 \
    --out-model "var/p14/neural-$seed.asso"
done
python -m academy.teacher.cups neural --distributions 2 --start 101 \
  --entrant primo=var/p14/neural-71.asso --entrant secondo=var/p14/neural-72.asso \
  --out var/p14/neural.json
python -m asso.bench verify var/p14/neural.json
```

Per entrambe le Cup pubblica prima della gara roster, hash, budget,
intervallo di sviluppo, regola di punteggio e contestazione. Ogni coppia
gioca otto smazzate per distribuzione, con rotazioni e scambio di squadre.
Dimensiona il numero di distribuzioni sul tempo disponibile e stima il
totale con `8 × distribuzioni × N × (N−1) / 2`. Le due distribuzioni qui
sopra servono a verificare il flusso. Congela i file prima del primo run.

Raccogli il JSON, la classifica, i replay, l'esito di `verify` e il journal.
Se compare un forfeit, conserva l'audit con causa e mossa. Il docente decide
eventuali contestazioni prima di assegnare il premio. I replay disponibili
coprono le smazzate complete. I report usano distribuzioni pubbliche di
sviluppo e sono distinti dai risultati holdout del campionato.

© ASSO AI Championship contributors · CC BY 4.0.
