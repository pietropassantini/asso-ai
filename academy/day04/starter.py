# SPDX-License-Identifier: MIT
"""Missione giorno 4. Backpropagation di una rete tanh con regressione MSE."""

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

Array = NDArray[np.float64]


@dataclass(frozen=True)
class Parameters:
    w1: Array
    b1: Array
    w2: Array
    b2: Array


def loss_and_gradients(x: Array, target: Array, params: Parameters) -> tuple[float, Parameters]:
    """Usa tanh nello strato nascosto, uscita lineare [N,1] e MSE media.

    Restituisci gradienti nelle forme dei parametri. Rifiuta batch vuoti,
    forme incompatibili e valori non finiti con ValueError.
    """
    raise NotImplementedError("Giorno 4: implementa loss e backpropagation")


def update(params: Parameters, gradients: Parameters, rate: float) -> Parameters:
    """Esegui un passo di discesa. Conserva gli array di partenza."""
    if not np.isfinite(rate) or rate <= 0:
        raise ValueError("learning rate must be finite and positive")
    return Parameters(
        params.w1 - rate * gradients.w1,
        params.b1 - rate * gradients.b1,
        params.w2 - rate * gradients.w2,
        params.b2 - rate * gradients.b2,
    )
