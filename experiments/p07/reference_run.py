"""P07 reference run: dataset + NumPy trainer + export + validation + comparison.

Reproducible artifact of CP07 evidence (see ``reports/P07-lab-supervised.md``).
Run from the repository root:

    python experiments/p07/reference_run.py [--hands 200] [--epochs 20]

Writes into ``experiments/p07/``: the dataset container, the exported
``.asso`` package(s) and ``reference-run.json`` with digests, metrics, timings
and the development paired comparisons. No strength claim is made anywhere:
the comparison numbers are descriptive (the official protocol is P10).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from asso.lab import (
    DatasetConfig,
    ImitationDataset,
    TrainConfig,
    development_comparison,
    export_package,
    generate_dataset,
    train_numpy,
    trusted_teaching_agent_factory,
)
from asso.runtime import validate_package
from asso.sdk import check_agent

HERE = Path(__file__).resolve().parent
DATASET_SEED_BASE = 1000
DEV_SEED_BASE = 100


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hands", type=int, default=200)
    parser.add_argument("--epochs", type=int, default=20)
    parser.add_argument("--hidden", type=int, nargs="+", default=[64, 32])
    parser.add_argument("--dev-deals", type=int, default=32)
    parser.add_argument("--torch-epochs", type=int, default=4)
    args = parser.parse_args()

    report: dict[str, object] = {}

    # 1. Dataset (deterministic container, hand-level split later in training)
    started = time.monotonic()
    config = DatasetConfig(
        seeds=tuple(range(DATASET_SEED_BASE, DATASET_SEED_BASE + args.hands)),
        teacher="classic",
    )
    dataset = generate_dataset(config)
    digest = dataset.digest()
    dataset_path = HERE / f"imitation-{config.teacher}-{args.hands}.assodset"
    dataset.save(dataset_path)
    first_generation_s = time.monotonic() - started

    started = time.monotonic()
    regenerated = generate_dataset(config)
    regeneration_s = time.monotonic() - started
    assert regenerated.digest() == digest, "dataset generation is not deterministic"
    loaded = ImitationDataset.load(dataset_path)
    assert loaded.digest() == digest, "dataset container round-trip is not exact"

    report["dataset"] = {
        "version": dataset.version,
        "teacher": config.teacher,
        "hands": len(dataset.hands),
        "decisions": dataset.n_decisions,
        "rows": dataset.n_rows,
        "digest": digest,
        "file": dataset_path.name,
        "file_bytes": dataset_path.stat().st_size,
        "first_generation_s": round(first_generation_s, 2),
        "regeneration_s": round(regeneration_s, 2),
    }
    print("dataset:", json.dumps(report["dataset"], indent=2, sort_keys=True))

    # 2. Training (NumPy didactic trainer) with a hand-level split
    train_config = TrainConfig(
        seed=0,
        epochs=args.epochs,
        batch_decisions=64,
        learning_rate=0.1,
        hidden=tuple(args.hidden),
        activation="relu",
        val_fraction=0.2,
        split_seed=0,
        time_budget_s=1800.0,
    )
    started = time.monotonic()
    result = train_numpy(dataset, train_config)
    training_s = time.monotonic() - started
    report["training"] = {
        "trainer": result.trainer,
        "trainer_version": result.trainer_version,
        "config": train_config.to_dict(),
        "run_sha256": result.digest(),
        "weights_sha256": result.weights_sha256,
        "dataset_sha256": result.dataset_digest,
        "train_hands": len(result.train_hand_keys),
        "val_hands": len(result.val_hand_keys),
        "split_overlap": sorted(set(result.train_hand_keys) & set(result.val_hand_keys)),
        "epochs_run": result.epochs_run,
        "stopped_early": result.stopped_early,
        "elapsed_s": round(training_s, 2),
        "first_epoch": result.epochs[0].to_dict(),
        "last_epoch": result.epochs[-1].to_dict(),
        "curve": [record.to_dict() for record in result.epochs],
    }
    print(
        "training:",
        json.dumps(
            {k: v for k, v in report["training"].items() if k != "curve"}, indent=2, sort_keys=True
        ),
    )

    # 3. Export + full runtime validation (parity, smoke play, isolation facts)
    data = export_package(result, name=f"supervised-{config.teacher}-{args.hands}")
    model_path = HERE / f"supervised-{config.teacher}-{args.hands}-numpy.asso"
    model_path.write_bytes(data)
    # Strict isolation is Linux-only (ADR-0007); run strict anyway to record
    # the platform fact, then the diagnostic mode for the parity/play evidence.
    strict_validation = validate_package(data, strict=True)
    validation = validate_package(data, strict=False)
    report["package"] = {
        "file": model_path.name,
        "bytes": len(data),
        "valid": validation.valid,
        "certified": validation.certified,
        "strict_mode": {
            "valid": strict_validation.valid,
            "certified": strict_validation.certified,
            "errors": list(strict_validation.errors),
        },
        "errors": list(validation.errors),
        "archive_sha256": validation.package["archive_sha256"],
        "model_sha256": validation.package["model"]["sha256"],
        "input_dim": validation.package["model"]["input"]["shape"][1],
        "opset": validation.package["model"]["opset"],
        "operators": validation.package["model"]["operators"],
        "parameters": validation.package["model"]["parameters"],
        "budget": validation.budget,
        "parity": validation.parity,
        "play": validation.play,
        "isolation": validation.isolation,
        "declared": validation.package["declared"],
    }
    print(
        "package:",
        json.dumps(
            {
                k: report["package"][k]
                for k in ("valid", "certified", "errors", "parity", "play", "strict_mode")
            },
            indent=2,
            sort_keys=True,
        ),
    )

    # 4. Protocol conformance of the exported model (legal play on every seat)
    conformance = check_agent(
        trusted_teaching_agent_factory(data),
        seeds=range(6),
        require_deterministic=True,
        require_stateless=True,
    )
    report["conformance"] = {
        "passed": conformance.passed,
        "hands": conformance.hands_played,
        "decisions": conformance.decisions,
        "failures": list(conformance.failures),
    }
    print("conformance:", conformance.passed, conformance.hands_played, conformance.decisions)

    # 5. Development paired comparison (descriptive only, NOT a strength claim).
    #    Review B2: the supplied .asso runs in the isolated worker; strict where
    #    certified containment exists, explicit diagnostic otherwise, and the
    #    record carries the execution facts.
    comparisons: dict[str, object] = {}
    strict = sys.platform == "linux"
    for opponent in ("random", "classic"):
        started = time.monotonic()
        comparison = development_comparison(
            data,
            opponent,
            seeds=range(DEV_SEED_BASE, DEV_SEED_BASE + args.dev_deals),
            strict=strict,
        )
        comparisons[opponent] = {
            "hands": comparison.hands_played,
            "wins": comparison.wins_a,
            "draws": comparison.draws,
            "losses": comparison.wins_b,
            "mean_diff": comparison.mean_diff,
            "execution": comparison.execution.to_dict(),
            "comparison_digest": comparison.digest(),
            "elapsed_s": round(time.monotonic() - started, 2),
        }
        print("compare:", opponent, json.dumps(comparisons[opponent], sort_keys=True))
    report["comparisons"] = comparisons

    # 6. Optional PyTorch run (the second trainer of CP07), same dataset/config
    try:
        from asso.lab import train_torch
    except Exception as exc:  # pragma: no cover - optional dependency
        report["torch"] = {"available": False, "reason": repr(exc)}
        print("torch: unavailable", repr(exc))
    else:
        torch_config = TrainConfig(
            seed=0,
            epochs=args.torch_epochs,
            batch_decisions=64,
            learning_rate=0.001,
            hidden=tuple(args.hidden),
            activation="relu",
            val_fraction=0.2,
            split_seed=0,
            time_budget_s=1800.0,
        )
        started = time.monotonic()
        torch_result = train_torch(dataset, torch_config)
        torch_training_s = time.monotonic() - started
        torch_data = export_package(
            torch_result, name=f"supervised-{config.teacher}-{args.hands}-torch"
        )
        torch_path = HERE / f"supervised-{config.teacher}-{args.hands}-torch.asso"
        torch_path.write_bytes(torch_data)
        torch_validation = validate_package(torch_data, strict=False)
        torch_conformance = check_agent(
            trusted_teaching_agent_factory(torch_data),
            seeds=range(4),
            require_deterministic=True,
            require_stateless=True,
        )
        # In-process determinism: a second identical run must reproduce the digest.
        repeat = train_torch(dataset, torch_config)
        report["torch"] = {
            "available": True,
            "trainer_version": torch_result.trainer_version,
            "config": torch_config.to_dict(),
            "run_sha256": torch_result.digest(),
            "repeat_run_sha256": repeat.digest(),
            "repeat_identical": repeat.digest() == torch_result.digest(),
            "weights_sha256": torch_result.weights_sha256,
            "epochs_run": torch_result.epochs_run,
            "elapsed_s": round(torch_training_s, 2),
            "repeat_elapsed_s": round(time.monotonic() - started - torch_training_s, 2),
            "first_epoch": torch_result.epochs[0].to_dict(),
            "last_epoch": torch_result.epochs[-1].to_dict(),
            "curve": [record.to_dict() for record in torch_result.epochs],
            "package": {
                "file": torch_path.name,
                "bytes": len(torch_data),
                "valid": torch_validation.valid,
                "certified": torch_validation.certified,
                "parity": torch_validation.parity,
                "play": torch_validation.play,
            },
            "conformance": {
                "passed": torch_conformance.passed,
                "hands": torch_conformance.hands_played,
                "decisions": torch_conformance.decisions,
                "failures": list(torch_conformance.failures),
            },
        }
        print(
            "torch:",
            json.dumps(
                {
                    k: report["torch"][k]
                    for k in (
                        "run_sha256",
                        "repeat_identical",
                        "epochs_run",
                        "last_epoch",
                        "package",
                    )
                },
                indent=2,
                sort_keys=True,
            ),
        )
    report["note"] = (
        "Descriptive development numbers only. The official statistical protocol "
        "(frozen budget, CI, permutation tests, reserved seeds, ratings) is P10; "
        "nothing here claims playing strength."
    )

    (HERE / "reference-run.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print("wrote", HERE / "reference-run.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
