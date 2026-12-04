# SPDX-License-Identifier: MIT
"""Missione giorno 1. Completare act senza accedere allo stato del motore."""

from asso.protocol import Observation
from asso.sdk.agent import Agent, SeatContext
from asso.sdk.baselines import BaselineRandom, derive_seed


class RandomPolicy(Agent):
    def __init__(self, base_seed: int, context: SeatContext) -> None:
        self.rng = BaselineRandom(
            derive_seed(base_seed, seat=context.seat, hand_number=context.hand_number)
        )

    def act(self, observation: Observation) -> str:
        """Estrai in modo uniforme un id legale. Rifiuta una lista vuota."""
        raise NotImplementedError("Giorno 1: scegli un id legale con self.rng")
