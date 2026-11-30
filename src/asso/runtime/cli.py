"""``asso`` command line: inspect/validate, play/match, bench and serve (P05/P06).

Exit codes: ``0`` success, ``1`` invalid package or failed run, ``2`` usage
error. ``inspect`` and ``validate`` never execute a graph outside the P05
isolated worker; ``play``/``match`` drive SDK agents through the engine;
``bench`` measures latency without HTTP; ``serve`` exposes the REST API
(ADR-0008) with bearer auth and quotas. Nothing here certifies a model or
makes a strength claim.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any

from asso.engine import POSITIONS, EngineError
from asso.sdk import AgentError

from .benchmark import bench_package
from .errors import AssoRuntimeError
from .limits import RUNTIME_VERSION
from .play import AgentSource, AgentSpecError, play_hand, play_match
from .validate import inspect_package, validate_package

EXIT_OK = 0
EXIT_INVALID = 1
EXIT_USAGE = 2


# -- parser -------------------------------------------------------------------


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

    play = sub.add_parser("play", help="play one hand with a local client seat")
    play.add_argument("--seat", type=int, default=1, help="client seat 1..4 (default 1)")
    play.add_argument(
        "--opponents",
        default="classic",
        help="agent for the three non-human seats (baseline name or .asso path)",
    )
    play.add_argument(
        "--opponent-seat",
        action="append",
        default=[],
        metavar="POS=AGENT",
        help="per-seat opponent override, repeatable (e.g. 2=greedy)",
    )
    play.add_argument(
        "--seat-agent",
        default=None,
        metavar="AGENT",
        help="drive the client seat with a baseline/.asso agent instead of stdin",
    )
    play.add_argument(
        "--actions",
        default=None,
        metavar="FILE",
        help="JSON list of action ids for the client seat (non-interactive)",
    )
    play.add_argument("--seed", type=int, default=0, help="deal seed (default 0)")
    play.add_argument(
        "--diagnostic",
        action="store_true",
        help="allow a .asso model without strict isolation; NOT certified",
    )
    play.add_argument("--json", action="store_true", help="machine-readable output")

    match = sub.add_parser("match", help="play a development match between two teams")
    match.add_argument("--team-a", default="random", metavar="AGENT", help="seats 1/3")
    match.add_argument("--team-b", default="classic", metavar="AGENT", help="seats 2/4")
    match.add_argument("--seed", type=int, default=0, help="deal seed (default 0)")
    match.add_argument("--target-score", type=int, default=21, help="match target (default 21)")
    match.add_argument("--max-hands", type=int, default=500, help="hand budget (default 500)")
    match.add_argument(
        "--diagnostic",
        action="store_true",
        help="allow a .asso model without strict isolation; NOT certified",
    )
    match.add_argument("--json", action="store_true", help="machine-readable output")

    bench = sub.add_parser("bench", help="time decisions of a .asso package (no HTTP)")
    bench.add_argument("package")
    bench.add_argument("--observations", type=int, default=64, help="positions (default 64)")
    bench.add_argument("--repeats", type=int, default=3, help="passes (default 3)")
    bench.add_argument("--seed", type=int, default=0, help="deal seed (default 0)")
    bench.add_argument(
        "--diagnostic",
        action="store_true",
        help="allow platforms without strict isolation; the result is NOT certified",
    )
    bench.add_argument("--json", action="store_true", help="machine-readable output")

    serve = sub.add_parser("serve", help="run the authenticated REST server")
    serve.add_argument("--host", default="127.0.0.1", help="bind address (default 127.0.0.1)")
    serve.add_argument("--port", type=int, default=8765, help="port, 0 = ephemeral (default 8765)")
    serve.add_argument(
        "--token",
        default=None,
        help="bearer token (omit to read ASSO_API_TOKEN; never printed)",
    )
    serve.add_argument("--model", default=None, metavar="PACKAGE", help=".asso for /score")
    serve.add_argument(
        "--diagnostic",
        action="store_true",
        help="allow a model without strict isolation; NOT certified",
    )
    serve.add_argument("--max-sessions", type=int, default=8, help="concurrent sessions")
    serve.add_argument("--max-decisions", type=int, default=2000, help="client decisions/session")
    serve.add_argument("--max-body-bytes", type=int, default=1_000_000, help="request body cap")
    serve.add_argument("--max-observations", type=int, default=32, help="batch observations cap")
    serve.add_argument("--session-ttl", type=float, default=3600.0, help="session TTL seconds")
    serve.add_argument(
        "--body-timeout",
        type=float,
        default=5.0,
        help="deadline (s) for an accepted request body (default 5)",
    )
    return parser


# -- printers -------------------------------------------------------------------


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


def _print_play(report: dict[str, Any]) -> None:
    score = report["hand"]
    game = report["match"]
    print(
        f"PLAYED hand {report['match']['hand_number']} at pos{report['seat']} "
        f"(seed {report['seed']}, {report['moves_played']} moves)"
    )
    print(
        f"hand points  team_a {score['hand_points']['team_a']} - "
        f"team_b {score['hand_points']['team_b']}"
    )
    print(
        f"match points team_a {game['game_points']['team_a']} - "
        f"team_b {game['game_points']['team_b']}"
    )
    print(f"digest       {report['final_digest']}")
    if report["isolation"]:
        print(f"isolation    {_isolation_text(report['isolation'])}")


def _print_match(report: dict[str, Any]) -> None:
    print(
        f"MATCH seed {report['seed']}  {report['team_a']} (A) vs "
        f"{report['team_b']} (B)  target {report['target_score']}"
    )
    for hand in report["hands"]:
        points = hand["hand"]["hand_points"]
        print(
            f"  hand {hand['hand_number']:>2}: "
            f"team_a {points['team_a']} - team_b {points['team_b']}"
        )
    print(
        f"final {report['hand_count']} hands  team_a "
        f"{report['game_points']['team_a']} - team_b {report['game_points']['team_b']}  "
        f"winner {report['winner']}"
    )
    if report["isolation"]:
        print(f"isolation    {_isolation_text(report['isolation'])}")
    print(f"note {report['note']}")


def _isolation_text(isolation: dict[str, Any]) -> str:
    """Render per-package isolation labels, explicitly marking non-certified."""
    parts = []
    for path, facts in sorted(isolation.items()):
        label = f"{path}: {facts['backend']} certified={facts['certified']}"
        if not facts["certified"]:
            label += " (DIAGNOSTIC, NOT CERTIFIED)"
        parts.append(label)
    return "; ".join(parts)


def _print_bench(report: dict[str, Any]) -> None:
    decision = report["decision_ms"]
    isolation = report["isolation"]
    print(f"package      {report['package']['name']}  sha256 {report['package']['archive_sha256']}")
    print(
        f"sample       {report['observations']} positions x {report['repeats']} repeats, "
        f"{report['rows_scored']} rows"
    )
    print(
        f"decision ms  p50 {decision['p50']:.3f}  p95 {decision['p95']:.3f}  "
        f"max {decision['max']:.3f}  mean {decision['mean']:.3f}"
    )
    print(f"isolation    {isolation['mode']}{'' if isolation['certified'] else ' (NOT CERTIFIED)'}")
    print(f"budget       {report['budget']}")
    print(f"note         {report['note']}")


# -- helpers ---------------------------------------------------------------------


def _parse_opponents(value: str, overrides: list[str], seat: int) -> dict[int, str]:
    if not isinstance(value, str) or not value.strip():
        raise AgentSpecError("--opponents must be a non-empty agent spec")
    names = {pos: value.strip() for pos in POSITIONS if pos != seat}
    for item in overrides:
        if "=" not in item:
            raise AgentSpecError(f"--opponent-seat expects POS=AGENT, got {item!r}")
        raw_pos, name = item.split("=", 1)
        try:
            pos = int(raw_pos)
        except ValueError as exc:
            raise AgentSpecError(f"--opponent-seat position must be 1..4, got {raw_pos!r}") from exc
        if pos not in POSITIONS or pos == seat:
            raise AgentSpecError(
                f"--opponent-seat {pos} is not a non-human seat (client seat is {seat})"
            )
        if not name.strip():
            raise AgentSpecError(f"--opponent-seat {pos} needs an agent spec")
        names[pos] = name.strip()
    return names


def _load_actions(path: str) -> list[str]:
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except OSError as exc:
        raise AgentSpecError(f"cannot read --actions file {path!r}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise AgentSpecError(f"--actions file {path!r} is not valid JSON: {exc}") from exc
    if not isinstance(data, list) or not data or not all(isinstance(x, str) for x in data):
        raise AgentSpecError("--actions must be a non-empty JSON list of action id strings")
    return list(data)


def _emit_json(report: dict[str, Any]) -> None:
    print(json.dumps(report, sort_keys=True, indent=2))


# -- commands --------------------------------------------------------------------


def _run_inspect(args: argparse.Namespace) -> int:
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


def _run_validate(args: argparse.Namespace) -> int:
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


def _run_play(args: argparse.Namespace) -> int:
    if args.seat not in POSITIONS:
        print("error: --seat must be in 1..4", file=sys.stderr)
        return EXIT_USAGE
    if args.seed < 0:
        print("error: --seed must be >= 0", file=sys.stderr)
        return EXIT_USAGE
    if args.seat_agent is not None and args.actions is not None:
        print("error: --seat-agent and --actions are mutually exclusive", file=sys.stderr)
        return EXIT_USAGE
    try:
        opponents = _parse_opponents(args.opponents, args.opponent_seat, args.seat)
        actions = _load_actions(args.actions) if args.actions is not None else None
    except AgentSpecError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    with AgentSource(seed=args.seed, diagnostic=args.diagnostic) as source:
        report = play_hand(
            seat=args.seat,
            opponents=tuple(opponents[pos] for pos in sorted(opponents)),
            seat_agent=args.seat_agent,
            actions=actions,
            seed=args.seed,
            source=source,
        )
    if args.json:
        _emit_json(report)
    else:
        _print_play(report)
    return EXIT_OK


def _run_match(args: argparse.Namespace) -> int:
    if args.seed < 0 or args.target_score < 1 or args.max_hands < 1:
        print("error: --seed >= 0, --target-score >= 1, --max-hands >= 1", file=sys.stderr)
        return EXIT_USAGE
    with AgentSource(seed=args.seed, diagnostic=args.diagnostic) as source:
        report = play_match(
            team_a=args.team_a,
            team_b=args.team_b,
            seed=args.seed,
            target_score=args.target_score,
            max_hands=args.max_hands,
            source=source,
        )
    if args.json:
        _emit_json(report)
    else:
        _print_match(report)
    return EXIT_OK


def _run_bench(args: argparse.Namespace) -> int:
    if args.observations < 1 or args.repeats < 1 or args.seed < 0:
        print("error: --observations >= 1, --repeats >= 1, --seed >= 0", file=sys.stderr)
        return EXIT_USAGE
    report = bench_package(
        args.package,
        observations=args.observations,
        repeats=args.repeats,
        seed=args.seed,
        diagnostic=args.diagnostic,
    )
    if args.json:
        _emit_json(report)
    else:
        _print_bench(report)
    return EXIT_OK


def _run_serve(args: argparse.Namespace) -> int:
    if not 0 <= args.port <= 65535:
        print("error: --port must be in 0..65535", file=sys.stderr)
        return EXIT_USAGE
    if (
        args.max_sessions < 1
        or args.max_decisions < 1
        or args.max_body_bytes < 1
        or args.max_observations < 1
        or args.session_ttl < 0
        or args.body_timeout <= 0
    ):
        print(
            "error: --max-sessions/--max-decisions/--max-body-bytes/--max-observations "
            "must be >= 1, --session-ttl >= 0 and --body-timeout > 0",
            file=sys.stderr,
        )
        return EXIT_USAGE

    from .server import build_server, serve_forever

    try:
        httpd = build_server(
            host=args.host,
            port=args.port,
            token=args.token,
            model=args.model,
            diagnostic=args.diagnostic,
            max_sessions=args.max_sessions,
            max_decisions=args.max_decisions,
            max_body_bytes=args.max_body_bytes,
            max_observations=args.max_observations,
            session_ttl_s=args.session_ttl,
            body_timeout_s=args.body_timeout,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    host = str(httpd.server_address[0])
    port = int(httpd.server_address[1])
    mode = "diagnostic" if args.diagnostic else "strict"
    print(f"listening http://{host}:{port} isolation={mode}", flush=True)
    print(
        f"limits   sessions<={args.max_sessions} decisions<={args.max_decisions} "
        f"body<={args.max_body_bytes}B observations<={args.max_observations} "
        f"ttl={args.session_ttl}s body-timeout={args.body_timeout}s",
        flush=True,
    )
    try:
        serve_forever(httpd)
    finally:
        inference = getattr(getattr(httpd, "_app", None), "inference", None)
        if inference is not None:
            inference.close()
    return EXIT_OK


# -- entry point -----------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = _parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return EXIT_USAGE if exc.code not in (0, None) else EXIT_OK

    handlers = {
        "inspect": _run_inspect,
        "validate": _run_validate,
        "play": _run_play,
        "match": _run_match,
        "bench": _run_bench,
        "serve": _run_serve,
    }
    try:
        return handlers[args.command](args)
    except AgentSpecError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except AgentError as exc:
        print(f"AGENT ERROR: {exc}", file=sys.stderr)
        return EXIT_INVALID
    except EngineError as exc:
        print(f"ENGINE ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_INVALID
    except AssoRuntimeError as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_INVALID
    except (OSError, ValueError) as exc:
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_INVALID


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
