"""P09 reference run: ASSO Zero self-play, history ablation, mixed held-out evaluation.

Reproducible artifact of the CP09 evidence (see ``reports/P09-selfplay.md``).
Run from the repository root, one process per ablation arm (they are
independent and may run in parallel), then the summary:

    python experiments/p09/reference_run.py arm --encoder memory
    python experiments/p09/reference_run.py arm --encoder canonical
    python experiments/p09/reference_run.py summary

``arm`` trains the default :class:`asso.lab.SelfPlayConfig` with the given
encoder on training seeds 0, 1, 2 (memory arm: plus a repeat of seed 0),
exports each learner, validates it with the runtime, checks conformance,
runs one **contained** comparison vs Classic (isolated worker, strict on
Linux, diagnostic elsewhere) and the **mixed evaluation** with four held-out
partners and four held-out opponents that the training could never draw:
the Classic baseline, the P07 supervised model and the P08 DQN models of
seeds 1 and 2 (packages built by this repository, run with the explicitly
trusted in-process helper). ``summary`` merges both arms into the ablation
table and re-checks that the P08 reference digest still reproduces.

No strength or improvement claim: descriptive development numbers only
(official protocol: P10).
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import statistics
import sys
import time
from pathlib import Path
from typing import Any

from asso.lab import (
    DqnConfig,
    SelfPlayConfig,
    check_held_out,
    development_comparison,
    export_selfplay_package,
    held_out_evaluation,
    train_dqn,
    train_selfplay,
    trusted_teaching_agent_factory,
)
from asso.runtime import validate_package
from asso.runtime.pipeline import ENCODER_ID
from asso.sdk import MEMORY_ENCODER_ID, check_agent, classic_factory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ENCODERS = {"memory": MEMORY_ENCODER_ID, "canonical": ENCODER_ID}
SEEDS = (0, 1, 2)
MIXED_SEEDS = tuple(range(700, 712))  # disjoint from training deals and dev curve
CONTAINED_SEEDS = tuple(range(800, 832))
HELD_OUT_PACKAGES = {
    "p07-supervised": ROOT / "p07" / "supervised-classic-200-numpy.asso",
    "p08-dqn-seed1": ROOT / "p08" / "dqn-classic-seed1.asso",
    "p08-dqn-seed2": ROOT / "p08" / "dqn-classic-seed2.asso",
}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _held_out() -> dict[str, Any]:
    factories: dict[str, Any] = {"classic": classic_factory()}
    for name, path in HELD_OUT_PACKAGES.items():
        factories[name] = trusted_teaching_agent_factory(path.read_bytes())
    return factories


def run_arm(arm: str) -> int:
    encoder = ENCODERS[arm]
    base = dataclasses.replace(SelfPlayConfig(), encoder=encoder)
    held_out = _held_out()
    check_held_out(base.training_members, held_out, held_out)
    strict = sys.platform == "linux"
    report: dict[str, Any] = {
        "arm": arm,
        "config": base.to_dict(),
        "held_out": {
            "partners": list(held_out),
            "opponents": list(held_out),
            "training_members": sorted(base.training_members),
            "packages": {n: _sha256(p.read_bytes()) for n, p in HELD_OUT_PACKAGES.items()},
            "execution": "trusted in-process (packages built by this repository)",
        },
        "mixed_seeds": list(MIXED_SEEDS),
        "runs": {},
    }
    first = None
    for seed in SEEDS:
        result = train_selfplay(dataclasses.replace(base, seed=seed))
        first = first or result
        data = export_selfplay_package(result, name=f"asso-zero-{arm}-seed{seed}")
        path = HERE / f"asso-zero-{arm}-seed{seed}.asso"
        path.write_bytes(data)
        (HERE / f"asso-zero-{arm}-seed{seed}.selfplay.json").write_text(
            json.dumps({"digest": result.digest(), **result.to_dict()}, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        validation = validate_package(data, strict=False)
        strict_validation = validate_package(data, strict=True)
        conformance = check_agent(
            trusted_teaching_agent_factory(data),
            seeds=range(4),
            require_deterministic=True,
            require_stateless=True,
        )
        started = time.monotonic()
        contained = development_comparison(
            data, "classic", seeds=CONTAINED_SEEDS, strict=strict, name=f"asso-zero-{arm}"
        )
        contained_s = time.monotonic() - started
        started = time.monotonic()
        mixed = held_out_evaluation(
            trusted_teaching_agent_factory(data),
            held_out,
            held_out,
            seeds=MIXED_SEEDS,
            training_members=base.training_members,
            excluded_seed=base.overlaps_training,
            learner_name=f"asso-zero-{arm}-seed{seed}",
        )
        mixed_s = time.monotonic() - started
        (HERE / f"asso-zero-{arm}-seed{seed}.mixed.json").write_text(
            json.dumps(mixed.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        mixed_block = _mixed_block(mixed, mixed_s)
        report["runs"][str(seed)] = {
            "run_sha256": result.digest(),
            "weights_sha256": result.weights_sha256,
            "package_file": path.name,
            "package_sha256": _sha256(data),
            "episodes_run": result.episodes_run,
            "updates": result.updates,
            "checkpoints": [c.to_dict() for c in result.checkpoints],
            "transitions_added": result.transitions_added,
            "learner_leads": sum(r.learner_leads for r in result.episodes),
            "partners_drawn": _count(r.partner for r in result.episodes),
            "opponents_drawn": _count(r.opponent for r in result.episodes),
            "elapsed_s": round(result.elapsed_s, 2),
            "timings": {k: round(v, 2) for k, v in result.timings},
            "environment": dict(result.environment),
            "evaluations": [r.to_dict() for r in result.evaluations],
            "validation": {
                "valid": validation.valid,
                "errors": list(validation.errors),
                "parity": validation.parity,
                "strict_mode": {
                    "valid": strict_validation.valid,
                    "errors": list(strict_validation.errors),
                },
            },
            "conformance": {
                "passed": conformance.passed,
                "hands": conformance.hands_played,
                "decisions": conformance.decisions,
            },
            "contained_vs_classic": {
                "hands": contained.hands_played,
                "wins": contained.wins_a,
                "draws": contained.draws,
                "losses": contained.wins_b,
                "mean_diff": contained.mean_diff,
                "execution": contained.execution.to_dict(),
                "elapsed_s": round(contained_s, 2),
            },
            "mixed": mixed_block,
        }
        print(
            f"{arm} seed {seed}: train {result.elapsed_s:.1f}s mixed {mixed_s:.1f}s "
            f"curve={[(e.episode, round(e.mean_diff, 3)) for e in result.evaluations]} "
            f"mixed={mixed.mean_learner:.3f} coop={mixed.mean_cooperation_delta:.3f} "
            f"contained={contained.mean_diff:.3f}",
            flush=True,
        )
    if arm == "memory" and first is not None:
        repeat = train_selfplay(first.config)
        report["repeat"] = {
            "seed": first.config.seed,
            "run_sha256": repeat.digest(),
            "identical_run_digest": repeat.digest() == first.digest(),
            "identical_weights": repeat.weights_sha256 == first.weights_sha256,
            "elapsed_s": round(repeat.elapsed_s, 2),
        }
        assert repeat.digest() == first.digest(), "self-play is not reproducible"
        print("repeat:", report["repeat"], flush=True)
    (HERE / f"reference-{arm}.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return 0


def _mixed_block(mixed: Any, elapsed: float) -> dict[str, Any]:
    record = mixed.to_dict()
    return {
        "digest": mixed.digest(),
        "elapsed_s": round(elapsed, 2),
        "held_out_checks": record["held_out_checks"],
        **record["summary"],
        "pairs": [
            {
                k: v
                for k, v in pair.to_dict().items()
                if k not in ("learner_diffs", "reference_diffs")
            }
            for pair in mixed.pairs
        ],
    }


def run_remix(arm: str) -> int:
    """Re-run only the mixed evaluation from the exported packages (review N2).

    Training artifacts are untouched; the per-pair numbers must be identical to
    the recorded ones (the evaluation is deterministic), only the recorded
    held-out checks and the digest change.
    """
    path = HERE / f"reference-{arm}.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    base = dataclasses.replace(SelfPlayConfig(), encoder=ENCODERS[arm])
    held_out = _held_out()
    for seed in SEEDS:
        run = report["runs"][str(seed)]
        data = (HERE / run["package_file"]).read_bytes()
        assert _sha256(data) == run["package_sha256"], "package changed since training"
        started = time.monotonic()
        mixed = held_out_evaluation(
            trusted_teaching_agent_factory(data),
            held_out,
            held_out,
            seeds=MIXED_SEEDS,
            training_members=base.training_members,
            excluded_seed=base.overlaps_training,
            learner_name=f"asso-zero-{arm}-seed{seed}",
        )
        block = _mixed_block(mixed, time.monotonic() - started)
        old = [
            (p["partner"], p["opponent"], p["learner_mean"], p["reference_mean"])
            for p in run["mixed"]["pairs"]
        ]
        new = [
            (p["partner"], p["opponent"], p["learner_mean"], p["reference_mean"])
            for p in block["pairs"]
        ]
        assert old == new, f"{arm} seed {seed}: mixed numbers changed"
        run["mixed"] = block
        (HERE / f"asso-zero-{arm}-seed{seed}.mixed.json").write_text(
            json.dumps(mixed.to_dict(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(f"{arm} seed {seed}: mixed re-run identical, digest {block['digest']}", flush=True)
    path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return 0


def _count(values: Any) -> dict[str, int]:
    out: dict[str, int] = {}
    for value in values:
        out[value] = out.get(value, 0) + 1
    return dict(sorted(out.items()))


def _stats(values: list[float]) -> dict[str, float]:
    return {
        "mean": statistics.fmean(values),
        "std": statistics.stdev(values) if len(values) > 1 else 0.0,
        "min": min(values),
        "max": max(values),
    }


def run_summary() -> int:
    arms = {
        arm: json.loads((HERE / f"reference-{arm}.json").read_text(encoding="utf-8"))
        for arm in ENCODERS
    }
    table: dict[str, Any] = {}
    for arm, report in arms.items():
        runs = report["runs"]
        table[arm] = {
            "final_curve_vs_greedy": _stats(
                [runs[s]["evaluations"][-1]["mean_diff"] for s in map(str, SEEDS)]
            ),
            "mixed_mean_learner": _stats(
                [runs[s]["mixed"]["mean_learner"] for s in map(str, SEEDS)]
            ),
            "mixed_cooperation_delta": _stats(
                [runs[s]["mixed"]["mean_cooperation_delta"] for s in map(str, SEEDS)]
            ),
            "contained_vs_classic": _stats(
                [runs[s]["contained_vs_classic"]["mean_diff"] for s in map(str, SEEDS)]
            ),
        }
    cooperation: dict[str, Any] = {}
    for arm, report in arms.items():
        per_partner: dict[str, list[float]] = {}
        learner_per_partner: dict[str, list[float]] = {}
        for seed in map(str, SEEDS):
            pairs = report["runs"][seed]["mixed"]["pairs"]
            for partner in report["held_out"]["partners"]:
                rows = [p for p in pairs if p["partner"] == partner]
                per_partner.setdefault(partner, []).append(
                    statistics.fmean(p["cooperation_delta"] for p in rows)
                )
                learner_per_partner.setdefault(partner, []).append(
                    statistics.fmean(p["learner_mean"] for p in rows)
                )
        cooperation[arm] = {
            "cooperation_delta_by_partner": {k: _stats(v) for k, v in per_partner.items()},
            "learner_mean_by_partner": {k: _stats(v) for k, v in learner_per_partner.items()},
        }
    paired = [
        arms["memory"]["runs"][s]["mixed"]["mean_learner"]
        - arms["canonical"]["runs"][s]["mixed"]["mean_learner"]
        for s in map(str, SEEDS)
    ]
    # P08 regression: the generalised DQN agents must leave the P08 reference intact.
    p08 = json.loads((ROOT / "p08" / "dqn-classic-seed0.rl.json").read_text(encoding="utf-8"))
    started = time.monotonic()
    rerun = train_dqn(DqnConfig(seed=0))
    summary = {
        "ablation": table,
        "cooperation_by_partner": cooperation,
        "grand_mean_note": (
            "With identical partner and opponent sets the clone references cancel over "
            "the grid, so the grand-mean cooperation delta equals the grand-mean learner "
            "difference; read cooperation per partner."
        ),
        "memory_minus_canonical_mixed_per_seed": dict(zip(map(str, SEEDS), paired, strict=True)),
        "memory_minus_canonical_mixed": _stats(paired),
        "p08_regression": {
            "committed_run_sha256": p08["digest"],
            "rerun_sha256": rerun.digest(),
            "identical": rerun.digest() == p08["digest"],
            "elapsed_s": round(time.monotonic() - started, 2),
        },
        "note": (
            "Descriptive development numbers on 12 mixed deals and 3 training seeds; "
            "no strength or improvement is claimed and the ablation difference is not "
            "a significance test (official protocol: P10)."
        ),
    }
    assert summary["p08_regression"]["identical"], "P08 reference digest changed"
    (HERE / "reference-summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(json.dumps(summary, indent=2, sort_keys=True), flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    arm = sub.add_parser("arm")
    arm.add_argument("--encoder", choices=sorted(ENCODERS), required=True)
    remix = sub.add_parser("remix")
    remix.add_argument("--encoder", choices=sorted(ENCODERS), required=True)
    sub.add_parser("summary")
    args = parser.parse_args()
    if args.command == "arm":
        return run_arm(args.encoder)
    if args.command == "remix":
        return run_remix(args.encoder)
    return run_summary()


if __name__ == "__main__":
    raise SystemExit(main())
