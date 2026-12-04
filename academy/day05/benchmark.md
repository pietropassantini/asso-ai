# Benchmark e checkpoint · Giorno 5

Esegui questa sequenza in una directory discente su un host Linux CPU con
l'ambiente Academy installato. Il docente assegna la postazione per
training e inferenza strict come indicato nella guida. Copia lì lo ZIP
discente ed estrailo, oppure trasferisci il tuo kit di lavoro dal workspace
P13. Conserva la stessa versione di `starter.py` e del journal fra i due
ambienti.

```bash
mkdir -p var/p14
python -m unittest -v academy.day05.checkpoint
python -m asso.lab generate --teacher classic --seed 45000 --hands 24 --out var/p14/day05.assodset
python -m academy.day05.audit var/p14/day05.assodset --split-seed 13 --val-fraction 0.25
python -m asso.lab train --backend torch --data var/p14/day05.assodset \
  --seed 71 --split-seed 13 --val-fraction 0.25 --epochs 3 --hidden 16 --batch 16 \
  --out-model var/p14/day05.asso --out-log var/p14/day05-train.json
asso validate var/p14/day05.asso --json > var/p14/day05-validate.json
asso play --seat-agent var/p14/day05.asso --opponents classic --seed 47000 --json > var/p14/day05-play.json
for baseline in random classic; do
  python -m asso.lab compare --model var/p14/day05.asso --against "$baseline" \
    --seed-base 47000 --seeds 8 --out "var/p14/day05-$baseline.json"
done
```

Controlla audit, hash, assenza di errori, 40 mosse e modalità strict. Nella
Neural Cup si ripete il confronto tra modelli degli iscritti in clone, con
rotazioni e scambio di squadre. Congela la versione da consegnare dopo le
prove di sviluppo.

© ASSO AI Championship contributors · CC BY 4.0.
