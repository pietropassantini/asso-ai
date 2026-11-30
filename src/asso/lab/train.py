"""Shared training configuration and run records (PRD §4 P07, ADR-0009).

Both trainers (didactic NumPy, optional PyTorch) consume a
:class:`TrainConfig` and produce a :class:`TrainResult` with the same
contract, so the export path, the model card and the reports are identical
for either backend.

Reproducibility boundary (ADR-0009): a run is *fully determined* by
``(dataset digest, config)`` on a given environment (NumPy/BLAS version and
thread layout, or PyTorch CPU build). The :meth:`TrainResult.digest` pins
exactly that reproducible content — versions, config, split, per-epoch
losses/accuracies and the weights digest — and deliberately **excludes**
wall-clock timing and the timing-driven ``stopped_early`` flag. The
observed digests are recorded in ``reports/P07-lab-supervised.md``.

Budget (PRD §2 Lab "budget" logging, §7 "Tempi CPU"): every run declares a
soft ``time_budget_s``; the loop checks it between epochs and stops early
with ``stopped_early=True``, recording the elapsed time.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Final

import numpy as np

from .errors import TrainingError
from .numpy_net import ACTIVATIONS, MAX_HIDDEN, MAX_LAYERS, Activation, Layer

NUMPY_TRAINER_VERSION: Final[str] = "asso-numpy-train-0.1.0"
"""Frozen identity of the didactic NumPy trainer contract."""

TORCH_TRAINER_VERSION: Final[str] = "asso-torch-train-0.1.0"
"""Frozen identity of the PyTorch trainer contract."""

TRAINER_NAMES: Final[tuple[str, ...]] = ("numpy", "torch")

_TIMING_KEYS: Final[frozenset[str]] = frozenset({"elapsed_s", "stopped_early"})


@dataclass(frozen=True, slots=True)
class TrainConfig:
    """Full configuration of one supervised training run.

    ``val_fraction``/``split_seed`` cut the *hand-level* split inside the
    trainer (CP07: zero overlap), ``seed`` seeds the weight initialisation
    and the epoch shuffles, and ``time_budget_s`` is the soft wall-clock
    budget checked between epochs.
    """

    seed: int = 0
    epochs: int = 20
    batch_decisions: int = 64
    learning_rate: float = 0.1
    hidden: tuple[int, ...] = (64, 32)
    activation: Activation = "relu"
    val_fraction: float = 0.2
    split_seed: int = 0
    time_budget_s: float = 120.0

    def __post_init__(self) -> None:
        if not isinstance(self.seed, int) or isinstance(self.seed, bool) or self.seed < 0:
            raise TrainingError(f"seed must be a non-negative int, got {self.seed!r}")
        if not isinstance(self.epochs, int) or isinstance(self.epochs, bool) or self.epochs < 1:
            raise TrainingError(f"epochs must be >= 1, got {self.epochs!r}")
        if (
            not isinstance(self.batch_decisions, int)
            or isinstance(self.batch_decisions, bool)
            or self.batch_decisions < 1
        ):
            raise TrainingError(f"batch_decisions must be >= 1, got {self.batch_decisions!r}")
        if (
            not isinstance(self.learning_rate, int | float)
            or isinstance(self.learning_rate, bool)
            or not math.isfinite(self.learning_rate)
            or self.learning_rate <= 0
        ):
            raise TrainingError(
                f"learning_rate must be a positive finite number, got {self.learning_rate!r}"
            )
        if not isinstance(self.hidden, tuple) or not self.hidden or len(self.hidden) > MAX_LAYERS:
            raise TrainingError(f"hidden must hold 1..{MAX_LAYERS} widths, got {self.hidden!r}")
        for width in self.hidden:
            if (
                not isinstance(width, int)
                or isinstance(width, bool)
                or not 1 <= width <= MAX_HIDDEN
            ):
                raise TrainingError(f"hidden widths must be 1..{MAX_HIDDEN} ints, got {width!r}")
        if self.activation not in ACTIVATIONS:
            raise TrainingError(f"activation must be one of {ACTIVATIONS}, got {self.activation!r}")
        if (
            not isinstance(self.val_fraction, int | float)
            or isinstance(self.val_fraction, bool)
            or not math.isfinite(self.val_fraction)
            or not 0.0 < float(self.val_fraction) < 1.0
        ):
            raise TrainingError(f"val_fraction must be in (0, 1), got {self.val_fraction!r}")
        if (
            not isinstance(self.split_seed, int)
            or isinstance(self.split_seed, bool)
            or self.split_seed < 0
        ):
            raise TrainingError(f"split_seed must be a non-negative int, got {self.split_seed!r}")
        if (
            not isinstance(self.time_budget_s, int | float)
            or isinstance(self.time_budget_s, bool)
            or not math.isfinite(self.time_budget_s)
            or self.time_budget_s <= 0
        ):
            raise TrainingError(
                f"time_budget_s must be a positive finite number, got {self.time_budget_s!r}"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "seed": self.seed,
            "epochs": self.epochs,
            "batch_decisions": self.batch_decisions,
            "learning_rate": float(self.learning_rate),
            "hidden": list(self.hidden),
            "activation": self.activation,
            "val_fraction": float(self.val_fraction),
            "split_seed": self.split_seed,
            "time_budget_s": float(self.time_budget_s),
        }


@dataclass(frozen=True, slots=True)
class EpochRecord:
    """One training epoch: losses and validation accuracy."""

    epoch: int
    train_loss: float
    val_loss: float
    val_accuracy: float

    def __post_init__(self) -> None:
        if not isinstance(self.epoch, int) or isinstance(self.epoch, bool) or self.epoch < 1:
            raise TrainingError(f"epoch must be >= 1, got {self.epoch!r}")
        for name in ("train_loss", "val_loss"):
            value = getattr(self, name)
            if not isinstance(value, int | float) or not math.isfinite(value):
                raise TrainingError(f"{name} must be finite, got {value!r}")
        if not isinstance(self.val_accuracy, int | float) or not math.isfinite(self.val_accuracy):
            raise TrainingError(f"val_accuracy must be finite, got {self.val_accuracy!r}")
        if not 0.0 <= float(self.val_accuracy) <= 1.0:
            raise TrainingError(f"val_accuracy must be in [0, 1], got {self.val_accuracy!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "epoch": self.epoch,
            "train_loss": float(self.train_loss),
            "val_loss": float(self.val_loss),
            "val_accuracy": float(self.val_accuracy),
        }


def weights_digest(layers: Sequence[Layer]) -> str:
    """SHA-256 over the contiguous float32 bytes of every ``W``/``b``."""
    digest = hashlib.sha256()
    for weight, bias in layers:
        digest.update(np.ascontiguousarray(weight, dtype=np.float32).tobytes())
        digest.update(np.ascontiguousarray(bias, dtype=np.float32).tobytes())
    return digest.hexdigest()


@dataclass(frozen=True, slots=True, eq=False)
class TrainResult:
    """A finished training run: metrics, final weights and provenance.

    ``layers`` holds the final weights in the builder layout (float32); the
    arrays must be treated as read-only. Identity is content-based via
    :meth:`digest`; ``==`` stays identity (arrays).
    """

    trainer: str
    trainer_version: str
    config: TrainConfig
    dataset_digest: str
    train_hand_keys: tuple[str, ...]
    val_hand_keys: tuple[str, ...]
    epochs: tuple[EpochRecord, ...]
    stopped_early: bool
    elapsed_s: float
    layers: tuple[Layer, ...] = field(repr=False)
    weights_sha256: str

    def __post_init__(self) -> None:
        if self.trainer not in TRAINER_NAMES:
            raise TrainingError(f"trainer must be one of {TRAINER_NAMES}, got {self.trainer!r}")
        if not isinstance(self.trainer_version, str) or not self.trainer_version:
            raise TrainingError("trainer_version must be a non-empty string")
        if not isinstance(self.config, TrainConfig):
            raise TrainingError("config must be a TrainConfig")
        if not isinstance(self.dataset_digest, str) or len(self.dataset_digest) != 64:
            raise TrainingError("dataset_digest must be a 64-char hex digest")
        for name in ("train_hand_keys", "val_hand_keys"):
            keys = getattr(self, name)
            if not isinstance(keys, tuple) or not keys:
                raise TrainingError(f"{name} must be a non-empty tuple of hand keys")
        if not isinstance(self.epochs, tuple):
            raise TrainingError("epochs must be a tuple of EpochRecord")
        if not isinstance(self.elapsed_s, int | float) or not math.isfinite(self.elapsed_s):
            raise TrainingError(f"elapsed_s must be finite, got {self.elapsed_s!r}")
        if self.elapsed_s < 0:
            raise TrainingError("elapsed_s must be >= 0")
        if not isinstance(self.stopped_early, bool):
            raise TrainingError("stopped_early must be a bool")
        expected_layers = len(self.config.hidden) + 1
        if not isinstance(self.layers, tuple) or len(self.layers) != expected_layers:
            raise TrainingError(
                f"hidden {self.config.hidden!r} expects {expected_layers} weight layers, "
                f"got {len(self.layers)}"
            )
        if weights_digest(self.layers) != self.weights_sha256:
            raise TrainingError("weights_sha256 does not match the stored layers")

    @property
    def epochs_run(self) -> int:
        return len(self.epochs)

    @property
    def final_train_loss(self) -> float | None:
        return self.epochs[-1].train_loss if self.epochs else None

    @property
    def final_val_loss(self) -> float | None:
        return self.epochs[-1].val_loss if self.epochs else None

    @property
    def final_val_accuracy(self) -> float | None:
        return self.epochs[-1].val_accuracy if self.epochs else None

    def to_dict(self) -> dict[str, Any]:
        """Serializable record (no weight arrays; the digest pins them)."""
        return {
            "trainer": self.trainer,
            "trainer_version": self.trainer_version,
            "config": self.config.to_dict(),
            "dataset_sha256": self.dataset_digest,
            "split": {
                "val_fraction": float(self.config.val_fraction),
                "split_seed": self.config.split_seed,
                "train_hands": len(self.train_hand_keys),
                "val_hands": len(self.val_hand_keys),
                "train_hand_keys": list(self.train_hand_keys),
                "val_hand_keys": list(self.val_hand_keys),
            },
            "epochs": [record.to_dict() for record in self.epochs],
            "stopped_early": self.stopped_early,
            "elapsed_s": float(self.elapsed_s),
            "weights_sha256": self.weights_sha256,
        }

    def digest(self) -> str:
        """SHA-256 of the canonical JSON of the reproducible content.

        Excludes wall-clock fields (``elapsed_s``, ``stopped_early``): they
        depend on the machine, not on the run's identity (ADR-0009).
        """
        payload = {k: v for k, v in self.to_dict().items() if k not in _TIMING_KEYS}
        text = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()
