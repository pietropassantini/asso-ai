"""P07 — development comparison of an exported model vs the baselines (CP07).

Two layers are covered:

- the **contained** public path (review B2): the supplied ``.asso`` file is
  scored in the P05/P06 isolated worker with effective budgets, strict by
  default, owned and closed by the comparison, failing closed on timeout;
- the descriptive *statistics* of the wrapped ``asso-paired-dev-0.2.0``
  harness. Numbers are development smoke only — never a strength claim (the
  official protocol is P10).
"""

from __future__ import annotations

import dataclasses
import multiprocessing
import os

import numpy as np
import pytest

from asso.lab import (
    COMPARISON_VERSION,
    DatasetConfig,
    LabError,
    TrainConfig,
    development_comparison,
    export_package,
    generate_dataset,
    train_numpy,
)
from asso.runtime import (
    DEFAULT_LIMITS,
    IsolatedScorer,
    WorkerError,
    WorkerTimeout,
    model_bytes,
    write_package,
)
from asso.sdk import COMPARISON_VERSION as PAIRED_VERSION
from asso.sdk import baseline_factory, compare_paired
from tests.runtime_support import demo_model, slow_model

DATASET = DatasetConfig(seeds=(0, 1, 2, 3, 4, 5))
CONFIG = TrainConfig(hidden=(8,), epochs=2, learning_rate=0.2, batch_decisions=64, seed=1)


@pytest.fixture(scope="module")
def exported_model() -> bytes:
    dataset = generate_dataset(DATASET)
    result = train_numpy(dataset, CONFIG)
    return export_package(result, name="compare-mlp")


def test_comparison_runs_in_the_isolated_worker(exported_model: bytes) -> None:
    """B2: all model calls happen in a child process, not in the caller."""
    # diagnostic mode keeps the worker boundary (only certification changes),
    # so this regression runs on every platform
    result = development_comparison(exported_model, "random", seeds=[0, 1], strict=False)
    facts = result.execution
    assert facts.worker_pid is not None
    assert facts.worker_pid != os.getpid()
    assert facts.backend == "onnx"
    assert facts.budget_sources["decision_ms"] in ("runtime", "manifest")
    assert 1 <= facts.decision_ms <= 100
    assert 1 <= facts.memory_mib <= 512
    # the worker was owned and closed by the comparison: no live child left
    alive = {proc.pid for proc in multiprocessing.active_children()}
    assert facts.worker_pid not in alive


def test_comparison_carries_execution_facts_and_version(exported_model: bytes) -> None:
    result = development_comparison(exported_model, "classic", seeds=[0], strict=False)
    assert result.version == COMPARISON_VERSION
    assert result.execution.isolation_mode == "diagnostic"
    assert result.execution.certified is False
    assert result.execution.worker_pid != os.getpid()
    assert result.execution.budget_sources
    record = result.to_dict()
    assert record["comparison_version"] == COMPARISON_VERSION
    assert record["execution"]["isolation_mode"] == "diagnostic"
    assert record["paired"]["comparison_version"] == PAIRED_VERSION
    assert "P10" in record["note"]  # the statistical boundary stays explicit
    assert len(result.digest()) == 64


def test_diagnostic_mode_is_explicit_and_never_certified(exported_model: bytes) -> None:
    result = development_comparison(exported_model, "random", seeds=[0], strict=False)
    assert result.execution.isolation_mode == "diagnostic"
    assert result.execution.certified is False
    assert result.hands_played == 2


def test_comparison_against_random_and_classic_runs(exported_model: bytes) -> None:
    for opponent in ("random", "classic"):
        result = development_comparison(exported_model, opponent, seeds=[0], strict=False)
        assert result.hands_played == 2  # 1 seed x 2 orientations
        assert result.wins_a + result.draws + result.wins_b == 2
        assert -100 <= result.mean_diff <= 100
        assert result.comparison.name_b == opponent
        seeds = [hand.seed for hand in result.comparison.hands]
        assert seeds == sorted(seeds)


def test_comparison_rejects_unknown_opponent(exported_model: bytes) -> None:
    with pytest.raises(LabError):
        development_comparison(exported_model, "unknown", seeds=[0], strict=False)
    with pytest.raises(LabError):
        development_comparison(exported_model, "classic", seeds=[0], opponent_seed=-1)
    with pytest.raises(LabError):
        development_comparison(exported_model, "classic", seeds=[])
    with pytest.raises(LabError):
        development_comparison(exported_model, "classic", seeds=[-1])
    with pytest.raises(LabError):
        development_comparison(exported_model, "classic", seeds=[0], backend="cuda")  # type: ignore[arg-type]


def test_comparison_rejects_a_tightening_violation(exported_model: bytes) -> None:
    with pytest.raises(LabError, match="relax"):
        development_comparison(exported_model, "classic", seeds=[0], timeout_ms=10_000)


def test_comparison_fails_closed_on_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    """B2: a worker timeout propagates, closes the worker, never restarts it."""
    # the static cost bound is a *loading* guard, the decision budget is the
    # runtime one: this probe relaxes loading limits on purpose (both when
    # building the package and when comparing it)
    wide_limits = dataclasses.replace(DEFAULT_LIMITS, max_flops_per_row=10**12, max_nodes=4096)
    slow = write_package(
        model_bytes(slow_model()),  # P05 slow reference graph (~tens of ms/row)
        name="compare-slow",
        model_card="# Slow (timeout probe)\n",
        decision_ms=1,
        memory_mib=128,
        limits=wide_limits,
    )
    created: list[IsolatedScorer] = []
    real = IsolatedScorer

    def make(*args: object, **kwargs: object) -> IsolatedScorer:
        scorer = real(*args, **kwargs)  # type: ignore[arg-type]
        created.append(scorer)
        return scorer

    import asso.lab.compare as compare_module

    monkeypatch.setattr(compare_module, "IsolatedScorer", make)
    with pytest.raises(WorkerTimeout):
        development_comparison(slow, "random", seeds=[0], strict=False, limits=wide_limits)
    assert created and created[0].pid is not None  # the worker really started
    worker = created[0]
    assert worker.alive is False  # killed/closed on the failure path
    alive = {proc.pid for proc in multiprocessing.active_children()}
    assert worker.pid not in alive
    # and it is never restarted: scoring again fails closed
    with pytest.raises(WorkerError):
        worker.score(np.ones((1, 257), dtype=np.float32))


def test_comparison_closes_the_worker_on_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any scoring failure propagates and still closes the owned worker."""
    closed: list[bool] = []
    real_close = IsolatedScorer.close

    def tracked_close(self: IsolatedScorer) -> None:
        closed.append(True)
        real_close(self)

    def boom(self: IsolatedScorer, rows: np.ndarray) -> np.ndarray:
        raise WorkerTimeout("worker killed for the cleanup probe")

    monkeypatch.setattr(IsolatedScorer, "close", tracked_close)
    monkeypatch.setattr(IsolatedScorer, "score", boom)
    package = write_package(
        demo_model(5),
        name="compare-failing",
        model_card="# Failing probe\n",
    )
    with pytest.raises(WorkerTimeout):
        development_comparison(package, "random", seeds=[0], strict=False)
    assert closed == [True]


def test_statistics_still_match_the_paired_dev_contract(exported_model: bytes) -> None:
    """The wrapped harness keeps the frozen paired scheme (statistics only)."""
    from asso.lab import trusted_teaching_agent_factory

    trusted = trusted_teaching_agent_factory(exported_model)
    reference = compare_paired(
        trusted,
        baseline_factory("classic", seed=0),
        seeds=range(2),
        name_a="model",
        name_b="classic",
    )
    contained = development_comparison(exported_model, "classic", seeds=range(2), strict=False)
    assert contained.comparison.hands == reference.hands
    assert contained.comparison.digest() == reference.digest()
    assert contained.comparison.to_dict()["comparison_version"] == PAIRED_VERSION


def test_execution_facts_are_validated() -> None:
    from asso.lab import ExecutionFacts

    good = ExecutionFacts(
        backend="onnx",
        isolation_mode="strict",
        certified=True,
        decision_ms=100,
        memory_mib=512,
        budget_sources={"decision_ms": "runtime", "memory_mib": "runtime"},
        worker_pid=1234,
        limits_max_candidates=4096,
    )
    assert good.to_dict()["certified"] is True
    with pytest.raises(LabError):
        dataclasses.replace(good, isolation_mode="open")
    with pytest.raises(LabError):
        dataclasses.replace(good, isolation_mode="diagnostic", certified=True)
    with pytest.raises(LabError):
        dataclasses.replace(good, decision_ms=0)
    with pytest.raises(LabError):
        dataclasses.replace(good, worker_pid=0)
