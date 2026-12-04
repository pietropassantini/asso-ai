"""Run one real training command in many lab containers at once and measure it.

CP13 asks for the 12 concurrent training runs of the pilot class, with their
**process exit status, peak memory and OOM events** (not just container
status). For each learner container this tool:

1. runs the command with ``docker exec`` (all containers at the same time),
2. samples ``docker stats`` while they run, keeping the peak per container,
3. reads the cgroup counters after the run (``memory.peak``, ``memory.events``
   ``oom_kill``) with ``docker exec ... cat`` (cgroup v2; reported as ``null``
   when unavailable) and ``State.OOMKilled`` from ``docker inspect``,
4. prints a JSON report; the exit code is 1 when any run failed, was OOM
   killed, or went over the container memory limit.

The default command trains a small supervised model per learner (distinct seed
per learner, so every learner ends with a distinct ``.asso`` in its workspace)::

    python -m infra.tools.labstress --containers asso-lab-ada asso-lab-alan ...

Pass ``--command`` to measure another workload. The command runs through
``sh -c`` inside the container; ``{seed}`` and ``{learner}`` are substituted.
No timing is claimed by the repository: the numbers are whatever this prints
on the machine it runs on.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

DEFAULT_COMMAND = (
    "python -m asso.lab generate --out /workspace/data.assodset --hands {hands} --seed {seed} "
    "&& python -m asso.lab train --data /workspace/data.assodset --backend {backend} "
    "--out-model /workspace/{learner}.asso --epochs {epochs} --seed {seed} "
    "--time-budget {budget}"
)

Run = Callable[[list[str]], Awaitable[tuple[int, str]]]
"""Runs an argv; returns (exit status, stdout). Injectable for tests."""

_SIZE = re.compile(r"^([\d.]+)\s*([kKmMgG]?)i?[bB]$")
_UNITS = {"": 1, "k": 1024, "m": 1024**2, "g": 1024**3}


def parse_bytes(text: str) -> int:
    """``docker stats`` sizes: ``12.5MiB`` / ``1GiB`` / ``512B``."""
    match = _SIZE.match(text.strip())
    if not match:
        raise ValueError(f"unparseable size {text!r}")
    return int(float(match.group(1)) * _UNITS[match.group(2).lower()])


@dataclass
class Result:
    container: str
    exit_status: int | None = None
    seconds: float = 0.0
    peak_stats_bytes: int = 0
    cgroup_peak_bytes: int | None = None
    oom_kills: int | None = None
    oom_killed_flag: bool | None = None
    limit_bytes: int | None = None
    stderr_tail: str = ""
    problems: list[str] = field(default_factory=list)


async def subprocess_run(argv: list[str]) -> tuple[int, str]:
    process = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )
    out, _ = await process.communicate()
    return process.returncode or 0, out.decode("utf-8", "replace")


async def _sample_stats(run: Run, containers: list[str], peaks: dict[str, int]) -> None:
    status, out = await run(
        [
            "docker",
            "stats",
            "--no-stream",
            "--format",
            "{{.Name}}\t{{.MemUsage}}",
            *containers,
        ]
    )
    if status != 0:
        return
    for line in out.splitlines():
        name, _, usage = line.partition("\t")
        used = usage.split("/")[0]
        try:
            peaks[name] = max(peaks.get(name, 0), parse_bytes(used))
        except ValueError:
            continue


async def measure(
    containers: list[str],
    command_for: Callable[[str, int], str],
    *,
    run: Run = subprocess_run,
    sample_every: float = 2.0,
) -> list[Result]:
    results = {name: Result(name) for name in containers}
    peaks: dict[str, int] = {}
    started = {name: time.monotonic() for name in containers}

    async def one(index: int, name: str) -> None:
        status, out = await run(["docker", "exec", name, "sh", "-c", command_for(name, index)])
        results[name].exit_status = status
        results[name].seconds = time.monotonic() - started[name]
        results[name].stderr_tail = out[-400:] if status else ""

    async def sampler(stop: asyncio.Event) -> None:
        while not stop.is_set():
            await _sample_stats(run, containers, peaks)
            try:
                await asyncio.wait_for(stop.wait(), sample_every)
            except TimeoutError:
                continue

    stop = asyncio.Event()
    sampling = asyncio.create_task(sampler(stop))
    await asyncio.gather(*(one(index, name) for index, name in enumerate(containers)))
    stop.set()
    await sampling
    for name in containers:
        result = results[name]
        result.peak_stats_bytes = peaks.get(name, 0)
        await _read_counters(run, result)
        _judge(result)
    return [results[name] for name in containers]


async def _read_counters(run: Run, result: Result) -> None:
    name = result.container
    status, out = await run(
        ["docker", "inspect", "-f", "{{.State.OOMKilled}} {{.HostConfig.Memory}}", name]
    )
    if status == 0:
        flag, _, limit = out.strip().partition(" ")
        result.oom_killed_flag = flag == "true"
        result.limit_bytes = int(limit) if limit.isdigit() and int(limit) > 0 else None
    status, out = await run(["docker", "exec", name, "cat", "/sys/fs/cgroup/memory.peak"])
    if status == 0 and out.strip().isdigit():
        result.cgroup_peak_bytes = int(out.strip())
    status, out = await run(["docker", "exec", name, "cat", "/sys/fs/cgroup/memory.events"])
    if status == 0:
        match = re.search(r"^oom_kill (\d+)$", out, flags=re.MULTILINE)
        result.oom_kills = int(match.group(1)) if match else None


def _judge(result: Result) -> None:
    if result.exit_status != 0:
        result.problems.append(f"command exited with status {result.exit_status}")
    if result.oom_killed_flag or (result.oom_kills or 0) > 0:
        result.problems.append("OOM kill recorded")
    peak = max(result.peak_stats_bytes, result.cgroup_peak_bytes or 0)
    if result.limit_bytes is not None and peak > result.limit_bytes:
        result.problems.append(f"peak {peak} bytes above the {result.limit_bytes} byte limit")


def summarize(results: list[Result]) -> dict[str, object]:
    return {
        "runs": len(results),
        "failed": sum(1 for r in results if r.problems),
        "max_peak_mib": round(
            max((max(r.peak_stats_bytes, r.cgroup_peak_bytes or 0) for r in results), default=0)
            / 1024**2,
            1,
        ),
        "max_seconds": round(max((r.seconds for r in results), default=0.0), 1),
        "containers": [
            {
                "container": r.container,
                "exit_status": r.exit_status,
                "seconds": round(r.seconds, 1),
                "peak_stats_mib": round(r.peak_stats_bytes / 1024**2, 1),
                "cgroup_peak_mib": None
                if r.cgroup_peak_bytes is None
                else round(r.cgroup_peak_bytes / 1024**2, 1),
                "oom_kills": r.oom_kills,
                "oom_killed_flag": r.oom_killed_flag,
                "limit_mib": None if r.limit_bytes is None else round(r.limit_bytes / 1024**2),
                "problems": r.problems,
                "stderr_tail": r.stderr_tail,
            }
            for r in results
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="labstress")
    parser.add_argument("--containers", nargs="+", required=True)
    parser.add_argument("--command", default=DEFAULT_COMMAND)
    parser.add_argument("--hands", type=int, default=60)
    parser.add_argument("--epochs", type=int, default=5)
    parser.add_argument("--backend", choices=("numpy", "torch"), default="torch")
    parser.add_argument("--time-budget", type=float, default=120.0)
    parser.add_argument("--seed-base", type=int, default=1000)
    parser.add_argument("--sample-every", type=float, default=2.0)
    args = parser.parse_args(argv)

    def command_for(name: str, index: int) -> str:
        command: str = args.command
        return command.format(
            hands=args.hands,
            epochs=args.epochs,
            backend=args.backend,
            budget=args.time_budget,
            seed=args.seed_base + index,
            learner=name.removeprefix("asso-lab-"),
        )

    results = asyncio.run(measure(args.containers, command_for, sample_every=args.sample_every))
    report = summarize(results)
    print(json.dumps(report, indent=2))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
