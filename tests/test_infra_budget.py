"""P13 — resource budget: the whole stack plus 12 learners fits 4 cores / 8 GiB."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from infra.tools.budget import GIB, MIB, HostBudget, Limit, check, parse_size
from infra.tools.workspaces import WorkspaceSpec, render_override

COMPOSE = Path(__file__).resolve().parents[1] / "infra" / "compose.yml"
# Services that run continuously; `migrate` and `backup` are one-shot.
RESIDENT = ("db", "api", "runner", "web")


def _compose() -> dict[str, Any]:
    document = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def _stack_limits() -> list[Limit]:
    services = _compose()["services"]
    return [
        Limit(name, parse_size(services[name]["mem_limit"]), float(services[name]["cpus"]))
        for name in RESIDENT
    ]


def _workspace_limits(count: int) -> list[Limit]:
    roster = [f"learner-{index:02d}" for index in range(count)]
    document = yaml.safe_load(render_override(roster))
    return [
        Limit(name, parse_size(service["mem_limit"]), float(service["cpus"]))
        for name, service in document["services"].items()
    ]


@pytest.mark.parametrize(
    ("text", "expected"),
    [("512m", 512 * MIB), ("1g", GIB), ("1.5GiB", int(1.5 * GIB)), ("64k", 64 * 1024), (7, 7)],
)
def test_parse_size(text: str | int, expected: int) -> None:
    assert parse_size(text) == expected


@pytest.mark.parametrize("bad", ["", "abc", "-1m", "0", "12x", 0, -5])
def test_parse_size_rejects_garbage(bad: str | int) -> None:
    with pytest.raises(ValueError):
        parse_size(bad)


def test_pilot_class_of_twelve_fits_the_reference_machine() -> None:
    report = check(_stack_limits() + _workspace_limits(12))
    assert report.fits, report.problems
    assert report.memory_headroom_bytes > 256 * MIB, "keep a real margin, not a razor edge"
    assert report.cpu_oversubscription <= 2.0


def test_overbooking_is_detected() -> None:
    """Negative: 24 learners (or a bigger limit) must not pass silently."""
    report = check(_stack_limits() + _workspace_limits(24))
    assert not report.fits
    assert any("memory" in problem for problem in report.problems)


def test_cpu_oversubscription_is_detected() -> None:
    report = check([Limit("greedy", GIB, 9.0)], HostBudget())
    assert not report.fits
    assert any("CPU" in problem for problem in report.problems)


def test_the_host_reserve_is_part_of_the_budget() -> None:
    """Regression: limits summing to exactly the physical RAM leave nothing to the OS."""
    report = check([Limit("all", 8 * GIB, 1.0)])
    assert not report.fits


def test_workspace_memory_cannot_be_raised_without_breaking_the_budget() -> None:
    fat = WorkspaceSpec(memory="1g")
    document = yaml.safe_load(render_override([f"learner-{i:02d}" for i in range(12)], fat))
    limits = [
        Limit(name, parse_size(service["mem_limit"]), float(service["cpus"]))
        for name, service in document["services"].items()
    ]
    assert not check(_stack_limits() + limits).fits


def test_every_resident_service_has_hard_limits_without_swap() -> None:
    services = _compose()["services"]
    for name in RESIDENT:
        service = services[name]
        assert service["memswap_limit"] == service["mem_limit"], f"{name}: swap must be off"
        assert service["pids_limit"] > 0
