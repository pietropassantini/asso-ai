"""Monitoring probe: one JSON verdict, Nagios-style exit code, Prometheus text.

Checks (each ``ok`` / ``warn`` / ``crit``):

* ``api``       ``GET <api>/health`` answers ``status: ok`` quickly,
* ``web``       ``GET <web>/healthz`` answers 200 (optional),
* ``disk``      free space of the storage and backup paths,
* ``backup``    age of the newest bundle in the backup directory,
* ``workspaces`` per-learner disk quota (see :mod:`infra.tools.workspaces`),
* ``memory``    available RAM from ``/proc/meminfo`` (Linux only, else skipped).

No dependency beyond the standard library, no secret handling: the probe
never sends credentials and the API ``/health`` exposes no internals.

    python -m infra.tools.healthcheck --api http://127.0.0.1:8080 --storage var/arena \\
        --backups backups --workspaces workspaces [--prometheus out.prom]

Exit code: 0 all ok, 1 any warn, 2 any crit.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .workspaces import quota_report

OK, WARN, CRIT = "ok", "warn", "crit"
_RANK = {OK: 0, WARN: 1, CRIT: 2}

Fetch = Callable[[str, float], tuple[int, bytes]]


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str
    value: float | None = None


def http_fetch(url: str, timeout: float) -> tuple[int, bytes]:
    if not url.startswith(("http://", "https://")):
        raise ValueError("only http(s) URLs are probed")
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.status, response.read(65536)
    except urllib.error.HTTPError as exc:
        return exc.code, b""


def check_http_health(name: str, url: str, fetch: Fetch, *, expect_json: bool) -> Check:
    started = time.monotonic()
    try:
        code, body = fetch(url, 3.0)
    except (OSError, ValueError) as exc:
        return Check(name, CRIT, f"unreachable: {exc}")
    elapsed = time.monotonic() - started
    if code != 200:
        return Check(name, CRIT, f"HTTP {code}", elapsed)
    if expect_json:
        try:
            status = json.loads(body).get("status")
        except (json.JSONDecodeError, AttributeError):
            return Check(name, CRIT, "health body is not the expected JSON", elapsed)
        if status != "ok":
            return Check(name, CRIT, f"status {status!r}", elapsed)
    if elapsed > 1.0:
        return Check(name, WARN, f"slow answer {elapsed:.2f}s", elapsed)
    return Check(name, OK, f"{elapsed * 1000:.0f} ms", elapsed)


def check_disk(name: str, path: Path, *, warn_free: float = 0.20, crit_free: float = 0.10) -> Check:
    try:
        usage = shutil.disk_usage(path)
    except OSError as exc:
        return Check(name, CRIT, f"cannot stat {path}: {exc}")
    free = usage.free / usage.total
    detail = f"{free:.0%} free ({usage.free / 1024**3:.1f} GiB)"
    if free < crit_free:
        return Check(name, CRIT, detail, free)
    return Check(name, WARN if free < warn_free else OK, detail, free)


def check_backup_age(path: Path, *, now: float | None = None, max_age_hours: float = 26.0) -> Check:
    bundles = sorted(path.glob("asso-backup-*/manifest.json")) if path.is_dir() else []
    if not bundles:
        return Check("backup", CRIT, f"no bundle in {path}")
    age = ((now or time.time()) - max(p.stat().st_mtime for p in bundles)) / 3600
    detail = f"newest bundle {age:.1f} h old"
    if age > 2 * max_age_hours:
        return Check("backup", CRIT, detail, age)
    return Check("backup", WARN if age > max_age_hours else OK, detail, age)


def check_workspaces(root: Path, limit_bytes: int) -> Check:
    report = quota_report(root, limit_bytes)
    over = report["over_quota"]
    assert isinstance(over, list)
    count = len(report["workspaces"])  # type: ignore[arg-type]
    if over:
        return Check("workspaces", WARN, f"over disk quota: {', '.join(over)}", float(len(over)))
    return Check("workspaces", OK, f"{count} workspaces within quota", 0.0)


def check_memory(meminfo: str | None = None) -> Check | None:
    if meminfo is None:
        try:
            meminfo = Path("/proc/meminfo").read_text(encoding="utf-8")
        except OSError:
            return None
    match = re.search(r"MemAvailable:\s+(\d+) kB", meminfo)
    total = re.search(r"MemTotal:\s+(\d+) kB", meminfo)
    if not match or not total:
        return None
    free = int(match.group(1)) / int(total.group(1))
    detail = f"{free:.0%} available ({int(match.group(1)) / 1024:.0f} MiB)"
    if free < 0.05:
        return Check("memory", CRIT, detail, free)
    return Check("memory", WARN if free < 0.12 else OK, detail, free)


def overall(checks: list[Check]) -> str:
    return max((c.status for c in checks), key=_RANK.__getitem__, default=OK)


def prometheus_text(checks: list[Check]) -> str:
    lines = [
        "# HELP asso_check_status 0 ok, 1 warn, 2 crit",
        "# TYPE asso_check_status gauge",
    ]
    lines += [f'asso_check_status{{check="{c.name}"}} {_RANK[c.status]}' for c in checks]
    lines += ["# HELP asso_check_value numeric value of a check", "# TYPE asso_check_value gauge"]
    lines += [
        f'asso_check_value{{check="{c.name}"}} {c.value:.6g}' for c in checks if c.value is not None
    ]
    return "\n".join(lines) + "\n"


def run_checks(args: argparse.Namespace, fetch: Fetch = http_fetch) -> list[Check]:
    checks = [check_http_health("api", args.api.rstrip("/") + "/health", fetch, expect_json=True)]
    if args.web:
        checks.append(
            check_http_health("web", args.web.rstrip("/") + "/healthz", fetch, expect_json=False)
        )
    if args.storage:
        checks.append(check_disk("disk", args.storage))
    if args.backups:
        checks.append(check_backup_age(args.backups))
    if args.workspaces:
        from .budget import parse_size

        checks.append(check_workspaces(args.workspaces, parse_size(args.workspace_limit)))
    memory = check_memory()
    if memory is not None:
        checks.append(memory)
    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="healthcheck")
    parser.add_argument("--api", required=True)
    parser.add_argument("--web")
    parser.add_argument("--storage", type=Path)
    parser.add_argument("--backups", type=Path)
    parser.add_argument("--workspaces", type=Path)
    parser.add_argument("--workspace-limit", default="2g")
    parser.add_argument("--prometheus", type=Path, help="write a textfile-collector file")
    args = parser.parse_args(argv)
    checks = run_checks(args)
    verdict = overall(checks)
    print(
        json.dumps(
            {
                "status": verdict,
                "checks": [
                    {"name": c.name, "status": c.status, "detail": c.detail, "value": c.value}
                    for c in checks
                ],
            },
            indent=2,
        )
    )
    if args.prometheus:
        args.prometheus.write_text(prometheus_text(checks), encoding="utf-8", newline="\n")
    return _RANK[verdict]


if __name__ == "__main__":
    sys.exit(main())
