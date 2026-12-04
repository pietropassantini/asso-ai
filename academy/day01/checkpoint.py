# SPDX-License-Identifier: MIT
"""Test discente: python -m unittest academy.day01.checkpoint."""

import unittest

from asso.engine import deal_hand
from asso.protocol import observe
from asso.sdk import MultiAgentAdapter
from asso.sdk.agent import SeatContext
from asso.sdk.baselines import BaselineRandom

from . import starter


class Checkpoint(unittest.TestCase):
    def test_choice_is_legal_and_reproducible(self) -> None:
        state = deal_hand(BaselineRandom(9))
        observation = observe(state, 1)
        context = SeatContext(1, observation.team, 1)
        agents = [starter.RandomPolicy(12, context) for _ in range(2)]
        choices = [[agent.act(observation) for _ in range(24)] for agent in agents]
        self.assertEqual(*choices)
        self.assertGreater(len(set(choices[0])), 1)
        self.assertTrue(set(choices[0]) <= set(observation.legal_action_ids))

    def test_terminal_observation_is_refused(self) -> None:
        initial = deal_hand(BaselineRandom(12))
        record = MultiAgentAdapter.clone(lambda ctx: starter.RandomPolicy(3, ctx)).play_hand(
            initial
        )
        observation = observe(record.final_state, 1, record.history)
        with self.assertRaises(ValueError):
            starter.RandomPolicy(3, SeatContext(1, observation.team, 1)).act(observation)
