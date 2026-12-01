"""``python -m asso.bench`` — official bench CLI (P10).

Subcommands::

    protocol                         print the frozen protocol and its digest
    keygen --out KEY                 create a holdout key (keep it OUT of the repo)
    run    --mode M --entrant ... --distributions N [--start S] --out R
                                     development run (public seeds; tuning allowed)
    plan   --mode M --entrant ... --distributions N --key KEY
           --pilot PILOT_REPORT --ledger L --out PLAN
                                     freeze a holdout plan in the ledger (the pilot
                                     report is verified; its digest becomes the
                                     plan's sizing reference)
    holdout --plan PLAN --entrant ... --key KEY --ledger L --out R
                                     run a frozen plan once on the reserved seeds
    verify REPORT [--key KEY] [--ledger L]
                                     recompute results, replay the plays, confirm the
                                     registration in the ledger (.json/.json.gz)

Entrant spec: ``NAME=baseline:<random|greedy|classic>[:SEED]`` or
``NAME=package:<path.asso>``. Packages run in the isolated worker
(``--isolation strict`` by default; ``diagnostic``/``trusted`` are never
certified). Exit codes: 0 success, 1 refused/failed (fail closed), 2 usage.
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from collections.abc import Sequence
from contextlib import ExitStack
from pathlib import Path
from typing import Any, cast

from asso.runtime import load_package
from asso.runtime.errors import AssoRuntimeError

from .errors import BenchError
from .ledger import BenchPlan, HoldoutLedger
from .official import run_holdout
from .protocol import OFFICIAL_PROTOCOL, OFFICIAL_PROTOCOL_DIGEST, canonical_json
from .report import build_report, verify_report
from .runner import (
    ISOLATIONS,
    Entrant,
    Isolation,
    Mode,
    baseline_entrant,
    open_package_entrant,
    protocol_limits,
    run_bench,
)
from .seeds import generate_key, holdout_commitment, read_key, write_key


def _parse_spec(spec: str) -> tuple[str, str, str]:
    name, sep, rest = spec.partition("=")
    kind, sep2, target = rest.partition(":")
    if not sep or not sep2 or not name or kind not in ("baseline", "package") or not target:
        raise BenchError(
            f"bad entrant spec {spec!r}; expected NAME=baseline:<name>[:seed] or "
            "NAME=package:<path>"
        )
    return name, kind, target


def _open_entrants(specs: Sequence[str], stack: ExitStack, isolation: Isolation) -> list[Entrant]:
    entrants: list[Entrant] = []
    for spec in specs:
        name, kind, target = _parse_spec(spec)
        if kind == "baseline":
            base, _, seed_text = target.partition(":")
            seed = int(seed_text) if seed_text else 0
            entrants.append(baseline_entrant(base, seed=seed, label=name))
        else:
            data = Path(target).read_bytes()
            entrants.append(open_package_entrant(data, name, stack, isolation=isolation))
    return entrants


def _plan_entrants(specs: Sequence[str]) -> tuple[tuple[str, str], ...]:
    """(name, frozen hash) without starting any worker."""
    from .runner import baseline_identity

    result: list[tuple[str, str]] = []
    for spec in specs:
        name, kind, target = _parse_spec(spec)
        if kind == "baseline":
            base, _, seed_text = target.partition(":")
            baseline_entrant(base, seed=int(seed_text) if seed_text else 0)  # validates
            result.append((name, baseline_identity(base, int(seed_text) if seed_text else 0)))
        else:
            package = load_package(Path(target).read_bytes(), protocol_limits(OFFICIAL_PROTOCOL))
            result.append((name, package.archive_sha256))
    return tuple(result)


def _read_report(path: Path) -> Any:
    raw = path.read_bytes()
    if path.suffix == ".gz":
        raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8"))


def _pilot_reference(path: Path) -> str:
    """Results digest of a verified official development pilot (plan sizing evidence)."""
    report = _read_report(path)
    verify_report(report)
    if report["protocol_digest"] != OFFICIAL_PROTOCOL_DIGEST:
        raise BenchError("the pilot report does not use the frozen official protocol")
    if report["namespace"] != "development":
        raise BenchError("the sizing pilot must run on the public development seeds")
    digest: str = report["results_digest"]
    return digest


def _write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def _progress(done: int, total: int) -> None:
    if done == total or done % 50 == 0:
        print(f"  {done}/{total} distributions", file=sys.stderr, flush=True)


def _summary(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "results_digest": report["results_digest"],
        "certification": report["certification"],
        "leaderboard": report["results"]["leaderboard"],
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m asso.bench",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("protocol")
    keygen = sub.add_parser("keygen")
    keygen.add_argument("--out", type=Path, required=True)

    def add_field(p: argparse.ArgumentParser) -> None:
        p.add_argument("--mode", choices=("clone", "mixed"), required=True)
        p.add_argument("--entrant", action="append", required=True, dest="entrants")
        p.add_argument("--distributions", type=int, required=True)

    run = sub.add_parser("run")
    add_field(run)
    run.add_argument("--start", type=int, default=0)
    run.add_argument("--isolation", choices=ISOLATIONS, default="strict")
    run.add_argument("--no-logs", action="store_true")
    run.add_argument("--out", type=Path, required=True)

    plan = sub.add_parser("plan")
    add_field(plan)
    plan.add_argument("--key", type=Path, required=True)
    plan.add_argument("--pilot", type=Path, required=True)
    plan.add_argument("--ledger", type=Path, required=True)
    plan.add_argument("--out", type=Path, required=True)

    holdout = sub.add_parser("holdout")
    holdout.add_argument("--plan", type=Path, required=True)
    holdout.add_argument("--entrant", action="append", required=True, dest="entrants")
    holdout.add_argument("--key", type=Path, required=True)
    holdout.add_argument("--ledger", type=Path, required=True)
    holdout.add_argument("--isolation", choices=ISOLATIONS, default="strict")
    holdout.add_argument("--out", type=Path, required=True)

    verify = sub.add_parser("verify")
    verify.add_argument("report", type=Path)
    verify.add_argument("--key", type=Path)
    verify.add_argument("--ledger", type=Path)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0) if exc.code in (0, None) else 2
    try:
        return _dispatch(args)
    except (BenchError, AssoRuntimeError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _dispatch(args: argparse.Namespace) -> int:
    if args.command == "protocol":
        print(
            canonical_json(
                {
                    "protocol": OFFICIAL_PROTOCOL.to_dict(),
                    "digest": OFFICIAL_PROTOCOL.digest(),
                    "pinned": OFFICIAL_PROTOCOL_DIGEST,
                }
            )
        )
        return 0
    if args.command == "keygen":
        commitment = write_key(args.out, generate_key())
        print(canonical_json({"key_file": str(args.out), "holdout_commitment": commitment}))
        return 0
    if args.command == "run":
        with ExitStack() as stack:
            entrants = _open_entrants(args.entrants, stack, cast(Isolation, args.isolation))
            run = run_bench(
                entrants,
                mode=cast(Mode, args.mode),
                namespace="development",
                distributions=args.distributions,
                start=args.start,
                progress=_progress,
            )
        report = build_report(run, logs=not args.no_logs)
        _write_json(args.out, report)
        print(canonical_json(_summary(report)))
        return 0
    if args.command == "plan":
        key = read_key(args.key)
        bench_plan = BenchPlan(
            protocol_digest=OFFICIAL_PROTOCOL.digest(),
            mode=cast(Mode, args.mode),
            distributions=args.distributions,
            holdout_commitment=holdout_commitment(key),
            entrants=_plan_entrants(args.entrants),
            sizing_reference=_pilot_reference(args.pilot),
        )
        if args.out.exists():
            raise BenchError(f"refusing to overwrite existing plan {args.out}")
        digest = HoldoutLedger(args.ledger).freeze_plan(bench_plan)
        _write_json(args.out, bench_plan.to_dict())
        print(canonical_json({"plan_digest": digest}))
        return 0
    if args.command == "holdout":
        key = read_key(args.key)
        bench_plan = BenchPlan.from_dict(json.loads(args.plan.read_text(encoding="utf-8")))
        if args.out.exists():
            raise BenchError(f"refusing to overwrite existing report {args.out}")
        with ExitStack() as stack:
            entrants = _open_entrants(args.entrants, stack, cast(Isolation, args.isolation))
            report = run_holdout(
                bench_plan,
                entrants,
                key=key,
                ledger=HoldoutLedger(args.ledger),
                progress=_progress,
            )
        _write_json(args.out, report)
        print(canonical_json(_summary(report)))
        return 0
    if args.command == "verify":
        report = _read_report(args.report)
        verify_key = read_key(args.key) if args.key is not None else None
        if args.ledger is not None and not args.ledger.exists():
            raise BenchError(f"ledger {args.ledger} does not exist")
        ledger = HoldoutLedger(args.ledger) if args.ledger is not None else None
        print(canonical_json(verify_report(report, key=verify_key, ledger=ledger)))
        return 0
    raise BenchError(f"unknown command {args.command!r}")  # pragma: no cover - argparse


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
