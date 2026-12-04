"""Provision a class on a running stack: edition, teacher, one student per roster id.

Wraps the supported operator CLI (``python -m asso.arena.admin``) run inside the
arena image, authenticating with the bootstrap admin token the API turned into
the first admin principal at startup (P13 review B1). Writes a ``0600`` JSON
file::

    {"edition_id": "...", "admin": "asso_...", "coach": "asso_...",
     "students": {"ada-lovelace": "asso_...", ...}}

which ``infra.tools.loadtest`` consumes and the operator hands out (each
token exactly once). Delete the file after distributing the tokens.

    python -m infra.tools.onboard --roster roster.txt --edition "Pilot 2027" \\
        --out tokens.json --compose "docker compose -f infra/compose.yml --env-file infra/.env"

The admin token is read from ``ARENA_ADMIN_BOOTSTRAP_TOKEN`` in the environment
(``set -a; . infra/.env; set +a``), never from the command line.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from .workspaces import read_roster

TOKEN_LINE = re.compile(r"^token \(shown once\): (asso_\S+)$", re.MULTILINE)
EDITION_LINE = re.compile(r"^([0-9a-f]{8}-[0-9a-f-]{27})$", re.MULTILINE)

Run = Callable[[Sequence[str]], str]


class OnboardError(Exception):
    pass


def default_run(argv: Sequence[str]) -> str:
    done = subprocess.run(list(argv), capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise OnboardError(
            f"{shlex.join(argv[:6])}... failed: {(done.stderr or done.stdout)[-300:]}"
        )
    return done.stdout


def parse_token(output: str) -> str:
    match = TOKEN_LINE.search(output)
    if match is None:
        raise OnboardError("no 'token (shown once)' line in the admin CLI output")
    return match.group(1)


def onboard(
    *,
    compose: Sequence[str],
    roster: list[str],
    edition_name: str,
    admin_token: str,
    run: Run = default_run,
) -> dict[str, object]:
    if not admin_token.startswith("asso_"):
        raise OnboardError("the admin token must start with 'asso_' (see docs/install-cpu.md §2)")
    admin = [*compose, "run", "--rm", "--no-deps", "api", "python", "-m", "asso.arena.admin"]
    out = run([*admin, "create-edition", "--name", edition_name])
    found = EDITION_LINE.search(out)
    if found is None:
        raise OnboardError(f"create-edition did not print an edition id: {out.strip()[:120]!r}")
    edition_id = found.group(1)

    def provision(label: str, role: str) -> str:
        return parse_token(
            run(
                [
                    *admin,
                    "provision",
                    "--label",
                    label,
                    "--role",
                    role,
                    "--edition",
                    edition_id,
                    "--admin-token",
                    admin_token,
                ]
            )
        )

    coach = provision("teacher", "coach")
    students = {learner: provision(learner, "student") for learner in roster}
    return {"edition_id": edition_id, "admin": admin_token, "coach": coach, "students": students}


def main(argv: list[str] | None = None, run: Run = default_run) -> int:
    parser = argparse.ArgumentParser(prog="onboard")
    parser.add_argument("--roster", type=Path, required=True)
    parser.add_argument("--edition", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--compose", default="docker compose -f infra/compose.yml --env-file infra/.env"
    )
    args = parser.parse_args(argv)
    token = os.environ.get("ARENA_ADMIN_BOOTSTRAP_TOKEN", "")
    if args.out.exists():  # tokens are shown once: never issue them without a place to keep them
        print(f"error: {args.out} exists; refusing to issue tokens we cannot save", file=sys.stderr)
        return 1
    try:
        result = onboard(
            compose=shlex.split(args.compose),
            roster=read_roster(args.roster.read_text(encoding="utf-8")),
            edition_name=args.edition,
            admin_token=token,
            run=run,
        )
    except (OnboardError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    descriptor = os.open(args.out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2)
    count = len(roster_ids(result))
    print(f"edition {result['edition_id']}: teacher + {count} students -> {args.out}")
    return 0


def roster_ids(result: dict[str, object]) -> list[str]:
    students = result["students"]
    assert isinstance(students, dict)
    return sorted(students)


if __name__ == "__main__":
    sys.exit(main())
