# SPDX-License-Identifier: MIT
"""Test discente: python -m unittest -v academy.day04.checkpoint."""

import unittest
from dataclasses import replace

import numpy as np

from . import starter


class Checkpoint(unittest.TestCase):
    def setUp(self) -> None:
        self.x = np.array([[-1.0, 0.5], [0.2, 1.0], [0.7, -0.5], [0.0, 0.5]])
        self.target = np.array([[-0.5], [-0.9], [1.2], [-0.5]])
        self.params = starter.Parameters(
            np.array([[0.2, -0.3], [0.1, 0.4]]),
            np.zeros(2),
            np.array([[0.4], [-0.1]]),
            np.zeros(1),
        )

    def test_gradients_match_central_differences(self) -> None:
        epsilon = 1e-5
        loss, gradients = starter.loss_and_gradients(self.x, self.target, self.params)
        expected = np.tanh(self.x @ self.params.w1 + self.params.b1) @ self.params.w2
        self.assertAlmostEqual(loss, float(np.mean((expected - self.target) ** 2)))
        for key in ("w1", "b1", "w2", "b2"):
            values = getattr(self.params, key)
            analytical = getattr(gradients, key)
            self.assertEqual(values.shape, analytical.shape)
            for index in np.ndindex(values.shape):
                low, high = values.copy(), values.copy()
                low[index] -= epsilon
                high[index] += epsilon
                f_low, _ = starter.loss_and_gradients(
                    self.x, self.target, replace(self.params, **{key: low})
                )
                f_high, _ = starter.loss_and_gradients(
                    self.x, self.target, replace(self.params, **{key: high})
                )
                self.assertAlmostEqual(
                    analytical[index], (f_high - f_low) / (2 * epsilon), places=5
                )

    def test_training_and_validation(self) -> None:
        x_train, y_train = self.x[:3], self.target[:3]
        x_val, y_val = self.x[3:], self.target[3:]
        params = self.params
        train_before, _ = starter.loss_and_gradients(x_train, y_train, params)
        val_before, _ = starter.loss_and_gradients(x_val, y_val, params)
        for _ in range(80):
            _, gradient = starter.loss_and_gradients(x_train, y_train, params)
            params = starter.update(params, gradient, 0.15)
        train_after, _ = starter.loss_and_gradients(x_train, y_train, params)
        val_after, _ = starter.loss_and_gradients(x_val, y_val, params)
        print(f"train MSE {train_before:.5f} -> {train_after:.5f}")
        print(f"validation MSE {val_before:.5f} -> {val_after:.5f}")
        self.assertLess(train_after, train_before)
        self.assertTrue(np.isfinite(val_after))

    def test_refuses_bad_targets(self) -> None:
        for target in (self.target.ravel(), np.full_like(self.target, np.nan)):
            with self.assertRaises(ValueError):
                starter.loss_and_gradients(self.x, target, self.params)
