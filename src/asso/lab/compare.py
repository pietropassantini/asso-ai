"""Development comparison of an exported model against the baselines (P07).

CP07 asks for a "confronto con Random e Classic". This wraps the frozen P04
development paired harness (``asso.sdk.compare_paired``,
``asso-paired-dev-0.2.0``) around an exported ``.asso`` model.

**Execution boundary (review B2).** A ``.asso`` file is untrusted input, and
"the comparison is only descriptive" says nothing about *how* it runs. The
public entry point therefore scores the model through the P05/P06 isolated
worker (:class:`asso.runtime.IsolatedScorer`), exactly like ``asso match``
and the REST server:

- the effective budget is the stricter of the runtime limits and the
  package manifest (:func:`asso.runtime.effective_budget`); an override can
  only tighten it;
- isolation is **strict by default** and fails closed with
  :class:`~asso.runtime.IsolationUnavailable` where certified containment is
  unavailable (documented Linux-only, ADR-0007). ``strict=False`` is the
  explicit ``--diagnostic`` opt-in and is reported as ``certified: false``;
- the worker is owned by this function and closed in ``finally``, on the
  error path included; a timeout or worker failure propagates (never a
  silent in-process fallback), and the failed worker is never restarted;
- the record carries the facts that matter for interpreting the numbers:
  backend, isolation mode, certification, effective decision/memory budget
  and the worker pid.

The statistical status is unchanged and explicit: these are **descriptive
development** numbers. The official protocol (frozen budget, confidence
intervals, permutation tests, reserved seeds, ratings) is P10.

A separate, explicitly named teaching helper
(:func:`asso.lab.export.trusted_teaching_agent_factory`) keeps in-process
scoring available for packages you built yourself (notebooks, unit tests);
it is never the implicit path for a supplied ``.asso`` file.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Literal

from asso.runtime import (
    DEFAULT_LIMITS,
    IsolatedScorer,
    IsolationPolicy,
    RuntimeLimits,
    effective_budget,
    load_package,
    model_factory,
)
from asso.runtime.errors import AssoRuntimeError
from asso.sdk import BASELINE_NAMES, AgentError, PairedComparison, baseline_factory, compare_paired

from .errors import LabError

COMPARISON_VERSION: Final[str] = "asso-lab-compare-0.1.0"
"""Frozen identity of the contained development-comparison contract."""

BackendKind = Literal["onnx", "numpy"]


@dataclass(frozen=True, slots=True)
class ExecutionFacts:
    """How the model actually ran (the facts a comparison must carry)."""

    backend: str
    isolation_mode: str
    certified: bool
    decision_ms: int
    memory_mib: int
    budget_sources: Mapping[str, str]
    worker_pid: int | None
    limits_max_candidates: int

    def __post_init__(self) -> None:
        if self.isolation_mode not in ("strict", "diagnostic"):
            raise LabError(f"isolation_mode must be strict|diagnostic, got {self.isolation_mode!r}")
        if self.certified and self.isolation_mode != "strict":
            raise LabError("a diagnostic run can never be certified")
        if self.decision_ms < 1 or self.memory_mib < 1:
            raise LabError("effective budgets must be positive")
        if self.worker_pid is not None and self.worker_pid < 1:
            raise LabError(f"invalid worker pid {self.worker_pid!r}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "isolation_mode": self.isolation_mode,
            "certified": self.certified,
            "decision_ms": self.decision_ms,
            "memory_mib": self.memory_mib,
            "budget_sources": dict(self.budget_sources),
            "worker_pid": self.worker_pid,
            "limits_max_candidates": self.limits_max_candidates,
        }


@dataclass(frozen=True, slots=True)
class LabComparison:
    """A contained development comparison plus the execution facts.

    ``comparison`` is the SDK paired record (descriptive). ``execution``
    states the backend, isolation mode, certification and effective budgets
    that produced it.
    """

    comparison: PairedComparison
    execution: ExecutionFacts
    version: str = COMPARISON_VERSION

    def __post_init__(self) -> None:
        if self.version != COMPARISON_VERSION:
            raise LabError(f"unsupported comparison version {self.version!r}")
        if not isinstance(self.comparison, PairedComparison):
            raise LabError("comparison must be a PairedComparison")
        if not isinstance(self.execution, ExecutionFacts):
            raise LabError("execution must be an ExecutionFacts")

    @property
    def hands_played(self) -> int:
        return self.comparison.hands_played

    @property
    def wins_a(self) -> int:
        return self.comparison.wins_a

    @property
    def draws(self) -> int:
        return self.comparison.draws

    @property
    def wins_b(self) -> int:
        return self.comparison.wins_b

    @property
    def mean_diff(self) -> float:
        return self.comparison.mean_diff

    def to_dict(self) -> dict[str, Any]:
        return {
            "comparison_version": self.version,
            "paired": self.comparison.to_dict(),
            "execution": self.execution.to_dict(),
            "note": (
                "Descriptive development numbers only; the official statistical "
                "protocol is P10. No playing strength is claimed or measured here."
            ),
        }

    def digest(self) -> str:
        text = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=True)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


def development_comparison(
    model_bytes: bytes,
    opponent: str,
    *,
    seeds: Sequence[int],
    opponent_seed: int = 0,
    name: str = "model",
    strict: bool = True,
    backend: BackendKind = "onnx",
    limits: RuntimeLimits = DEFAULT_LIMITS,
    timeout_ms: int | None = None,
) -> LabComparison:
    """Play a supplied ``.asso`` model against one baseline, in an isolated worker.

    Fails closed: structural problems raise
    :class:`~asso.runtime.AssoRuntimeError`, a missing strict containment
    raises :class:`~asso.runtime.IsolationUnavailable`, and a worker
    timeout/failure propagates after the worker is closed.
    """
    if opponent not in BASELINE_NAMES:
        raise LabError(f"unknown opponent {opponent!r}; expected {list(BASELINE_NAMES)}")
    if not isinstance(opponent_seed, int) or isinstance(opponent_seed, bool) or opponent_seed < 0:
        raise LabError("opponent_seed must be a non-negative int")
    if not isinstance(name, str) or not name:
        raise LabError("name must be a non-empty string")
    if backend not in ("onnx", "numpy"):
        raise LabError(f"backend must be onnx|numpy, got {backend!r}")
    seed_tuple = tuple(seeds)
    if not seed_tuple:
        raise LabError("a comparison needs at least one deal seed")
    for seed in seed_tuple:
        if not isinstance(seed, int) or isinstance(seed, bool) or seed < 0:
            raise LabError(f"seeds must be non-negative ints, got {seed!r}")

    package = load_package(model_bytes, limits)
    try:
        budget = effective_budget(package, limits, timeout_ms)
    except ValueError as exc:  # a relaxing or invalid override is a lab input error
        raise LabError(str(exc)) from exc
    policy = IsolationPolicy(strict=strict, memory_mib=budget.memory_mib)
    worker_pid: int | None = None
    scorer = IsolatedScorer(
        package.model_bytes,
        package.pipeline.dim,
        backend=backend,
        timeout_s=budget.decision_ms / 1000.0,
        startup_s=limits.startup_s,
        policy=policy,
    )
    try:
        worker_pid = scorer.pid
        certified = scorer.certified
        factory = model_factory(package.pipeline, scorer, max_candidates=limits.max_candidates)
        try:
            comparison = compare_paired(
                factory,
                baseline_factory(opponent, seed=opponent_seed),
                seeds=seed_tuple,
                name_a=name,
                name_b=opponent,
            )
        except AgentError as exc:
            # The SDK wraps any agent failure in AgentError. Fail closed with
            # the underlying containment error (timeout / worker failure /
            # inference error) so callers see the real reason, keeping the
            # agent context as the cause.
            cause = exc.__cause__
            if isinstance(cause, AssoRuntimeError):
                raise cause from exc
            raise
    finally:
        # Owned worker: closed on success and on every failure path; the
        # scorer is never restarted after a timeout (P05 contract).
        scorer.close()

    facts = ExecutionFacts(
        backend=backend,
        isolation_mode="strict" if strict else "diagnostic",
        certified=certified,
        decision_ms=budget.decision_ms,
        memory_mib=budget.memory_mib,
        budget_sources=dict(budget.sources),
        worker_pid=worker_pid,
        limits_max_candidates=limits.max_candidates,
    )
    return LabComparison(comparison=comparison, execution=facts)


__all__ = [
    "COMPARISON_VERSION",
    "BackendKind",
    "ExecutionFacts",
    "LabComparison",
    "development_comparison",
]
