# SPDX-License-Identifier: MIT
"""Missione giorno 5. Audit indipendente del raggruppamento dei dati."""

from collections.abc import Sequence


def audit_split(train: Sequence[str], validation: Sequence[str]) -> tuple[int, int]:
    """Rifiuta insiemi vuoti, distribuzioni duplicate o condivise.

    Gli elementi sono le identità delle distribuzioni, già calcolate dal Lab.
    Restituisci (numero di distribuzioni train, numero di distribuzioni validation).
    """
    raise NotImplementedError("Giorno 5: verifica la separazione per distribuzione")
