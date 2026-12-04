# SPDX-License-Identifier: MIT
"""Missione giorno 3. Forward NumPy con strato nascosto ReLU."""

import numpy as np
from numpy.typing import NDArray

Array = NDArray[np.float64]


def forward(x: Array, w1: Array, b1: Array, w2: Array, b2: Array) -> Array:
    """Calcola score [N] da x [N,D], w1 [D,H], b1 [H], w2 [H,1], b2 [1].

    Applica ReLU solo allo strato nascosto. Solleva ValueError su forme errate,
    batch vuoti o valori non finiti (inclusi gli score).
    """
    raise NotImplementedError("Giorno 3: implementa il forward in batch")
