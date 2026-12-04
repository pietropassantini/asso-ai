# Benchmark e checkpoint · Giorno 2

```bash
mkdir -p var/p14
python -m unittest -v academy.day02.checkpoint
python -m academy.practice 02 --weights academy/day02/weights.json --hands 32 --seed 100 > var/p14/day02.json
```

Cerca 64 smazzate, divise in coppie con identico `deal_digest` e orientamenti
scambiati. Annota differenza media e numero di vittorie, pareggi e sconfitte.
Consegna il JSON dei pesi congelato al docente per la Rookie Cup.

© ASSO AI Championship contributors · CC BY 4.0.
