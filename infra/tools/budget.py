"""Resource budget for the reference machine (PRD §7/P13: 4 cores, 8 GiB).

The numbers are *proposed limits*, not measurements: CP13 requires the
operator to confirm them on a real 4-core/8 GiB machine (see
``reports/P13-infra.md``). Memory limits are hard (OOM kill), so the sum of
every limit plus the host reserve must fit in physical RAM. CPU limits are
caps, not reservations, so oversubscription is allowed up to a documented
ratio.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MIB = 1024 * 1024
GIB = 1024 * MIB

_SIZE = re.compile(r"^(\d+(?:\.\d+)?)\s*([kmg]?)(?:i?b)?$", re.IGNORECASE)
_UNITS = {"": 1, "k": 1024, "m": MIB, "g": GIB}


def parse_size(value: str | int) -> int:
    """Parse ``512m`` / ``1g`` / ``1.5GiB`` / an int of bytes into bytes."""
    if isinstance(value, int):
        if value <= 0:
            raise ValueError("size must be positive")
        return value
    match = _SIZE.match(value.strip())
    if match is None:
        raise ValueError(f"unparseable size: {value!r}")
    size = int(float(match.group(1)) * _UNITS[match.group(2).lower()])
    if size <= 0:
        raise ValueError("size must be positive")
    return size


@dataclass(frozen=True)
class Limit:
    """Hard memory limit and CPU cap of one container."""

    name: str
    memory_bytes: int
    cpus: float


@dataclass(frozen=True)
class HostBudget:
    cores: float = 4.0
    memory_bytes: int = 8 * GIB
    reserve_memory_bytes: int = 1 * GIB
    """Left to the host OS, the Docker daemon, page cache and file systems."""
    max_cpu_oversubscription: float = 2.0
    """Sum of CPU caps / cores; caps are not reservations (documented)."""


@dataclass(frozen=True)
class BudgetReport:
    memory_total_bytes: int
    memory_available_bytes: int
    memory_headroom_bytes: int
    cpu_total: float
    cpu_oversubscription: float
    fits: bool
    problems: tuple[str, ...]


def check(limits: list[Limit], host: HostBudget | None = None) -> BudgetReport:
    host = host or HostBudget()
    memory = sum(item.memory_bytes for item in limits)
    cpu = sum(item.cpus for item in limits)
    available = host.memory_bytes - host.reserve_memory_bytes
    ratio = cpu / host.cores
    problems: list[str] = []
    if memory > available:
        problems.append(
            f"memory limits {memory / MIB:.0f} MiB exceed the {available / MIB:.0f} MiB "
            "available after the host reserve"
        )
    if ratio > host.max_cpu_oversubscription:
        problems.append(
            f"CPU caps {cpu:.2f} oversubscribe {host.cores:g} cores by {ratio:.2f}x "
            f"(max {host.max_cpu_oversubscription:g}x)"
        )
    return BudgetReport(
        memory_total_bytes=memory,
        memory_available_bytes=available,
        memory_headroom_bytes=available - memory,
        cpu_total=cpu,
        cpu_oversubscription=ratio,
        fits=not problems,
        problems=tuple(problems),
    )
