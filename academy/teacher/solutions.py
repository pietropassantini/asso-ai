# SPDX-License-Identifier: MIT
"""Soluzioni di recupero CP14. Distribuzione riservata al docente."""

from collections.abc import Mapping, Sequence

import numpy as np

from academy.day01.starter import RandomPolicy
from academy.day03.starter import Array
from academy.day04.starter import Parameters
from asso.protocol import Observation
from asso.sdk.encoder import FEATURE_NAMES, EncodedBatch


def random_act(self: RandomPolicy, observation: Observation) -> str:
    choices = observation.legal_action_ids
    if not choices:
        raise ValueError("empty action space")
    return choices[self.rng.randrange(len(choices))]


def choose(batch: EncodedBatch, weights: Mapping[str, int]) -> str:
    if not batch.rows:
        raise ValueError("empty action space")
    columns = tuple(weights.get(name, 0) for name in FEATURE_NAMES)
    scores = [sum(x * w for x, w in zip(row, columns, strict=True)) for row in batch.rows]
    return batch.action_ids[max(range(len(scores)), key=scores.__getitem__)]


def _validate_network(x: Array, w1: Array, b1: Array, w2: Array, b2: Array) -> None:
    if (
        x.ndim != 2
        or not x.size
        or w1.ndim != 2
        or not w1.size
        or w1.shape[0] != x.shape[1]
        or b1.shape != (w1.shape[1],)
        or w2.shape != (w1.shape[1], 1)
        or b2.shape != (1,)
    ):
        raise ValueError("incompatible shapes")
    if any(not np.isfinite(values).all() for values in (x, w1, b1, w2, b2)):
        raise ValueError("non-finite network inputs")


def forward(x: Array, w1: Array, b1: Array, w2: Array, b2: Array) -> Array:
    _validate_network(x, w1, b1, w2, b2)
    scores = (np.maximum(x @ w1 + b1, 0) @ w2 + b2)[:, 0]
    if not np.isfinite(scores).all():
        raise ValueError("non-finite scores")
    return scores


def loss_and_gradients(x: Array, target: Array, params: Parameters) -> tuple[float, Parameters]:
    _validate_network(x, params.w1, params.b1, params.w2, params.b2)
    if target.shape != (len(x), 1) or not np.isfinite(target).all():
        raise ValueError("invalid targets")
    hidden = np.tanh(x @ params.w1 + params.b1)
    error = hidden @ params.w2 + params.b2 - target
    loss = float(np.mean(error**2))
    d_score = (2 / len(x)) * error
    d_hidden = (d_score @ params.w2.T) * (1 - hidden**2)
    gradient = Parameters(
        x.T @ d_hidden, d_hidden.sum(axis=0), hidden.T @ d_score, d_score.sum(axis=0)
    )
    if not np.isfinite(loss) or any(
        not np.isfinite(value).all()
        for value in (gradient.w1, gradient.b1, gradient.w2, gradient.b2)
    ):
        raise ValueError("non-finite loss or gradients")
    return loss, gradient


def audit_split(train: Sequence[str], validation: Sequence[str]) -> tuple[int, int]:
    seen_train = set(train)
    seen_validation = set(validation)
    if not seen_train or not seen_validation:
        raise ValueError("empty split")
    if len(seen_train) != len(train) or len(seen_validation) != len(validation):
        raise ValueError("duplicate deal")
    if seen_train & seen_validation:
        raise ValueError("deal leakage")
    return len(seen_train), len(seen_validation)
