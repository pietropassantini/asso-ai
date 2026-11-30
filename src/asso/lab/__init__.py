"""ASSO lab — imitation datasets, didactic training and export (P07).

- :mod:`asso.lab.dataset` — ``asso-imitation-0.1.0``: hands played by a
  frozen baseline teacher, sampled through the real SDK path (only the
  acting seat's observation), deterministic on-disk container
  ``asso-dataset-0.1.0`` and **hand-level** train/validation splits with
  zero overlap (CP07);
- :mod:`asso.lab.numpy_net` — the day-3/day-4 NumPy MLP with an explicit
  forward/backward pass in the ONNX builder layout, trained on the mean
  per-decision softmax cross-entropy;
- :mod:`asso.lab.numpy_train` — the plain-SGD training loop
  (``asso-numpy-train-0.1.0``);
- :func:`train_torch` — the optional PyTorch trainer
  (``asso-torch-train-0.1.0``, ``lab`` extra, lazy import);
- :mod:`asso.lab.export` — deterministic export to a validated ``.asso``
  package via the P05 builder, with provenance metadata and an honest model
  card; :func:`package_agent_factory` for in-process development play;
- :mod:`asso.lab.compare` — the development paired comparison against
  Random/Greedy/Classic (descriptive only, P10 owns the official protocol).

Layering: the lab sits on top of engine, protocol, SDK and runtime; nothing
imports the lab. The engine, protocol and SDK stay NumPy/torch free.

Contracts: ADR-0009. Run ``python -m asso.lab --help`` for the CLI.
"""

from __future__ import annotations

from typing import Final

from .compare import development_comparison
from .dataset import (
    DATASET_FILE_VERSION,
    DATASET_VERSION,
    DatasetConfig,
    DatasetHand,
    DatasetSplit,
    DecisionSample,
    ImitationDataset,
    generate_dataset,
)
from .errors import (
    TORCH_INSTALL_HINT,
    DatasetError,
    LabError,
    TorchUnavailable,
    TrainingError,
)
from .export import declared_metadata, export_package, model_card, package_agent_factory
from .numpy_net import ACTIVATIONS, MlpSpec, NumPyMlp, initialize_layers
from .numpy_train import train_numpy
from .train import (
    NUMPY_TRAINER_VERSION,
    TORCH_TRAINER_VERSION,
    EpochRecord,
    TrainConfig,
    TrainResult,
    weights_digest,
)

LAB_VERSION: Final[str] = "asso-lab-0.1.0"
"""Frozen identity of the lab package (P07)."""

__all__ = [
    "ACTIVATIONS",
    "DATASET_FILE_VERSION",
    "DATASET_VERSION",
    "LAB_VERSION",
    "NUMPY_TRAINER_VERSION",
    "TORCH_INSTALL_HINT",
    "TORCH_TRAINER_VERSION",
    "DatasetConfig",
    "DatasetError",
    "DatasetHand",
    "DatasetSplit",
    "DecisionSample",
    "EpochRecord",
    "ImitationDataset",
    "LabError",
    "MlpSpec",
    "NumPyMlp",
    "TorchUnavailable",
    "TrainConfig",
    "TrainResult",
    "TrainingError",
    "declared_metadata",
    "development_comparison",
    "export_package",
    "generate_dataset",
    "initialize_layers",
    "model_card",
    "package_agent_factory",
    "train_numpy",
    "train_torch",
    "weights_digest",
]


def train_torch(dataset: ImitationDataset, config: TrainConfig) -> TrainResult:
    """Train with PyTorch (lazy import of the optional ``lab`` extra).

    Raises :class:`TorchUnavailable` with the documented install command
    when PyTorch is missing; every other import error propagates unchanged.
    """
    try:
        from .torch_train import train_torch as _train_torch
    except ImportError as exc:
        missing = getattr(exc, "name", None)
        if missing == "torch" or (isinstance(missing, str) and missing.startswith("torch.")):
            raise TorchUnavailable(TORCH_INSTALL_HINT) from exc
        raise
    return _train_torch(dataset, config)
