# SPDX-License-Identifier: MIT
"""Run the Rookie/Neural classroom cups on public development distributions."""

import argparse
import json
from contextlib import ExitStack
from pathlib import Path
from typing import Any, Literal

from academy.rookie import build_rookie
from asso.bench.errors import BenchError
from asso.bench.report import build_report, verify_report
from asso.bench.runner import open_package_entrant, run_bench
from asso.runtime.archive import load_package, read_source
from asso.runtime.errors import AssoRuntimeError


def run(
    cup: Literal["rookie", "neural"],
    entries: list[tuple[str, Path]],
    *,
    distributions: int,
    start: int,
) -> dict[str, Any]:
    if len(entries) < 2 or len({name for name, _ in entries}) != len(entries):
        raise ValueError("provide at least two entrants with distinct labels")
    if distributions < 1 or start < 0:
        raise ValueError("distributions must be positive and start non-negative")

    packages = []
    for name, path in entries:
        data = build_rookie(path, name) if cup == "rookie" else read_source(path)
        package = load_package(data)
        packages.append((name, data, package.manifest.model_sha256))
    if len({model_hash for _, _, model_hash in packages}) != len(entries):
        raise ValueError("provide different models, even when labels differ")

    with ExitStack() as stack:
        entrants = [
            open_package_entrant(data, name, stack, isolation="strict")
            for name, data, _ in packages
        ]
        if not all(entrant.execution["certified"] for entrant in entrants):
            raise BenchError("all entrants require verified strict isolation")
        result = run_bench(
            entrants,
            mode="clone",
            namespace="development",
            distributions=distributions,
            start=start,
        )
    report = build_report(result)
    verify_report(report)
    return report


def _entry(raw: str) -> tuple[str, Path]:
    name, separator, path = raw.partition("=")
    if not name or not separator or not path:
        raise argparse.ArgumentTypeError("expected LABEL=PATH")
    return name, Path(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cup", choices=("rookie", "neural"))
    parser.add_argument("--entrant", type=_entry, action="append", required=True)
    parser.add_argument("--distributions", type=int, required=True)
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.out.exists():
            raise ValueError(f"output already exists: {args.out}")
        report = run(args.cup, args.entrant, distributions=args.distributions, start=args.start)
        with args.out.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2, allow_nan=False)
            stream.write("\n")
    except (AssoRuntimeError, BenchError, OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
    print(
        json.dumps(
            {
                "cup": args.cup,
                "namespace": report["namespace"],
                "results_digest": report["results_digest"],
                "leaderboard": report["results"]["leaderboard"],
                "technical_forfeits": len(report["operational"]["forfeit_audit"]),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
