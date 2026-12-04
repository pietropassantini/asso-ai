# Benchmark e checkpoint · Giorno 1

```bash
mkdir -p var/p14
python -m unittest -v academy.day01.checkpoint
python -m academy.practice 01 --hands 1000 --seed 23 > var/p14/day01.json
```

Ripeti il secondo comando su un altro file con gli stessi parametri e confronta
i digest. La durata del run dipende dalla CPU e dalla quota del workspace.
Per diagnosticare un errore, parti da `--hands 3` e poi riesegui tutte le 1.000.

© ASSO AI Championship contributors · CC BY 4.0.
