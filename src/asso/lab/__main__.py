"""Command line runner of the lab: ``python -m asso.lab`` (P07, P08, P09).

Five reproducible subcommands covering the supervised, RL and self-play pipelines:

- ``generate`` — build an imitation dataset from a baseline teacher and
  save it in the deterministic ``asso-dataset-0.3.0`` container;
- ``train`` — hand-level split, train with the didactic NumPy network or
  the optional PyTorch trainer, export a validated ``.asso`` package and
  write the training log (metrics, versions, digests, budget);
- ``compare`` — development paired comparison of the exported model against
  a baseline (descriptive only; P10 owns the official protocol);
- ``rl`` — DQN over candidate actions against a frozen baseline (P08):
  trains, exports a validated ``.asso`` and writes the run log (curves,
  development evaluations, timings, digests);
- ``selfplay`` — ASSO Zero self-play with partner/opponent pools, frozen
  checkpoints and optional public memory (P09); exports a validated
  ``.asso`` (memory packages use ``asso-memory@0.1.0``) and the run log.

Exit codes follow the ``asso`` CLI convention: 0 success, 1 runtime
failure (lab errors, missing torch, invalid artifacts), 2 usage errors
(argparse). Every command prints a JSON summary to stdout.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from asso.runtime import AssoRuntimeError
from asso.sdk import AgentError

from .compare import development_comparison
from .dataset import DatasetConfig, ImitationDataset, generate_dataset
from .dqn import DqnConfig, train_dqn
from .errors import LabError
from .export import export_package
from .numpy_train import train_numpy
from .rl_export import export_dqn_package
from .selfplay import (
    OPPONENT_KINDS,
    PARTNER_KINDS,
    SelfPlayConfig,
    export_selfplay_package,
    train_selfplay,
)
from .train import TrainConfig

TEACHERS = ("classic", "greedy", "random")
BACKENDS = ("numpy", "torch")
ACTIVATIONS = ("relu", "tanh", "sigmoid", "leaky_relu")
OPPONENTS = ("random", "greedy", "classic")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m asso.lab",
        description="ASSO lab: datasets, supervised, RL and self-play training, export (P07-P09)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    generate = subparsers.add_parser(
        "generate", help="generate an imitation dataset from a baseline teacher"
    )
    generate.add_argument("--out", required=True, help="dataset output path")
    generate.add_argument(
        "--hands", type=int, default=200, help="number of hands (one per deal seed)"
    )
    generate.add_argument(
        "--seed", type=int, default=1000, help="first deal seed (seeds are consecutive)"
    )
    generate.add_argument("--teacher", choices=TEACHERS, default="classic", help="baseline teacher")
    generate.add_argument(
        "--teacher-seed", type=int, default=0, help="seed of a stochastic teacher"
    )

    train = subparsers.add_parser("train", help="split by hand, train and export a .asso package")
    train.add_argument("--data", required=True, help="dataset file (from generate)")
    train.add_argument(
        "--backend", choices=BACKENDS, default="numpy", help="trainer implementation"
    )
    train.add_argument("--name", default="supervised-mlp", help="model name in the .asso manifest")
    train.add_argument("--out-model", required=True, help="output .asso path")
    train.add_argument(
        "--out-log",
        default=None,
        help="training log JSON path (default: <out-model>.train.json)",
    )
    train.add_argument("--seed", type=int, default=0, help="training seed")
    train.add_argument("--epochs", type=int, default=20, help="training epochs")
    train.add_argument("--batch", type=int, default=64, help="decisions per mini-batch")
    train.add_argument("--lr", type=float, default=0.1, help="learning rate")
    train.add_argument(
        "--hidden", type=int, nargs="+", default=[64, 32], help="hidden layer widths"
    )
    train.add_argument("--activation", choices=ACTIVATIONS, default="relu")
    train.add_argument("--val-fraction", type=float, default=0.2)
    train.add_argument("--split-seed", type=int, default=0)
    train.add_argument(
        "--time-budget", type=float, default=120.0, help="soft wall-clock budget (s)"
    )

    compare = subparsers.add_parser(
        "compare", help="development paired comparison against a baseline"
    )
    compare.add_argument("--model", required=True, help="exported .asso model path")
    compare.add_argument(
        "--against", choices=OPPONENTS, default="classic", help="baseline opponent"
    )
    compare.add_argument("--seeds", type=int, default=32, help="number of development deal seeds")
    compare.add_argument("--seed-base", type=int, default=0, help="first deal seed")
    compare.add_argument("--opponent-seed", type=int, default=0)
    compare.add_argument("--name", default="model", help="model label in the comparison")
    compare.add_argument("--out", default=None, help="comparison JSON output path")
    compare.add_argument(
        "--backend",
        choices=("onnx", "numpy"),
        default="onnx",
        help="isolated worker backend (ONNX Runtime by default)",
    )
    compare.add_argument(
        "--timeout-ms",
        type=int,
        default=None,
        help="decision budget override in ms; can only tighten the effective budget",
    )
    mode = compare.add_mutually_exclusive_group()
    mode.add_argument(
        "--diagnostic",
        action="store_true",
        help=(
            "run the isolated worker in diagnostic mode (never certified); "
            "the default is strict and fails closed where containment is unavailable"
        ),
    )

    rl = subparsers.add_parser(
        "rl", help="train a DQN against a frozen baseline and export a .asso package"
    )
    rl.add_argument("--out-model", required=True, help="output .asso path")
    rl.add_argument(
        "--out-log", default=None, help="run log JSON path (default: <out-model>.rl.json)"
    )
    rl.add_argument("--name", default="dqn-mlp", help="model name in the .asso manifest")
    rl.add_argument("--seed", type=int, default=0, help="training seed")
    rl.add_argument("--episodes", type=int, default=600, help="training hands")
    rl.add_argument("--deal-seed-base", type=int, default=10_000, help="first training deal seed")
    rl.add_argument("--opponent", choices=OPPONENTS, default="classic", help="frozen opponent")
    rl.add_argument("--opponent-seed", type=int, default=0)
    rl.add_argument("--hidden", type=int, nargs="+", default=[64, 32])
    rl.add_argument("--activation", choices=ACTIVATIONS, default="relu")
    rl.add_argument("--lr", type=float, default=0.01, help="SGD learning rate")
    rl.add_argument("--gamma", type=float, default=1.0, help="discount in (0, 1]")
    rl.add_argument("--batch", type=int, default=64, help="transitions per update")
    rl.add_argument("--buffer", type=int, default=8192, help="replay capacity")
    rl.add_argument("--warmup", type=int, default=256, help="transitions before learning")
    rl.add_argument("--updates", type=int, default=8, help="updates per episode")
    rl.add_argument("--target-sync", type=int, default=50, help="updates between target syncs")
    rl.add_argument("--eps-start", type=float, default=1.0)
    rl.add_argument("--eps-end", type=float, default=0.05)
    rl.add_argument("--eps-decay", type=int, default=400, help="episodes of linear decay")
    rl.add_argument("--eval-every", type=int, default=100, help="episodes between evaluations")
    rl.add_argument("--eval-seeds", type=int, default=32, help="number of evaluation deal seeds")
    rl.add_argument("--eval-seed-base", type=int, default=500, help="first evaluation seed")
    rl.add_argument("--eval-opponent", choices=OPPONENTS, default=None)
    rl.add_argument("--time-budget", type=float, default=900.0, help="soft budget (s)")

    sp = subparsers.add_parser(
        "selfplay", help="train ASSO Zero by self-play with pools and export a .asso package"
    )
    sp.add_argument("--out-model", required=True, help="output .asso path")
    sp.add_argument(
        "--out-log", default=None, help="run log JSON path (default: <out-model>.selfplay.json)"
    )
    sp.add_argument("--name", default="asso-zero", help="model name in the .asso manifest")
    sp.add_argument("--seed", type=int, default=0, help="training seed")
    sp.add_argument("--episodes", type=int, default=600, help="training hands")
    sp.add_argument("--deal-seed-base", type=int, default=20_000)
    sp.add_argument(
        "--memory",
        choices=("on", "off"),
        default="on",
        help="public memory encoder asso-memory@0.1.0 (on) or the canonical encoder (off)",
    )
    sp.add_argument("--partners", nargs="+", choices=PARTNER_KINDS, default=None)
    sp.add_argument("--opponents", nargs="+", choices=OPPONENT_KINDS, default=None)
    sp.add_argument("--checkpoint-every", type=int, default=100)
    sp.add_argument("--pool-size", type=int, default=5)
    sp.add_argument("--hidden", type=int, nargs="+", default=[64, 32])
    sp.add_argument("--lr", type=float, default=0.01)
    sp.add_argument("--eval-every", type=int, default=200)
    sp.add_argument("--eval-seeds", type=int, default=32)
    sp.add_argument("--eval-seed-base", type=int, default=600)
    sp.add_argument("--time-budget", type=float, default=1800.0, help="soft budget (s)")

    return parser


def _cmd_selfplay(args: argparse.Namespace) -> dict[str, Any]:
    if args.eval_seeds < 1:
        raise LabError("--eval-seeds must be >= 1")
    if args.eval_seed_base < 0:
        raise LabError("--eval-seed-base must be >= 0")
    defaults = SelfPlayConfig()
    config = SelfPlayConfig(
        seed=args.seed,
        episodes=args.episodes,
        deal_seed_base=args.deal_seed_base,
        encoder=defaults.encoder if args.memory == "on" else "asso-canonical@0.1.0",
        train_partners=tuple(args.partners) if args.partners else defaults.train_partners,
        train_opponents=tuple(args.opponents) if args.opponents else defaults.train_opponents,
        checkpoint_every=args.checkpoint_every,
        pool_size=args.pool_size,
        hidden=tuple(args.hidden),
        learning_rate=args.lr,
        eval_every=args.eval_every,
        eval_seeds=tuple(range(args.eval_seed_base, args.eval_seed_base + args.eval_seeds)),
        time_budget_s=args.time_budget,
    )
    result = train_selfplay(config)
    data = export_selfplay_package(result, name=args.name)
    Path(args.out_model).write_bytes(data)
    log_path = args.out_log or f"{args.out_model}.selfplay.json"
    Path(log_path).write_text(
        json.dumps({"digest": result.digest(), **result.to_dict()}, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    final = result.evaluations[-1]
    return {
        "command": "selfplay",
        "selfplay_version": result.version,
        "encoder": config.encoder,
        "model_path": str(Path(args.out_model)),
        "model_sha256": _sha256_file(Path(args.out_model)),
        "log_path": str(Path(log_path)),
        "episodes_run": result.episodes_run,
        "updates": result.updates,
        "checkpoints": [c.episode for c in result.checkpoints],
        "initial_eval_mean_diff": result.evaluations[0].mean_diff,
        "final_eval_mean_diff": final.mean_diff,
        "eval_opponent": final.opponent,
        "stopped_early": result.stopped_early,
        "weights_sha256": result.weights_sha256,
        "run_sha256": result.digest(),
        "elapsed_s": round(result.elapsed_s, 3),
        "note": "development numbers only; no improvement is claimed (P10 owns the protocol)",
    }


def _cmd_rl(args: argparse.Namespace) -> dict[str, Any]:
    if args.eval_seeds < 1:
        raise LabError("--eval-seeds must be >= 1")
    if args.eval_seed_base < 0:
        raise LabError("--eval-seed-base must be >= 0")
    config = DqnConfig(
        seed=args.seed,
        episodes=args.episodes,
        deal_seed_base=args.deal_seed_base,
        opponent=args.opponent,
        opponent_seed=args.opponent_seed,
        hidden=tuple(args.hidden),
        activation=args.activation,
        learning_rate=args.lr,
        gamma=args.gamma,
        batch_transitions=args.batch,
        buffer_capacity=args.buffer,
        warmup_transitions=args.warmup,
        updates_per_episode=args.updates,
        target_sync_updates=args.target_sync,
        epsilon_start=args.eps_start,
        epsilon_end=args.eps_end,
        epsilon_decay_episodes=args.eps_decay,
        eval_every=args.eval_every,
        eval_seeds=tuple(range(args.eval_seed_base, args.eval_seed_base + args.eval_seeds)),
        eval_opponent=args.eval_opponent,
        time_budget_s=args.time_budget,
    )
    result = train_dqn(config)
    data = export_dqn_package(result, name=args.name)
    Path(args.out_model).write_bytes(data)
    log_path = args.out_log or f"{args.out_model}.rl.json"
    Path(log_path).write_text(
        json.dumps({"digest": result.digest(), **result.to_dict()}, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    initial, final = result.initial_evaluation, result.final_evaluation
    return {
        "command": "rl",
        "trainer_version": result.trainer_version,
        "model_path": str(Path(args.out_model)),
        "model_sha256": _sha256_file(Path(args.out_model)),
        "log_path": str(Path(log_path)),
        "episodes_run": result.episodes_run,
        "updates": result.updates,
        "initial_eval_mean_diff": None if initial is None else initial.mean_diff,
        "final_eval_mean_diff": None if final is None else final.mean_diff,
        "eval_opponent": config.effective_eval_opponent,
        "stopped_early": result.stopped_early,
        "weights_sha256": result.weights_sha256,
        "run_sha256": result.digest(),
        "elapsed_s": round(result.elapsed_s, 3),
        "note": "development numbers only; no improvement is claimed (P10 owns the protocol)",
    }


def _cmd_generate(args: argparse.Namespace) -> dict[str, Any]:
    if args.hands < 1:
        raise LabError("--hands must be >= 1")
    if args.seed < 0:
        raise LabError("--seed must be >= 0")
    if args.teacher_seed < 0:
        raise LabError("--teacher-seed must be >= 0")
    started = time.monotonic()
    config = DatasetConfig(
        seeds=tuple(range(args.seed, args.seed + args.hands)),
        teacher=args.teacher,
        teacher_seed=args.teacher_seed,
    )
    dataset = generate_dataset(config)
    dataset.save(args.out)
    summary: dict[str, Any] = {
        "command": "generate",
        "path": str(Path(args.out)),
        "dataset_version": dataset.version,
        "teacher": config.teacher,
        "teacher_seed": config.teacher_seed,
        "hands": len(dataset.hands),
        "decisions": dataset.n_decisions,
        "rows": dataset.n_rows,
        "digest": dataset.digest(),
        "elapsed_s": round(time.monotonic() - started, 3),
    }
    return summary


def _cmd_train(args: argparse.Namespace) -> dict[str, Any]:
    config = TrainConfig(
        seed=args.seed,
        epochs=args.epochs,
        batch_decisions=args.batch,
        learning_rate=args.lr,
        hidden=tuple(args.hidden),
        activation=args.activation,
        val_fraction=args.val_fraction,
        split_seed=args.split_seed,
        time_budget_s=args.time_budget,
    )
    dataset = ImitationDataset.load(args.data)
    if args.backend == "torch":
        from . import train_torch

        result = train_torch(dataset, config)
    else:
        result = train_numpy(dataset, config)
    data = export_package(result, name=args.name)
    Path(args.out_model).write_bytes(data)
    log_path = args.out_log or f"{args.out_model}.train.json"
    Path(log_path).write_text(
        json.dumps({"digest": result.digest(), **result.to_dict()}, indent=2, sort_keys=True)
        + "\n",
        encoding="utf-8",
    )
    summary: dict[str, Any] = {
        "command": "train",
        "backend": result.trainer,
        "trainer_version": result.trainer_version,
        "model_path": str(Path(args.out_model)),
        "model_sha256": _sha256_file(Path(args.out_model)),
        "log_path": str(Path(log_path)),
        "dataset_sha256": result.dataset_digest,
        "train_hands": len(result.train_hand_keys),
        "val_hands": len(result.val_hand_keys),
        "epochs_run": result.epochs_run,
        "final_train_loss": result.final_train_loss,
        "final_val_loss": result.final_val_loss,
        "val_accuracy": result.final_val_accuracy,
        "stopped_early": result.stopped_early,
        "weights_sha256": result.weights_sha256,
        "run_sha256": result.digest(),
        "elapsed_s": round(result.elapsed_s, 3),
    }
    return summary


def _cmd_compare(args: argparse.Namespace) -> dict[str, Any]:
    if args.seeds < 1:
        raise LabError("--seeds must be >= 1")
    if args.seed_base < 0:
        raise LabError("--seed-base must be >= 0")
    if args.opponent_seed < 0:
        raise LabError("--opponent-seed must be >= 0")
    if args.timeout_ms is not None and args.timeout_ms < 1:
        raise LabError("--timeout-ms must be >= 1")
    model_bytes = Path(args.model).read_bytes()
    started = time.monotonic()
    comparison = development_comparison(
        model_bytes,
        args.against,
        seeds=range(args.seed_base, args.seed_base + args.seeds),
        opponent_seed=args.opponent_seed,
        name=args.name,
        strict=not args.diagnostic,
        backend=args.backend,
        timeout_ms=args.timeout_ms,
    )
    record = comparison.to_dict()
    if args.out:
        Path(args.out).write_text(
            json.dumps(record, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    summary: dict[str, Any] = {
        "command": "compare",
        "comparison_version": record["comparison_version"],
        "model": str(Path(args.model)),
        "name_a": comparison.comparison.name_a,
        "name_b": comparison.comparison.name_b,
        "seeds": [args.seed_base, args.seed_base + args.seeds - 1],
        "hands_played": comparison.hands_played,
        "wins_a": comparison.wins_a,
        "draws": comparison.draws,
        "wins_b": comparison.wins_b,
        "mean_diff": comparison.mean_diff,
        "execution": record["execution"],
        "digest": comparison.digest(),
        "out": str(Path(args.out)) if args.out else None,
        "elapsed_s": round(time.monotonic() - started, 3),
    }
    return summary


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "generate":
            summary = _cmd_generate(args)
        elif args.command == "train":
            summary = _cmd_train(args)
        elif args.command == "compare":
            summary = _cmd_compare(args)
        elif args.command == "rl":
            summary = _cmd_rl(args)
        elif args.command == "selfplay":
            summary = _cmd_selfplay(args)
        else:  # pragma: no cover - argparse enforces the choices
            parser.error(f"unknown command {args.command!r}")
    except (LabError, AssoRuntimeError, AgentError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    json.dump(summary, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
