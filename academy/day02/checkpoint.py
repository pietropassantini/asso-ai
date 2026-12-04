# SPDX-License-Identifier: MIT
"""Test discente: python -m unittest academy.day02.checkpoint."""

import unittest

from asso.sdk.encoder import FEATURE_NAMES, EncodedBatch

from . import starter


def batch() -> EncodedBatch:
    def row(*features: str) -> tuple[float, ...]:
        return tuple(float(name in features) for name in FEATURE_NAMES)

    return EncodedBatch(
        ("first", "second", "third"),
        (row("action_is_capture"), row("action_is_capture", "action_is_scopa"), row()),
    )


class Checkpoint(unittest.TestCase):
    def test_scores_weights_and_preserves_canonical_ties(self) -> None:
        self.assertEqual(starter.choose(batch(), {"action_is_capture": 2}), "first")
        self.assertEqual(starter.choose(batch(), {"action_is_scopa": 3}), "second")
        self.assertEqual(starter.choose(batch(), {"action_is_capture": -2}), "third")

    def test_empty_batch_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            starter.choose(EncodedBatch((), ()), {})
