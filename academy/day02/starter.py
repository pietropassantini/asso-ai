# SPDX-License-Identifier: MIT
"""Missione giorno 2. Punteggio lineare per azione e spareggio canonico."""

from collections.abc import Mapping

from asso.protocol import Observation
from asso.sdk.agent import Agent
from asso.sdk.encoder import EncodedBatch, encode_batch


def choose(batch: EncodedBatch, weights: Mapping[str, int]) -> str:
    """Somma prodotti tra pesi e feature per riga. A parità usa la prima. Rifiuta batch vuoti."""
    raise NotImplementedError("Giorno 2: implementa lo scoring per candidato")


class Heuristic(Agent):
    def __init__(self, weights: Mapping[str, int]) -> None:
        self.weights = dict(weights)

    def act(self, observation: Observation) -> str:
        return choose(encode_batch(observation), self.weights)
