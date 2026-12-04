# Dispensa · Imitazione supervisionata ed export

Il teacher gioca con il normale protocollo. Ogni esempio registra le mosse
legali del turno, le feature per candidato e l'indice dell'azione del teacher.
Il modello produce un logit per mossa. La cross-entropy usa un denominatore
softmax distinto per decisione. Con una sola mossa la probabilità è 1.
L'accuracy misura quante volte il modello ripete la scelta del teacher.

Lo split si fa per distribuzione, perché turni della stessa smazzata
condividono le carte e la storia. Lab calcola un'identità canonica che aiuta
a scoprire sovrapposizioni anche quando cambiano altri identificatori.
Registra seed di split, digest del dataset e versioni.

L'export produce un pacchetto con manifesto, modello ONNX, model card e
checksum. Il runtime controlla contratto e parità di inferenza, poi sceglie
una mossa fra gli id legali. Un modello con buona accuracy può perdere a
Scopone. I replay e i confronti paired misurano il comportamento in gioco.

© ASSO AI Championship contributors · CC BY 4.0.
