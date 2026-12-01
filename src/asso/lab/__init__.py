"""ASSO lab — imitation datasets, didactic training and export (P07).

- :mod:`asso.lab.dataset` — ``asso-imitation-0.3.0``: hands played by a
  frozen baseline teacher, sampled through the real SDK path (only the
  acting seat's observation), canonical per-deal identity with a
  replay/encode **trace binding** so samples must be the claimed deal's
  play, deterministic on-disk container ``asso-dataset-0.3.0`` and
  **hand-level** train/validation splits on deal ids with zero overlap
  (CP07);
- :mod:`asso.lab.numpy_net` — the day-3/day-4 NumPy MLP with an explicit
  forward/backward pass in the ONNX builder layout, trained on the mean
  per-decision softmax cross-entropy;
- :mod:`asso.lab.numpy_train` — the plain-SGD training loop
  (``asso-numpy-train-0.2.0``);
- :func:`train_torch` — the optional PyTorch trainer
  (``asso-torch-train-0.2.0``, ``lab`` extra, lazy import);
- :mod:`asso.lab.export` — deterministic export to a validated ``.asso``
  package via the P05 builder, with provenance metadata and an honest model
  card; :func:`trusted_teaching_agent_factory` for explicitly **trusted**
  in-process play (no isolation boundary);
- :mod:`asso.lab.compare` — the development paired comparison against
  Random/Greedy/Classic, executed in the P05/P06 **isolated worker** with
  effective budgets, strict by default (descriptive numbers; P10 owns the
  official protocol);
- :mod:`asso.lab.selfplay` + :mod:`asso.lab.mixed_eval` (P09) — ASSO Zero
  self-play with partner/opponent pools and frozen checkpoints, optional
  public memory (``asso-memory@0.1.0``), and the mixed evaluation with
  held-out partners/opponents (``asso-mixed-dev-0.1.0``);
- :mod:`asso.lab.dqn` + :mod:`asso.lab.replay_buffer` (P08) — DQN over
  candidate actions (``asso-dqn-0.2.0``): per-seat transitions between turns
  of the same seat, terminal **team** reward, seeded replay buffer, target
  network, frozen baseline opponents and greedy development evaluations on
  seeds disjoint from training; :mod:`asso.lab.rl_export` exports the
  Q-network to a validated ``.asso``.

Layering: the lab sits on top of engine, protocol, SDK and runtime; nothing
imports the lab. The engine, protocol and SDK stay NumPy/torch free.
Supplied ``.asso`` files are only ever scored in the P05/P06 isolated
worker; the in-process helper is explicitly trusted-only.

Contracts: ADR-0009 (supervised), ADR-0010 (reinforcement learning),
ADR-0011 (self-play, pools, public memory, mixed evaluation).
Run ``python -m asso.lab --help`` for the CLI.
"""

from __future__ import annotations

from typing import Final

from .compare import (
    COMPARISON_VERSION,
    ExecutionFacts,
    LabComparison,
    development_comparison,
)
from .dataset import (
    DATASET_FILE_VERSION,
    DATASET_VERSION,
    MAX_SEED,
    DatasetConfig,
    DatasetHand,
    DatasetSplit,
    DecisionSample,
    ImitationDataset,
    deal_identity,
    deal_identity_for,
    generate_dataset,
    verify_hand_trace,
)
from .dqn import (
    DQN_TRAINER_VERSION,
    REWARD_VERSION,
    DqnConfig,
    DqnResult,
    EpisodeRecord,
    EvalRecord,
    SeedSummary,
    greedy_q_factory,
    seed_summary,
    train_dqn,
)
from .errors import (
    TORCH_INSTALL_HINT,
    DatasetError,
    LabError,
    TorchUnavailable,
    TrainingError,
)
from .export import (
    declared_metadata,
    export_package,
    model_card,
    trusted_teaching_agent_factory,
)
from .mixed_eval import (
    MIN_HELD_OUT,
    MIXED_VERSION,
    MixedEvaluation,
    PairResult,
    check_held_out,
    held_out_evaluation,
    mixed_evaluation,
)
from .numpy_net import ACTIVATIONS, MlpSpec, NumPyMlp, initialize_layers
from .numpy_train import train_numpy
from .replay_buffer import TRANSITION_VERSION, ReplayBuffer, Transition, seat_transitions
from .rl_export import dqn_declared_metadata, dqn_model_card, export_dqn_package
from .selfplay import (
    SELFPLAY_VERSION,
    Checkpoint,
    SelfPlayConfig,
    SelfPlayEpisode,
    SelfPlayResult,
    export_q_package,
    export_selfplay_package,
    train_selfplay,
)
from .train import (
    NUMPY_TRAINER_VERSION,
    TORCH_TRAINER_VERSION,
    EpochRecord,
    TrainConfig,
    TrainResult,
    environment_fingerprint,
    weights_digest,
)

LAB_VERSION: Final[str] = "asso-lab-0.1.0"
"""Frozen identity of the lab package (P07)."""

__all__ = [
    "ACTIVATIONS",
    "COMPARISON_VERSION",
    "DATASET_FILE_VERSION",
    "DATASET_VERSION",
    "DQN_TRAINER_VERSION",
    "LAB_VERSION",
    "MAX_SEED",
    "MIN_HELD_OUT",
    "MIXED_VERSION",
    "NUMPY_TRAINER_VERSION",
    "REWARD_VERSION",
    "SELFPLAY_VERSION",
    "TORCH_INSTALL_HINT",
    "TORCH_TRAINER_VERSION",
    "TRANSITION_VERSION",
    "Checkpoint",
    "DatasetConfig",
    "DatasetError",
    "DatasetHand",
    "DatasetSplit",
    "DecisionSample",
    "DqnConfig",
    "DqnResult",
    "EpisodeRecord",
    "EpochRecord",
    "EvalRecord",
    "ExecutionFacts",
    "ImitationDataset",
    "LabComparison",
    "LabError",
    "MixedEvaluation",
    "MlpSpec",
    "NumPyMlp",
    "PairResult",
    "ReplayBuffer",
    "SeedSummary",
    "SelfPlayConfig",
    "SelfPlayEpisode",
    "SelfPlayResult",
    "TorchUnavailable",
    "TrainConfig",
    "TrainResult",
    "TrainingError",
    "Transition",
    "check_held_out",
    "deal_identity",
    "deal_identity_for",
    "declared_metadata",
    "development_comparison",
    "dqn_declared_metadata",
    "dqn_model_card",
    "environment_fingerprint",
    "export_dqn_package",
    "export_package",
    "export_q_package",
    "export_selfplay_package",
    "generate_dataset",
    "greedy_q_factory",
    "held_out_evaluation",
    "initialize_layers",
    "mixed_evaluation",
    "model_card",
    "seat_transitions",
    "seed_summary",
    "train_dqn",
    "train_numpy",
    "train_selfplay",
    "train_torch",
    "trusted_teaching_agent_factory",
    "verify_hand_trace",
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
