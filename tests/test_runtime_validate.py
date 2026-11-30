"""P05 rework — validation never executes the model in the caller (B1) and
applies the effective budget end-to-end (B2)."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from typing import Any

import pytest

import asso.runtime.graph as graph_module
import asso.runtime.validate as validate_module
from asso.runtime import (
    MIB,
    ModelError,
    RuntimeLimits,
    effective_budget,
    load_package,
    model_bytes,
    validate_package,
    write_package,
)
from tests.runtime_support import CARD, LINUX, demo_model, expansion_model, slow_model


def _package(model: bytes, **kwargs: Any) -> bytes:
    return write_package(model, name="probe", model_card=CARD, **kwargs)


@pytest.fixture
def no_static_cost(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Disable the static cost bound to exercise the *dynamic* containment."""
    monkeypatch.setattr(graph_module, "estimate_cost", lambda *_args: (0, 0))
    yield


def test_validation_never_builds_a_backend_in_the_caller(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError(f"backend constructed in the caller pid {os.getpid()}")

    monkeypatch.setattr(validate_module, "NumpyBackend", forbidden)
    monkeypatch.setattr(validate_module, "OnnxBackend", forbidden)
    report = validate_package(_package(demo_model(0)), strict=LINUX)
    assert report.valid, report.errors
    assert report.parity is not None and report.parity["within_tolerance"]
    assert report.isolation is not None
    assert report.isolation["reference"]["backend"] == "numpy"
    assert report.isolation["official"]["backend"] == "onnx"


def test_expansion_graph_is_rejected_statically() -> None:
    with pytest.raises(ModelError, match="static peak memory"):
        _package(model_bytes(expansion_model()))
    with pytest.raises(ModelError, match="static peak memory"):
        load_package(_unchecked_expansion())


def _unchecked_expansion() -> bytes:
    from tests.runtime_support import repack_model

    return repack_model(expansion_model())


def test_expansion_graph_is_contained_dynamically(no_static_cost: None) -> None:
    """Even if the static bound missed it, the memory cap stops it in the worker."""
    del no_static_cost
    package = _package(model_bytes(expansion_model()), memory_mib=64)
    started = time.monotonic()
    report = validate_package(package, strict=LINUX)
    assert not report.valid
    assert not report.certified
    assert any("Worker" in error or "Memory" in error for error in report.errors), report.errors
    assert time.monotonic() - started < 120.0
    assert validate_package(_package(demo_model(0)), strict=LINUX).valid  # parent still fine


def test_slow_graph_is_killed_within_budget() -> None:
    limits = RuntimeLimits(max_flops_per_row=10**12, decision_ms=5)
    model = model_bytes(slow_model(depth=100, width=2048))
    package = write_package(model, name="slow", model_card=CARD, decision_ms=5, limits=limits)
    started = time.monotonic()
    report = validate_package(package, strict=LINUX, limits=limits)
    elapsed = time.monotonic() - started
    assert not report.valid
    assert any("WorkerTimeout" in error for error in report.errors), report.errors
    assert report.budget is not None and report.budget["decision_ms"] == 5
    assert elapsed < 120.0


def test_manifest_budget_is_applied_to_the_workers() -> None:
    package = _package(demo_model(0), decision_ms=50, memory_mib=128)
    report = validate_package(package, strict=LINUX)
    assert report.valid, report.errors
    assert report.budget == {
        "decision_ms": 50,
        "memory_mib": 128,
        "sources": {"decision_ms": "manifest", "memory_mib": "manifest"},
    }
    assert report.play is not None and report.play["decision_ms"] == 50
    assert report.isolation is not None
    for side in ("reference", "official"):
        facts = report.isolation[side]
        assert facts["memory_mib"] == 128
        assert facts["memory_limit"] is True
        assert facts["memory_cap_bytes"] - facts["baseline_bytes"] == 128 * MIB


def test_effective_budget_rules() -> None:
    package = load_package(_package(demo_model(0), decision_ms=80, memory_mib=300))
    limits = RuntimeLimits(decision_ms=60, memory_mib=512)
    budget = effective_budget(package, limits)
    assert (budget.decision_ms, budget.memory_mib) == (60, 300)
    assert budget.sources == {"decision_ms": "runtime", "memory_mib": "manifest"}
    tighter = effective_budget(package, limits, timeout_ms=10)
    assert tighter.decision_ms == 10 and tighter.sources["decision_ms"] == "override"
    with pytest.raises(ValueError, match="relax"):
        effective_budget(package, limits, timeout_ms=61)
    with pytest.raises(ValueError):
        effective_budget(package, limits, timeout_ms=0)


def test_declared_memory_must_cover_static_peak() -> None:
    from asso.runtime import ManifestError

    limits = RuntimeLimits(max_flops_per_row=10**12)
    with pytest.raises(ManifestError, match="declared memory_mib"):
        _package(model_bytes(slow_model(depth=4, width=2048)), memory_mib=8, limits=limits)
