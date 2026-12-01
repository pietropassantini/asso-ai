"""Optional PyTorch supervised trainer (PRD §2 Lab, P07, ADR-0009).

This module requires PyTorch and is imported **lazily** by
:func:`asso.lab.train_torch`; the rest of the lab (dataset, NumPy network,
export, comparisons) never needs it. Install (CPU-only, exact pin):

    pip install "asso[lab]" --extra-index-url https://download.pytorch.org/whl/cpu

The architecture mirrors :class:`~asso.lab.numpy_net.NumPyMlp` exactly
(``nn.Linear`` stack, activation between layers, one linear output unit),
so weights transfer 1:1 (transposed, because ``nn.Linear`` stores
``[out, in]`` while the builder layout is ``[in, out]``).

**Export** is a deterministic weight transfer into the versioned
:func:`asso.runtime.builder.mlp_model` graph — *not* ``torch.onnx.export``:
the builder graph is conformant by construction (allowed operators, shape
contract, deterministic bytes) and is the same path used by the NumPy
trainer and by the P05 test models. ``torch.onnx.export`` emits
version-sensitive graphs (Shape/Scalar ops, IR/opset drift) that would need
per-release re-validation; that risk is not worth it for a didactic base
path (ADR-0009).

Optimiser: Adam with the config learning rate (the didactic contrast with
the NumPy trainer's plain SGD — day 5 leaves the optimiser free). The loss
is the same mean per-decision softmax cross-entropy.

Determinism: ``torch.manual_seed(seed)`` before initialisation; CPU MLP
ops are deterministic for a fixed thread count in one environment. No
cross-build bit-equality is claimed (ADR-0009).
"""

from __future__ import annotations

import itertools
import math
import time
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Final, cast

import numpy as np

if TYPE_CHECKING:  # pragma: no cover - typing only
    from torch import Tensor

# PyTorch is imported unconditionally here: this module *is* the optional
# trainer. Importing it without torch installed raises ModuleNotFoundError,
# which asso.lab.train_torch translates into a friendly TorchUnavailable.
import torch
from torch import nn
from torch.nn import functional

from .dataset import ImitationDataset, flatten_samples
from .errors import TrainingError
from .numpy_net import Layer, MlpSpec
from .train import (
    TORCH_TRAINER_VERSION,
    EpochRecord,
    TrainConfig,
    TrainResult,
    environment_fingerprint,
    weights_digest,
)

_ACTIVATIONS: Final[dict[str, Any]] = {
    "relu": functional.relu,
    "tanh": torch.tanh,
    "sigmoid": torch.sigmoid,
    "leaky_relu": functional.leaky_relu,
}


class TorchMlp(nn.Module):
    """Mirror of the didactic NumPy MLP as an ``nn.Module``."""

    def __init__(self, spec: MlpSpec) -> None:
        super().__init__()
        sizes = spec.layer_sizes
        self.layers_module = nn.ModuleList(
            nn.Linear(fan_in, fan_out) for fan_in, fan_out in itertools.pairwise(sizes)
        )
        self.activation_name = spec.activation

    def forward(self, rows: Tensor) -> Tensor:
        """``[N, dim]`` candidate rows -> ``[N]`` scores (float32)."""
        hidden = rows
        last = len(self.layers_module) - 1
        for index, layer in enumerate(self.layers_module):
            out = layer(hidden)
            if index != last:
                out = _ACTIVATIONS[self.activation_name](out)
            hidden = out
        return hidden.reshape(-1)


def torch_mlp_from_layers(layers: Sequence[Layer], spec: MlpSpec) -> TorchMlp:
    """Build a :class:`TorchMlp` initialised from builder-layout weights."""
    if len(layers) != len(spec.layer_sizes) - 1:
        raise TrainingError(f"spec expects {len(spec.layer_sizes) - 1} layers, got {len(layers)}")
    module = TorchMlp(spec)
    with torch.no_grad():
        for item, (weight, bias) in zip(module.layers_module, layers, strict=True):
            linear = cast("nn.Linear", item)  # ModuleList iteration is untyped in torch
            linear.weight.copy_(torch.from_numpy(np.ascontiguousarray(weight.T)))
            linear.bias.copy_(torch.from_numpy(np.ascontiguousarray(bias)))
    return module


def layers_from_torch(module: TorchMlp) -> tuple[Layer, ...]:
    """Export the module's weights as builder-layout float32 layers."""
    layers: list[Layer] = []
    with torch.no_grad():
        for item in module.layers_module:
            linear = cast("nn.Linear", item)  # ModuleList iteration is untyped in torch
            weight = np.ascontiguousarray(linear.weight.detach().cpu().numpy().T, dtype=np.float32)
            bias = np.ascontiguousarray(linear.bias.detach().cpu().numpy(), dtype=np.float32)
            layers.append((weight, bias))
    return tuple(layers)


def _segment_cross_entropy(scores: Tensor, offsets: np.ndarray, targets: np.ndarray) -> Tensor:
    """Mean per-decision cross-entropy of the softmax over each segment."""
    losses = []
    for index in range(len(offsets) - 1):
        start, end = int(offsets[index]), int(offsets[index + 1])
        segment = scores[start:end]
        target = torch.tensor(int(targets[index]), dtype=torch.long)
        losses.append(functional.cross_entropy(segment.unsqueeze(0), target.unsqueeze(0)))
    return torch.stack(losses).mean()


def _evaluate(
    module: TorchMlp,
    rows: np.ndarray,
    offsets: np.ndarray,
    targets: np.ndarray,
) -> tuple[float, float]:
    """``(mean cross-entropy, top-1 accuracy)`` without gradients."""
    with torch.no_grad():
        scores = module.forward(torch.from_numpy(rows))
        loss = float(_segment_cross_entropy(scores, offsets, targets))
        if not math.isfinite(loss):
            raise TrainingError("non-finite evaluation loss")
        correct = 0
        for index in range(len(offsets) - 1):
            start, end = int(offsets[index]), int(offsets[index + 1])
            segment = scores[start:end]
            if int(segment.argmax()) == int(targets[index]):
                correct += 1
        accuracy = correct / (len(offsets) - 1)
    return loss, float(accuracy)


def train_torch(dataset: ImitationDataset, config: TrainConfig) -> TrainResult:
    """Train the PyTorch mirror MLP on `dataset` (CPU, float32)."""
    torch.manual_seed(config.seed)
    started = time.monotonic()
    spec = MlpSpec(hidden=config.hidden, activation=config.activation)
    module = TorchMlp(spec)
    optimizer = torch.optim.Adam(module.parameters(), lr=config.learning_rate)
    split = dataset.split(val_fraction=config.val_fraction, seed=config.split_seed)
    train_samples = split.train.samples
    val_rows, val_offsets, val_targets = flatten_samples(split.validation.samples)

    rng = np.random.Generator(np.random.PCG64(config.seed + 1_000_003))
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
            optimizer.zero_grad()
            scores = module.forward(torch.from_numpy(rows))
            loss = _segment_cross_entropy(scores, offsets, targets)
            loss.backward()  # type: ignore[no-untyped-call]  # torch ships partial stubs
            optimizer.step()
            value = loss.item()
            if not math.isfinite(value):
                raise TrainingError("non-finite training loss")
            total_loss += value * len(batch)
            total_decisions += len(batch)
        train_loss = total_loss / total_decisions
        val_loss, val_accuracy = _evaluate(module, val_rows, val_offsets, val_targets)
        epochs.append(
            EpochRecord(
                epoch=epoch,
                train_loss=train_loss,
                val_loss=val_loss,
                val_accuracy=val_accuracy,
            )
        )
    layers = layers_from_torch(module)
    elapsed = time.monotonic() - started
    return TrainResult(
        trainer="torch",
        trainer_version=TORCH_TRAINER_VERSION,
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
