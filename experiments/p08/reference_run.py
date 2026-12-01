"""P08 reference run: DQN on 3 training seeds + repeat, export, validation, comparisons.

Reproducible artifact of the CP08 evidence (see ``reports/P08-rl.md``). Run
from the repository root:

    python experiments/p08/reference_run.py [--episodes 600] [--seeds 0 1 2]

Steps (all CPU, sequential so the timings are not inflated by parallelism):

1. train the default :class:`asso.lab.DqnConfig` (frozen Classic opponent)
   once per training seed, recording curves, evaluations and timings;
2. **repeat** the first seed and require an identical run digest and weights
   (CP08 "training riproducibile su CPU");
3. export every run to ``.asso``, validate it with the P05 runtime (strict
   is Linux-only, so strict is recorded and the diagnostic report carries
   parity/play) and check protocol conformance (legal play on every seat);
4. contained development comparison (isolated worker; strict on Linux,
   explicit diagnostic elsewhere) of every model against the frozen
   Random, Greedy and Classic baselines on development seeds disjoint from
   training and from the in-training evaluation;
5. descriptive paired comparison of the seed-0 DQN against the P07
   supervised model (both packages are built by this repository, so the
   trusted in-process helper is used and labelled as such).

Writes ``experiments/p08/reference-run.json`` and the exported packages. No
strength or improvement claim is made: every number is a descriptive
development measurement; the official protocol is P10.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

from asso.lab import (
    DqnConfig,
    development_comparison,
    export_dqn_package,
    seed_summary,
    train_dqn,
    trusted_teaching_agent_factory,
)
from asso.runtime import validate_package
from asso.sdk import check_agent, compare_paired

HERE = Path(__file__).resolve().parent
P07_MODEL = HERE.parent / "p07" / "supervised-classic-200-numpy.asso"
DEV_SEED_BASE = 200  # disjoint from training deals (10_000..) and eval seeds (500..531)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episodes", type=int, default=600)
    parser.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2])
    parser.add_argument("--dev-deals", type=int, default=32)
    args = parser.parse_args()

    base = dataclasses.replace(DqnConfig(), episodes=args.episodes)
    strict = sys.platform == "linux"
    report: dict[str, Any] = {
        "config": base.to_dict(),
        "platform_strict_isolation": strict,
        "runs": {},
    }

    results = []
    for seed in args.seeds:
        config = dataclasses.replace(base, seed=seed)
        result = train_dqn(config)
        results.append(result)
        data = export_dqn_package(result, name=f"dqn-classic-seed{seed}")
        model_path = HERE / f"dqn-classic-seed{seed}.asso"
        model_path.write_bytes(data)
        (HERE / f"dqn-classic-seed{seed}.rl.json").write_text(
            json.dumps({"digest": result.digest(), **result.to_dict()}, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        strict_validation = validate_package(data, strict=True)
        validation = validate_package(data, strict=False)
        conformance = check_agent(
            trusted_teaching_agent_factory(data),
            seeds=range(4),
            require_deterministic=True,
            require_stateless=True,
        )
        comparisons: dict[str, Any] = {}
        for opponent in ("random", "greedy", "classic"):
            started = time.monotonic()
            comparison = development_comparison(
                data,
                opponent,
                seeds=range(DEV_SEED_BASE, DEV_SEED_BASE + args.dev_deals),
                strict=strict,
                name=f"dqn-seed{seed}",
            )
            comparisons[opponent] = {
                "hands": comparison.hands_played,
                "wins": comparison.wins_a,
                "draws": comparison.draws,
                "losses": comparison.wins_b,
                "mean_diff": comparison.mean_diff,
                "digest": comparison.digest(),
                "execution": comparison.execution.to_dict(),
                "elapsed_s": round(time.monotonic() - started, 2),
            }
        report["runs"][str(seed)] = {
            "run_sha256": result.digest(),
            "weights_sha256": result.weights_sha256,
            "package_file": model_path.name,
            "package_sha256": _sha256(data),
            "episodes_run": result.episodes_run,
            "updates": result.updates,
            "target_syncs": result.target_syncs,
            "transitions_added": result.transitions_added,
            "stopped_early": result.stopped_early,
            "elapsed_s": round(result.elapsed_s, 2),
            "timings": {k: round(v, 2) for k, v in result.timings},
            "environment": dict(result.environment),
            "evaluations": [record.to_dict() for record in result.evaluations],
            "mean_reward_last_100": sum(r.team_reward for r in result.episodes[-100:])
            / max(1, len(result.episodes[-100:])),
            "mean_loss_last_100": sum(
                r.mean_loss for r in result.episodes[-100:] if r.mean_loss is not None
            )
            / max(1, sum(1 for r in result.episodes[-100:] if r.mean_loss is not None)),
            "validation": {
                "valid": validation.valid,
                "certified": validation.certified,
                "errors": list(validation.errors),
                "parity": validation.parity,
                "play": validation.play,
                "strict_mode": {
                    "valid": strict_validation.valid,
                    "certified": strict_validation.certified,
                    "errors": list(strict_validation.errors),
                },
            },
            "conformance": {
                "passed": conformance.passed,
                "hands": conformance.hands_played,
                "decisions": conformance.decisions,
                "failures": list(conformance.failures),
            },
            "development_comparisons": comparisons,
        }
        print(
            f"seed {seed}: {result.elapsed_s:.1f}s "
            f"evals={[(e.episode, round(e.mean_diff, 3)) for e in result.evaluations]} "
            f"dev={ {k: round(v['mean_diff'], 3) for k, v in comparisons.items()} }",
            flush=True,
        )

    # Reproducibility: repeat the first seed and require identical numbers.
    first = results[0]
    started = time.monotonic()
    repeat = train_dqn(first.config)
    report["repeat"] = {
        "seed": first.config.seed,
        "run_sha256": repeat.digest(),
        "weights_sha256": repeat.weights_sha256,
        "identical_run_digest": repeat.digest() == first.digest(),
        "identical_weights": repeat.weights_sha256 == first.weights_sha256,
        "elapsed_s": round(time.monotonic() - started, 2),
    }
    assert repeat.digest() == first.digest(), "DQN training is not reproducible"
    print("repeat:", report["repeat"], flush=True)

    report["seed_summary"] = seed_summary(results).to_dict()

    # Descriptive comparison with the previous (P07 supervised) model.
    if P07_MODEL.is_file():
        dqn_data = (HERE / f"dqn-classic-seed{first.config.seed}.asso").read_bytes()
        supervised = P07_MODEL.read_bytes()
        paired = compare_paired(
            trusted_teaching_agent_factory(dqn_data),
            trusted_teaching_agent_factory(supervised),
            seeds=range(DEV_SEED_BASE, DEV_SEED_BASE + args.dev_deals),
            name_a=f"dqn-seed{first.config.seed}",
            name_b="supervised-p07",
        )
        report["vs_supervised_p07"] = {
            "execution": "trusted in-process (both packages built by this repository)",
            "supervised_sha256": _sha256(supervised),
            "hands": paired.hands_played,
            "wins": paired.wins_a,
            "draws": paired.draws,
            "losses": paired.wins_b,
            "mean_diff": paired.mean_diff,
            "digest": paired.digest(),
        }
        print("vs P07:", report["vs_supervised_p07"], flush=True)

    report["note"] = (
        "Descriptive development numbers only. No playing strength or improvement is "
        "claimed; the official statistical protocol (frozen budget, CIs, reserved seeds) "
        "is P10."
    )
    (HERE / "reference-run.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print("seed summary:", report["seed_summary"], flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
