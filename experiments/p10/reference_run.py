"""P10 reference run: official bench pilot, mixed development run, holdout demo.

Reproducible artifact of the CP10 evidence (see ``reports/P10-bench.md``).
Run from the repository root (``pilot`` is long; the others are independent):

    python experiments/p10/reference_run.py pilot
    python experiments/p10/reference_run.py mixed
    python experiments/p10/reference_run.py holdout-demo
    python experiments/p10/reference_run.py summary

- ``pilot`` — PRD §5 pilot: clone round robin Classic / Greedy / Random on
  the 1000 public development distributions (8000 plays per pair), frozen
  protocol ``asso-bench-protocol-0.1.0``; the report carries the sizing.
  Written gzip-compressed without action logs (results are recomputable).
- ``mixed`` — mixed development run with four entrants (the three baselines
  and the P09 ASSO Zero memory seed-0 package, repository-built, run with the
  explicitly trusted in-process mode — never certified), 48 distributions
  (16 cycles of the 3 tables), with action logs (full replay).
- ``holdout-demo`` — exercises the official holdout flow end to end with a
  **throwaway** key created in a temporary directory and discarded: plan
  frozen in a ledger, run once on reserved seeds, second run refused, an
  overlapping plan frozen before the run refused at claim time (R1), report
  verified against the ledger and replayed with the key. Demonstration only:
  the key is gone, the entrants include a trusted (uncertified) package, so the report is not
  certified by construction. The real holdout key is created by the operator
  (``python -m asso.bench keygen``) and never committed.
- ``summary`` — verifies every report (schedule, digest, recomputation,
  replay where logs exist) and prints the evidence summary.
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from asso.bench import (
    OFFICIAL_PROTOCOL,
    BenchError,
    BenchPlan,
    HoldoutLedger,
    baseline_entrant,
    build_report,
    generate_key,
    holdout_commitment,
    open_package_entrant,
    run_bench,
    run_holdout,
    run_pilot,
    verify_report,
)

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ASSO_ZERO = ROOT / "p09" / "asso-zero-memory-seed0.asso"
PILOT = HERE / "pilot-dev-1000.json.gz"
MIXED = HERE / "mixed-dev-48.json"
HOLDOUT = HERE / "holdout-demo.json"
HOLDOUT_META = HERE / "holdout-demo.meta.json"


def _write(path: Path, data: Any) -> None:
    text = json.dumps(data, sort_keys=True, separators=(",", ":"))
    if path.suffix == ".gz":
        path.write_bytes(gzip.compress(text.encode("utf-8"), mtime=0))
    else:
        path.write_text(json.dumps(data, sort_keys=True, indent=1) + "\n", encoding="utf-8")


def _read(path: Path) -> Any:
    raw = path.read_bytes()
    if path.suffix == ".gz":
        raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8"))


def _progress(done: int, total: int) -> None:
    if done == total or done % 50 == 0:
        print(f"  {done}/{total}", file=sys.stderr, flush=True)


def _baselines() -> list[Any]:
    return [baseline_entrant(name) for name in ("classic", "greedy", "random")]


def pilot() -> None:
    report = run_pilot(_baselines(), progress=_progress)
    _write(PILOT, report)
    print(
        json.dumps(
            {
                "results_digest": report["results_digest"],
                "elapsed_s": report["operational"]["elapsed_s"],
            }
        )
    )


def mixed() -> None:
    with ExitStack() as stack:
        zero = open_package_entrant(
            ASSO_ZERO.read_bytes(), "asso-zero-memory-s0", stack, isolation="trusted"
        )
        run = run_bench(
            [*_baselines(), zero],
            mode="mixed",
            namespace="development",
            distributions=48,
            progress=_progress,
        )
    report = build_report(run, logs=True)
    _write(MIXED, report)
    print(json.dumps({"results_digest": report["results_digest"]}))


def holdout_demo() -> None:
    pilot_report = _read(PILOT)
    with tempfile.TemporaryDirectory(prefix="asso-holdout-demo-") as tmp, ExitStack() as stack:
        key = generate_key()
        path = Path(tmp) / "ledger.jsonl"
        ledger = HoldoutLedger(path)
        greedy = baseline_entrant("greedy")
        entrants = [
            baseline_entrant("classic"),
            open_package_entrant(
                ASSO_ZERO.read_bytes(), "asso-zero-memory-s0", stack, isolation="trusted"
            ),
        ]
        plan = BenchPlan(
            protocol_digest=OFFICIAL_PROTOCOL.digest(),
            mode="clone",
            distributions=32,
            holdout_commitment=holdout_commitment(key),
            entrants=tuple((e.name, e.sha256) for e in entrants),
            sizing_reference=pilot_report["results_digest"],
        )
        plan_digest = ledger.freeze_plan(plan)
        # R1 (review B1): an overlapping plan frozen BEFORE the run (Classic again,
        # with Greedy) must be refused at claim time, before any play.
        overlapping = BenchPlan(
            protocol_digest=plan.protocol_digest,
            mode="clone",
            distributions=8,
            holdout_commitment=plan.holdout_commitment,
            entrants=(("classic", entrants[0].sha256), ("greedy", greedy.sha256)),
            sizing_reference=plan.sizing_reference,
        )
        ledger.freeze_plan(overlapping)
        report = run_holdout(plan, entrants, key=key, ledger=ledger, progress=_progress)
        refusals: dict[str, str] = {}
        try:
            run_holdout(plan, entrants, key=key, ledger=ledger)
        except BenchError as exc:
            refusals["rerun_same_plan"] = str(exc)
        try:
            run_holdout(overlapping, [entrants[0], greedy], key=key, ledger=HoldoutLedger(path))
        except BenchError as exc:
            refusals["overlapping_preregistered_plan"] = str(exc)
        try:
            ledger.freeze_plan(
                BenchPlan(
                    protocol_digest=plan.protocol_digest,
                    mode="clone",
                    distributions=64,
                    holdout_commitment=plan.holdout_commitment,
                    entrants=plan.entrants,
                    sizing_reference=plan.sizing_reference,
                )
            )
        except BenchError as exc:
            refusals["new_plan_same_models"] = str(exc)
        loaded = json.loads(json.dumps(report))
        full = verify_report(loaded, key=key, ledger=HoldoutLedger(path))
        replay_only = verify_report(loaded, key=key)
        without_key = verify_report(loaded)
        ledger_entries = [
            {"seq": e["seq"], "event": e["event"], "hash": e["hash"]} for e in ledger.entries
        ]
    _write(HOLDOUT, report)
    _write(
        HOLDOUT_META,
        {
            "note": "throwaway key, generated in a temporary directory and discarded",
            "plan": plan.to_dict(),
            "plan_digest": plan_digest,
            "ledger": ledger_entries,
            "refusals": refusals,
            "verify_with_key_and_ledger": full,
            "verify_with_key_only": replay_only,
            "verify_without_key": without_key,
        },
    )
    print(json.dumps({"results_digest": report["results_digest"], "refusals": refusals}))


def summary() -> None:
    out: dict[str, Any] = {}
    for label, path in (("pilot", PILOT), ("mixed", MIXED), ("holdout_demo", HOLDOUT)):
        report = _read(path)
        check = verify_report(report)
        results = report["results"]
        entry: dict[str, Any] = {
            "file": path.name,
            "verify": check,
            "certification": report["certification"],
            "leaderboard": results["leaderboard"],
            "latency": report["operational"]["latency"],
            "forfeits": len(report["operational"]["forfeit_audit"]),
        }
        if results["mode"] == "clone":
            entry["pairs"] = [{k: v for k, v in pair.items()} for pair in results["pairs"]]
        else:
            entry["entrants"] = results["entrants"]
        out[label] = entry
    print(json.dumps(out, indent=1, sort_keys=True))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("pilot", "mixed", "holdout-demo", "summary"))
    args = parser.parse_args()
    {"pilot": pilot, "mixed": mixed, "holdout-demo": holdout_demo, "summary": summary}[
        args.command
    ]()


if __name__ == "__main__":
    main()
