# SPDX-License-Identifier: MIT
"""Test discente: python -m unittest academy.day03.checkpoint."""

import unittest

import numpy as np

from . import starter


class Checkpoint(unittest.TestCase):
    def setUp(self) -> None:
        self.x = np.array([[2.0, -3.0], [1.0, 4.0]])
        self.w1 = np.eye(2)
        self.b1 = np.array([-1.0, 0.0])
        self.w2 = np.array([[2.0], [-1.0]])
        self.b2 = np.array([0.5])

    def test_forward_keeps_single_negative_output_and_batch_order(self) -> None:
        args = (self.w1, self.b1, self.w2, self.b2)
        np.testing.assert_allclose(starter.forward(self.x, *args), [2.5, -3.5])
        np.testing.assert_allclose(starter.forward(self.x[1:], *args), [-3.5])
        np.testing.assert_allclose(starter.forward(self.x[::-1], *args), [-3.5, 2.5])

    def test_rejects_broadcasting_empty_and_nonfinite_data(self) -> None:
        with self.assertRaises(ValueError):
            starter.forward(self.x, self.w1, self.b1[:1], self.w2, self.b2)
        for x in (self.x[:0], np.full_like(self.x, np.inf)):
            with self.assertRaises(ValueError):
                starter.forward(x, self.w1, self.b1, self.w2, self.b2)
