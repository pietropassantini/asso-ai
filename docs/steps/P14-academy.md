# P14 — Academy: giornate 1–5

| Campo | Valore |
|---|---|
| Stato | WAITING_INDEPENDENT_REVIEW |
| Branch | `p14-academy` |
| Dipendenze | P07 DONE, P13 APPROVED e integrato |
| Specifica | PRD §4 P14, §5 e §6 |
| ADR applicabili | 0002 licenze, 0005 encoder, 0007 runtime, 0009 Lab, 0012 Bench, 0015 infrastruttura |

## CP14

- Cinque giornate da 480 minuti con materiali teorici, esempi guidati separati
  dalla missione, starter, checkpoint automatici, quiz, sfide e benchmark.
- Una mappa del percorso di costruzione dell’agente e cinque dispense da
  90 minuti con esempi svolti, strumenti per fase e prove di comprensione.
- Indice e cinque lezioni HTML offline con simulazioni e verifiche
  della comprensione, collegate alle dispense.
- Guida docente con soluzioni, chiavi dei quiz e checkpoint di recupero.
- ZIP discente con lista esplicita di file. Esecuzione dei notebook in shell
  con l'ambiente CPU P13.
- Rookie Cup con strategie lineari dichiarative e Neural Cup con pacchetti
  .asso. Entrambe usano clone, distribuzioni pubbliche e isolamento strict.
- Verifiche e limiti in [reports/P14-academy.md](../../reports/P14-academy.md).

## Verifica indipendente

Ripetere suite, lint, format e type check. Creare ed estrarre lo ZIP
discente, verificare contenuto e notebook. Eseguire i checkpoint su
starter completati, provare le due Cup e verificare i replay. Controllare
il flusso di consegna nel workspace P13 prima di usarlo in aula.
