"""``asso`` command line: ``inspect`` and ``validate`` (P05; P06 adds the rest).

Exit codes: ``0`` valid, ``1`` invalid package, ``2`` usage error.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any

from .errors import AssoRuntimeError
from .limits import RUNTIME_VERSION
from .validate import inspect_package, validate_package

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="asso", description="ASSO runtime tools")
    parser.add_argument("--version", action="version", version=RUNTIME_VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    inspect = sub.add_parser("inspect", help="describe a .asso package (no inference)")
    inspect.add_argument("package")
    inspect.add_argument("--json", action="store_true", help="machine-readable output")

    validate = sub.add_parser("validate", help="fully validate a .asso package")
    validate.add_argument("package")
    validate.add_argument("--json", action="store_true", help="machine-readable output")
    validate.add_argument("--seed", type=int, default=0, help="development seed")
    validate.add_argument("--hands", type=int, default=2, help="smoke hands for parity")
    validate.add_argument(
        "--timeout-ms", type=int, default=None, help="tighter per-decision budget (never looser)"
    )
    validate.add_argument(
        "--diagnostic",
        action="store_true",
        help="allow platforms without strict isolation; the result is NOT certified",
    )
    return parser


def _print_inspect(info: dict[str, Any]) -> None:
    model = info["model"]
    print(f"package      {info['name']}  ({info['format_version']})")
    print(f"archive      sha256 {info['archive_sha256']}  {info['archive_size']} bytes")
    print(f"rules        {info['rules_version']}   protocol {info['protocol_version']}")
    print(f"encoder      {info['encoder']['id']}  pipeline ops {info['pipeline_ops'] or 'none'}")
    print(
        f"model        sha256 {model['sha256']}  opset {model['opset']}  ir {model['ir_version']}"
    )
    print(
        f"  input      {model['input']['name']} {model['input']['dtype']} {model['input']['shape']}"
    )
    print(
        f"  output     {model['output']['name']} {model['output']['dtype']} "
        f"{model['output']['shape']}"
    )
    print(f"  graph      {model['nodes']} nodes, {model['parameters']} parameters")
    print(f"  operators  {model['operators']}")
    print(f"limits       {info['limits']}")
    print(f"declared     {info['declared']['values']}  (DECLARED, NOT CERTIFIED)")
    for member in info["members"]:
        print(f"  {member['name']:<18} {member['size']:>10}  {member['sha256']}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return EXIT_USAGE if exc.code not in (0, None) else EXIT_OK
    if args.command == "inspect":
        try:
            info = inspect_package(args.package)
        except AssoRuntimeError as exc:
            message = f"{type(exc).__name__}: {exc}"
            if args.json:
                print(json.dumps({"valid": False, "errors": [message]}, sort_keys=True))
            else:
                print(f"INVALID: {message}", file=sys.stderr)
            return EXIT_INVALID
        if args.json:
            print(json.dumps(info, sort_keys=True, indent=2))
        else:
            _print_inspect(info)
        return EXIT_OK

    if args.hands < 1 or args.seed < 0 or (args.timeout_ms is not None and args.timeout_ms < 1):
        print("error: --hands >= 1, --seed >= 0, --timeout-ms >= 1", file=sys.stderr)
        return EXIT_USAGE
    report = validate_package(
        args.package,
        seed=args.seed,
        smoke_hands=args.hands,
        timeout_ms=args.timeout_ms,
        strict=not args.diagnostic,
    )
    if args.json:
        print(json.dumps(report.to_dict(), sort_keys=True, indent=2))
    else:
        status = "INVALID"
        if report.valid:
            status = "VALID" if report.certified else "VALID (DIAGNOSTIC, NOT CERTIFIED)"
        print(f"{status}: {args.package}")
        if report.parity:
            p = report.parity
            print(
                f"parity       {p['rows']} rows, max |np-ort| {p['max_abs_diff']:.3g}, "
                f"within atol {p['atol']} + rtol {p['rtol']}: {p['within_tolerance']}"
            )
        if report.budget:
            print(f"budget       {report.budget}")
        if report.play:
            print(f"play         {report.play['moves']} legal moves, isolated worker")
        for error in report.errors:
            print(f"error        {error}", file=sys.stderr)
    return EXIT_OK if report.valid else EXIT_INVALID


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
