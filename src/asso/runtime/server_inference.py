"""Server-side model inference (loaded here, never in the caller).

The service owns one loaded package + isolated worker. It is the only place
the model is ever executed. Everything is fail-closed: a broken package or
a failing worker raises, never substitutes decisions.
"""

from __future__ import annotations

import logging
from typing import Any

from asso.runtime.archive import load_package
from asso.runtime.errors import (
    InvalidObservationError,
    ModelLoadError,
)
from asso.runtime.limits import DEFAULT_LIMITS
from asso.runtime.sandbox import IsolationPolicy
from asso.runtime.scoring import decide
from asso.runtime.validate import effective_budget
from asso.runtime.worker import IsolatedScorer

log = logging.getLogger(__name__)


class InferenceFailedError(Exception):
    """The worker failed to score — fail closed."""


class InferenceService:
    """Loaded package + isolated scoring worker; state owns the worker."""

    def __init__(
        self,
        package_path: str,
        *,
        diagnostic: bool = False,
        max_candidates: int = 4096,
    ) -> None:
        try:
            package = load_package(package_path)
        except Exception as exc:
            raise ModelLoadError(
                f"cannot load {package_path!r}: {type(exc).__name__}: {exc}"
            ) from exc
        self._package = package
        self.diagnostic = diagnostic
        self._max_candidates = max_candidates
        budget = effective_budget(package, DEFAULT_LIMITS)
        policy = IsolationPolicy(strict=not diagnostic, memory_mib=budget.memory_mib)
        try:
            self._scorer = IsolatedScorer(
                package.model_bytes,
                package.pipeline.dim,
                backend="onnx",
                timeout_s=budget.decision_ms / 1000.0,
                policy=policy,
            )
        except Exception as exc:
            raise ModelLoadError(
                f"cannot run the model in isolation: {type(exc).__name__}: {exc}"
            ) from exc
        self._budget = budget
        self._package_path = package_path

    @property
    def certified(self) -> bool:
        return bool(self._scorer.certified)

    @property
    def pid(self) -> Any:
        return self._scorer.pid

    @property
    def facts(self) -> dict[str, Any]:
        return dict(self._scorer.facts)

    @property
    def isolation_mode(self) -> str:
        """Client-visible mode: strict only when certified, never implied."""
        return "diagnostic" if self.diagnostic or not self.certified else "strict"

    def isolation(self) -> dict[str, Any]:
        """Minimal, secret-free isolation label delivered with every result."""
        return {"mode": self.isolation_mode, "certified": self.certified}

    def meta(self) -> dict[str, Any]:
        """Declared facts only (never secrets, never raw engine state)."""
        return {
            "path": self._package_path,
            "backend": "onnx",
            "isolation_mode": self.isolation_mode,
            **self.isolation(),
            "budget": self._budget.to_dict(),
            "pid": self._scorer.pid,
            "facts": self.facts,
        }

    def close(self) -> None:
        try:
            self._scorer.close()
        except Exception:
            log.warning("closing the inference worker raised; ignoring", exc_info=True)

    def score_batch(self, raw_observations: list[Any]) -> list[dict[str, Any]]:
        """Score one or more observations with the loaded model.

        Fail closed on any error. Returns one entry per observation::

            {"action_id": str, "index": int, "legal_actions": [...], "scores": [...]}
        """
        if not isinstance(raw_observations, list) or not raw_observations:
            raise InvalidObservationError("observations must be a non-empty list")
        results: list[dict[str, Any]] = []
        for raw in raw_observations:
            try:
                from asso.protocol import Observation

                observation = raw if isinstance(raw, Observation) else Observation.from_dict(raw)
            except Exception as exc:
                raise InvalidObservationError(
                    f"invalid observation: {type(exc).__name__}: {exc}"
                ) from exc
            if not observation.legal_actions:
                raise InvalidObservationError("observation has no legal actions")
            try:
                decision = decide(
                    observation,
                    self._package.pipeline,
                    self._scorer,
                    max_candidates=self._max_candidates,
                )
            except Exception as exc:
                raise InferenceFailedError(
                    f"inference failed: {type(exc).__name__}: {exc}"
                ) from exc
            results.append(
                {
                    "action_id": decision.action_id,
                    "index": decision.index,
                    "legal_actions": list(decision.action_ids),
                    "scores": list(decision.scores),
                }
            )
        return results
