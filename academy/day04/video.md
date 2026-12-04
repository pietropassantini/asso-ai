# Script video · Loss, gradienti e backpropagation

| Tempo | A schermo | Voce e azione |
|---|---|---|
| 00:00–01:00 | Sensore con previsione 2w e target 6 | «Con w=1 prevedo 2 e ottengo un errore di −4. In quale direzione devo spostare w per ridurre la loss?» |
| 01:00–04:00 | Grafico qualitativo con w−ε e w+ε | «Sposto solo questo parametro. La differenza fra due loss, divisa per 2ε, stima la derivata sul punto.» Mostra il confronto nel notebook. |
| 04:00–07:00 | Frecce da MSE agli strati W₂ e W₁ | «Misuro l'errore allo score, lo propago tramite i pesi del secondo strato e lo moltiplico per la derivata della tanh. La forma del gradiente deve seguire quella del parametro.» |
| 07:00–09:00 | MSE train e validation prima e dopo | «I gradienti vedono soltanto il training. La validation misura ciò che accade a pesi fissi su una riga separata.» Chiedi come indagare due metriche che divergono. |

© ASSO AI Championship contributors · CC BY 4.0.
