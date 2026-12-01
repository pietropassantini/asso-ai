"""Didactic NumPy MLP with manual backpropagation (PRD §2 Lab, P07).

This is the day-3/day-4 network of the Academy: every step of the forward
and backward pass is readable NumPy, the layer layout is **exactly** the
``(W [in, out], b [out])`` layout of :func:`asso.runtime.builder.mlp_model`,
and the graph built from the trained weights must reproduce this network's
scores within the P05 parity tolerance (tested).

Contract shared with the builder graph:

- dense layers ``z = a @ W + b`` (``W`` is ``[in, out]``, no transposition);
- the activation is applied **between** layers only; the last layer is
  linear and has exactly one output unit (scores are per-candidate scalars);
- everything is float32, which is also the ``.asso`` graph precision.

Imitation objective: each *decision* is a batch of ``n`` candidate rows with
a target index; the loss is the mean cross-entropy of the softmax over each
decision's rows (``-log softmax(scores)[target]``), so maximising it ranks
the teacher's move above the other legal moves. The gradient of that loss
with respect to the scores is the classic ``(softmax - one-hot) / n``.

Gradient verification (day-4 checkpoint) is done numerically by the test
suite with central finite differences in float32 (documented tolerances);
the arithmetic here is deliberately plain so learners can read every op.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Callable, Sequence
from typing import Final, Literal

import numpy as np
import numpy.typing as npt

from asso.sdk.encoder import FEATURE_DIM

from .errors import TrainingError

Activation = Literal["relu", "tanh", "sigmoid", "leaky_relu"]
"""Activations understood by the lab, the ONNX builder and both backends."""

ACTIVATIONS: Final[tuple[Activation, ...]] = ("relu", "tanh", "sigmoid", "leaky_relu")

LEAKY_ALPHA: Final[float] = 0.01
"""Leaky-ReLU slope; matches the ONNX ``LeakyRelu`` default alpha."""

MAX_HIDDEN: Final[int] = 4096
MAX_LAYERS: Final[int] = 8

Layer = tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]
"""One dense layer ``(W [in, out], b [out])`` in float32 — the builder layout."""

Array = npt.NDArray[np.float32]
IndexArray = npt.NDArray[np.int64]


def _sigmoid(z: Array) -> Array:
    with np.errstate(over="ignore"):
        return (np.float32(1.0) / (np.float32(1.0) + np.exp(-z))).astype(np.float32)


def _activate(kind: str, z: Array) -> Array:
    if kind == "relu":
        return np.maximum(z, np.float32(0.0))
    if kind == "tanh":
        return np.tanh(z).astype(np.float32)
    if kind == "sigmoid":
        return _sigmoid(z)
    if kind == "leaky_relu":
        return np.where(z >= 0, z, z * np.float32(LEAKY_ALPHA)).astype(np.float32)
    raise TrainingError(f"unknown activation {kind!r}")  # pragma: no cover - validated earlier


def _activate_grad(kind: str, z: Array, a: Array) -> Array:
    """``d a / d z`` elementwise, given the pre-activation ``z`` and output ``a``."""
    if kind == "relu":
        return np.where(z > 0, np.float32(1.0), np.float32(0.0))
    if kind == "tanh":
        return (np.float32(1.0) - a * a).astype(np.float32)
    if kind == "sigmoid":
        return (a * (np.float32(1.0) - a)).astype(np.float32)
    if kind == "leaky_relu":
        return np.where(z >= 0, np.float32(1.0), np.float32(LEAKY_ALPHA))
    raise TrainingError(f"unknown activation {kind!r}")  # pragma: no cover - validated earlier


class MlpSpec:
    """Architecture description: input dim, hidden sizes, activation."""

    __slots__ = ("_activation", "_hidden", "_input_dim")

    def __init__(
        self,
        hidden: Sequence[int] = (64, 32),
        *,
        activation: Activation = "relu",
        input_dim: int = FEATURE_DIM,
    ) -> None:
        hidden_tuple = tuple(hidden)
        if not hidden_tuple or len(hidden_tuple) > MAX_LAYERS:
            raise TrainingError(f"hidden must hold 1..{MAX_LAYERS} sizes, got {hidden_tuple!r}")
        for width in hidden_tuple:
            if (
                not isinstance(width, int)
                or isinstance(width, bool)
                or not 1 <= width <= MAX_HIDDEN
            ):
                raise TrainingError(f"hidden widths must be 1..{MAX_HIDDEN} ints, got {width!r}")
        if activation not in ACTIVATIONS:
            raise TrainingError(f"activation must be one of {ACTIVATIONS}, got {activation!r}")
        if not isinstance(input_dim, int) or isinstance(input_dim, bool) or input_dim < 1:
            raise TrainingError(f"input_dim must be a positive int, got {input_dim!r}")
        self._hidden = hidden_tuple
        self._activation = activation
        self._input_dim = input_dim

    @property
    def hidden(self) -> tuple[int, ...]:
        return self._hidden

    @property
    def activation(self) -> Activation:
        return self._activation

    @property
    def input_dim(self) -> int:
        return self._input_dim

    @property
    def layer_sizes(self) -> tuple[int, ...]:
        """Widths of every layer, input included, ending with the single score unit."""
        return (self._input_dim, *self._hidden, 1)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, MlpSpec):
            return NotImplemented
        return (
            self._hidden == other._hidden
            and self._activation == other._activation
            and self._input_dim == other._input_dim
        )

    def __hash__(self) -> int:
        return hash((self._hidden, self._activation, self._input_dim))

    def __repr__(self) -> str:
        return (
            f"MlpSpec(hidden={self._hidden!r}, activation={self._activation!r}, "
            f"input_dim={self._input_dim})"
        )


def initialize_layers(spec: MlpSpec, *, seed: int) -> tuple[Layer, ...]:
    """Seeded initial weights (``numpy.random.Generator(PCG64(seed))``).

    Hidden layers use He initialisation (``std = sqrt(2 / fan_in)``) for the
    ReLU family and Glorot-style ``sqrt(1 / fan_in)`` otherwise; the final
    linear layer always uses ``sqrt(1 / fan_in)`` (softmax output scale);
    biases start at zero. The stream is the platform-independent PCG64
    generator, so the same seed initialises the same weights everywhere.
    """
    if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
        raise TrainingError(f"seed must be a non-negative int, got {seed!r}")
    rng = np.random.Generator(np.random.PCG64(seed))
    relu_family = spec.activation in ("relu", "leaky_relu")
    layers: list[Layer] = []
    sizes = spec.layer_sizes
    for index, (fan_in, fan_out) in enumerate(itertools.pairwise(sizes)):
        last = index == len(sizes) - 2
        scale = math.sqrt(1.0 / fan_in) if last or not relu_family else math.sqrt(2.0 / fan_in)
        weight = (rng.standard_normal((fan_in, fan_out)) * scale).astype(np.float32)
        bias = np.zeros((fan_out,), dtype=np.float32)
        layers.append((weight, bias))
    return tuple(layers)


class NumPyMlp:
    """A dense MLP scorer with an explicit, auditable forward/backward pass."""

    def __init__(self, layers: Sequence[Layer], spec: MlpSpec) -> None:
        expected = spec.layer_sizes
        if len(layers) != len(expected) - 1:
            raise TrainingError(f"spec expects {len(expected) - 1} layers, got {len(layers)}")
        prepared: list[Layer] = []
        for index, (weight, bias) in enumerate(layers):
            w = np.ascontiguousarray(np.asarray(weight), dtype=np.float32)
            b = np.ascontiguousarray(np.asarray(bias), dtype=np.float32)
            fan_in, fan_out = expected[index], expected[index + 1]
            if w.ndim != 2 or w.shape != (fan_in, fan_out):
                raise TrainingError(
                    f"layer {index}: W must have shape ({fan_in}, {fan_out}), got {w.shape}"
                )
            if b.shape != (fan_out,):
                raise TrainingError(f"layer {index}: b must have shape ({fan_out},), got {b.shape}")
            prepared.append((w, b))
        self._layers: list[Layer] = prepared
        self._spec = spec

    @classmethod
    def initialize(cls, spec: MlpSpec, *, seed: int) -> NumPyMlp:
        return cls(initialize_layers(spec, seed=seed), spec)

    @property
    def spec(self) -> MlpSpec:
        return self._spec

    def layers(self) -> tuple[Layer, ...]:
        """A **detached copy** of the weights in builder layout (float32).

        Review N2: this returns real copies, not aliases of the live
        parameters, so a caller cannot mutate the network through a
        supposedly read-only snapshot (or observe later updates through it).
        """
        return tuple((w.copy(), b.copy()) for w, b in self._layers)

    def forward(self, rows: Array) -> Array:
        """Scores ``[N]`` for candidate rows ``[N, dim]`` (no cache)."""
        return self._forward(rows)[0]

    def _forward(self, rows: Array) -> tuple[Array, list[Array], list[Array]]:
        """Forward pass returning ``(scores, activations, pre_activations)``."""
        a = np.ascontiguousarray(np.asarray(rows), dtype=np.float32)
        if a.ndim != 2 or a.shape[1] != self._spec.input_dim:
            raise TrainingError(f"rows must have shape [N, {self._spec.input_dim}], got {a.shape}")
        activations: list[Array] = [a]
        pre: list[Array] = []
        for index, (weight, bias) in enumerate(self._layers):
            z = a @ weight + bias
            pre.append(z)
            if index < len(self._layers) - 1:
                z = _activate(self._spec.activation, z)
            a = z
            activations.append(a)
        scores = activations[-1].reshape(-1)
        if not np.all(np.isfinite(scores)):
            raise TrainingError("forward pass produced non-finite scores")
        return scores, activations, pre

    def loss_and_grad(
        self,
        rows: Array,
        offsets: IndexArray,
        targets: IndexArray,
    ) -> tuple[float, tuple[Layer, ...]]:
        """Mean per-decision cross-entropy and its gradients for one batch.

        ``offsets``/``targets`` follow :func:`asso.lab.dataset.flatten_samples`.
        """
        scores, activations, pre = self._forward(rows)
        probs = segment_softmax(scores, offsets)
        n_decisions = int(len(offsets) - 1)
        if n_decisions < 1:
            raise TrainingError("a training batch needs at least one decision")
        if targets.shape[0] != n_decisions:
            raise TrainingError(
                f"targets must hold one index per decision ({n_decisions}), got {targets.shape[0]}"
            )
        picks = offsets[:-1] + targets
        log_probs = np.log(probs[picks].astype(np.float64))
        loss = float(-log_probs.mean())
        if not math.isfinite(loss):
            raise TrainingError("non-finite loss (softmax underflow): reduce the learning rate")
        d_scores = probs.copy()
        d_scores[picks] -= np.float32(1.0)
        d_scores /= np.float32(n_decisions)
        grads = self._backward(activations, pre, d_scores.reshape(-1, 1))
        return loss, grads

    def loss_and_grad_from_scores(
        self,
        rows: Array,
        score_loss: Callable[[Array], tuple[float, Array]],
    ) -> tuple[float, tuple[Layer, ...]]:
        """Generic backprop: forward `rows`, let `score_loss` judge the scores.

        ``score_loss(scores [N]) -> (loss, d_loss/d_scores [N])``; the result
        is ``(loss, per-layer gradients)``. This is the same explicit backward
        pass as :meth:`loss_and_grad`, exposed for objectives that are not the
        imitation cross-entropy (P08: the DQN temporal-difference loss).
        """
        scores, activations, pre = self._forward(rows)
        loss, d_scores = score_loss(scores)
        if not math.isfinite(loss):
            raise TrainingError("non-finite loss: reduce the learning rate")
        d = np.ascontiguousarray(np.asarray(d_scores), dtype=np.float32).reshape(-1)
        if d.shape != scores.shape:
            raise TrainingError(
                f"score gradient must have shape {scores.shape}, got {np.asarray(d_scores).shape}"
            )
        if not np.all(np.isfinite(d)):
            raise TrainingError("non-finite score gradient")
        return loss, self._backward(activations, pre, d.reshape(-1, 1))

    def _backward(
        self, activations: list[Array], pre: list[Array], d_out: Array
    ) -> tuple[Layer, ...]:
        """Backpropagate ``d_out`` (gradient w.r.t. the ``[N, 1]`` scores)."""
        delta = np.ascontiguousarray(np.asarray(d_out), dtype=np.float32)
        grads: list[Layer] = []
        for index in range(len(self._layers) - 1, -1, -1):
            weight = self._layers[index][0]
            a_prev = activations[index]
            if index < len(self._layers) - 1:
                delta = delta * _activate_grad(
                    self._spec.activation, pre[index], activations[index + 1]
                )
            d_weight = a_prev.T @ delta
            d_bias = delta.sum(axis=0)
            grads.append((d_weight, d_bias))
            delta = delta @ weight.T
        grads.reverse()
        return tuple(grads)

    def apply_gradients(self, grads: Sequence[Layer], learning_rate: float) -> None:
        """Plain SGD update: ``w -= lr * dW`` (in place)."""
        if not isinstance(learning_rate, int | float) or not math.isfinite(learning_rate):
            raise TrainingError(f"learning_rate must be finite, got {learning_rate!r}")
        if learning_rate <= 0:
            raise TrainingError(f"learning_rate must be positive, got {learning_rate!r}")
        if len(grads) != len(self._layers):
            raise TrainingError(f"expected {len(self._layers)} gradient layers, got {len(grads)}")
        rate = np.float32(learning_rate)
        for (weight, bias), (d_weight, d_bias) in zip(self._layers, grads, strict=True):
            if d_weight.shape != weight.shape or d_bias.shape != bias.shape:
                raise TrainingError("gradient shapes do not match the layer shapes")
            weight -= rate * d_weight
            bias -= rate * d_bias


def segment_softmax(scores: Array, offsets: IndexArray) -> Array:
    """Row-wise softmax within each decision segment (max-subtracted, stable)."""
    values = np.asarray(scores).reshape(-1)
    n = int(len(offsets) - 1)
    if n < 1 or int(offsets[0]) != 0 or int(offsets[-1]) != values.shape[0]:
        raise TrainingError("offsets must start at 0 and cover every score")
    probs = np.empty_like(values)
    for index in range(n):
        start, end = int(offsets[index]), int(offsets[index + 1])
        if end <= start:
            raise TrainingError("every decision needs at least one candidate row")
        segment = values[start:end]
        shifted = segment - segment.max()
        exp = np.exp(shifted)
        probs[start:end] = (exp / exp.sum()).astype(np.float32)
    return probs


def cross_entropy(scores: Array, offsets: IndexArray, targets: IndexArray) -> float:
    """Mean per-decision cross-entropy (no gradients)."""
    probs = segment_softmax(scores, offsets)
    picks = offsets[:-1] + targets
    loss = float(-np.log(probs[picks].astype(np.float64)).mean())
    if not math.isfinite(loss):
        raise TrainingError("non-finite evaluation loss")
    return loss


def segment_argmax_matches(
    scores: Array, offsets: IndexArray, targets: IndexArray
) -> npt.NDArray[np.bool_]:
    """Per decision: does the first maximal score sit at the target index?

    The tie-break mirrors the runtime selection contract (first candidate in
    canonical order among the maxima — :func:`asso.runtime.select_index`).
    """
    values = np.asarray(scores).reshape(-1)
    n = int(len(offsets) - 1)
    matches = np.zeros((n,), dtype=np.bool_)
    for index in range(n):
        start, end = int(offsets[index]), int(offsets[index + 1])
        segment = values[start:end]
        best = int(np.flatnonzero(segment == segment.max())[0])
        matches[index] = best == int(targets[index])
    return matches


def evaluate(
    net: NumPyMlp, rows: Array, offsets: IndexArray, targets: IndexArray
) -> tuple[float, float]:
    """``(mean cross-entropy, top-1 accuracy)`` of a network on flattened samples."""
    scores = net.forward(rows)
    loss = cross_entropy(scores, offsets, targets)
    accuracy = float(segment_argmax_matches(scores, offsets, targets).mean())
    return loss, accuracy
