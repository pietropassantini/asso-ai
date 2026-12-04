# Benchmark e checkpoint · Giorno 4

```bash
mkdir -p var/p14
python -m unittest -v academy.day04.checkpoint 2>&1 | tee var/p14/day04.log
```

Il test di gradienti perturba separatamente tutti i parametri. Il secondo
test usa tre righe per aggiornare i pesi e una quarta per misurare la
validation. Registra MSE prima e dopo e scostamenti del gradient check.

© ASSO AI Championship contributors · CC BY 4.0.
