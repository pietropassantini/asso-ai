"""Supervised (imitation) training with the didactic NumPy network (P07).

The loop is deliberately the smallest honest supervised trainer:

1. split the dataset **by hand** (zero overlap, seeded);
2. initialise the MLP from ``seed`` (PCG64, documented scales);
3. for every epoch: shuffle the training decisions with the PCG64 stream
   seeded at ``seed + 1_000_003`` (a distinct, documented stream), take
   mini-batches of ``batch_decisions`` decisions, compute the mean
   per-decision softmax cross-entropy, backpropagate by hand and apply
   plain SGD;
4. after every epoch, record the training loss, the validation loss and the
   validation top-1 accuracy (first-max tie-break, the runtime contract);
5. stop early when the soft ``time_budget_s`` is exceeded between epochs.

Determinism: same (dataset digest, config) → same epoch shuffles, same
initial weights, same arithmetic → identical weights on the same NumPy/BLAS
environment (ADR-0009; the digest excludes wall-clock fields).
"""

from __future__ import annotations

import time
from typing import Final

import numpy as np

from .dataset import ImitationDataset, flatten_samples
from .numpy_net import MlpSpec, NumPyMlp, evaluate
from .train import (
    NUMPY_TRAINER_VERSION,
    EpochRecord,
    TrainConfig,
    TrainResult,
    environment_fingerprint,
    weights_digest,
)

SHUFFLE_SEED_OFFSET: Final[int] = 1_000_003
"""Added to the config seed to derive the epoch-shuffle PCG64 stream."""


def train_numpy(dataset: ImitationDataset, config: TrainConfig) -> TrainResult:
    """Train the didactic NumPy MLP on `dataset` and return the full record."""
    started = time.monotonic()
    spec = MlpSpec(hidden=config.hidden, activation=config.activation)
    net = NumPyMlp.initialize(spec, seed=config.seed)
    split = dataset.split(val_fraction=config.val_fraction, seed=config.split_seed)
    train_samples = split.train.samples
    val_rows, val_offsets, val_targets = flatten_samples(split.validation.samples)

    rng = np.random.Generator(np.random.PCG64(config.seed + SHUFFLE_SEED_OFFSET))
    epochs: list[EpochRecord] = []
    stopped_early = False
    for epoch in range(1, config.epochs + 1):
        if time.monotonic() - started > config.time_budget_s:
            stopped_early = True
            break
        order = rng.permutation(len(train_samples))
        total_loss = 0.0
        total_decisions = 0
        for start in range(0, len(order), config.batch_decisions):
            chunk = order[start : start + config.batch_decisions]
            batch = [train_samples[int(index)] for index in chunk]
            rows, offsets, targets = flatten_samples(batch)
            loss, grads = net.loss_and_grad(rows, offsets, targets)
            net.apply_gradients(grads, config.learning_rate)
            total_loss += loss * len(batch)
            total_decisions += len(batch)
        train_loss = total_loss / total_decisions
        val_loss, val_accuracy = evaluate(net, val_rows, val_offsets, val_targets)
        epochs.append(
            EpochRecord(
                epoch=epoch,
                train_loss=train_loss,
                val_loss=val_loss,
                val_accuracy=val_accuracy,
            )
        )
    layers = net.layers()
    elapsed = time.monotonic() - started
    return TrainResult(
        trainer="numpy",
        trainer_version=NUMPY_TRAINER_VERSION,
        config=config,
        dataset_digest=dataset.digest(),
        train_hand_keys=split.train.hand_keys,
        val_hand_keys=split.validation.hand_keys,
        train_deal_ids=split.train.deal_ids,
        val_deal_ids=split.validation.deal_ids,
        epochs=tuple(epochs),
        stopped_early=stopped_early,
        elapsed_s=elapsed,
        layers=layers,
        weights_sha256=weights_digest(layers),
        environment=environment_fingerprint(),
    )
