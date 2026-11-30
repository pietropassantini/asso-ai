"""Batch scoring, output validation and action selection (ADR-0007).

Contract (PRD §2 Runtime): input = observation + candidate move, a batch of
N legal moves in canonical order (``observation.legal_actions``); output =
N finite float32 scores. Selection is ``argmax`` with a documented
tie-break: among the candidates whose score equals the maximum exactly (as
float32; ``-0.0 == 0.0``), the **first in canonical legal-action order**
wins. A NaN/Inf score, a wrong shape or a wrong dtype is an
:class:`InferenceError` — never a fallback move (PRD §5).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np
import numpy.typing as npt

from asso.protocol import Observation
from asso.sdk.agent import Agent, AgentFactory, SeatContext

from .errors import InferenceError

if TYPE_CHECKING:
    from .pipeline import FeaturePipeline

Scores = npt.NDArray[np.float32]


class Scorer(Protocol):
    """A backend: float32 ``[N, dim]`` rows -> N finite float32 scores."""

    name: str

    def score(self, rows: npt.NDArray[np.float32]) -> Scores:
        """Score a batch (implementations call :func:`check_scores`)."""
        ...


def check_rows(rows: object, dim: int, max_rows: int) -> npt.NDArray[np.float32]:
    """Validate a model input batch: float32, ``[N, dim]``, ``1 <= N <= max_rows``, finite."""
    if not isinstance(rows, np.ndarray) or rows.dtype != np.float32:
        raise InferenceError("input rows must be a float32 ndarray")
    if rows.ndim != 2 or rows.shape[1] != dim:
        raise InferenceError(f"input rows must have shape [N, {dim}], got {rows.shape}")
    if not 1 <= rows.shape[0] <= max_rows:
        raise InferenceError(f"batch size {rows.shape[0]} outside 1..{max_rows}")
    if not np.all(np.isfinite(rows)):
        raise InferenceError("input rows contain NaN or Inf")
    return np.ascontiguousarray(rows)


def check_scores(raw: Any, count: int) -> Scores:
    """Normalise ``[N]``/``[N, 1]`` float32 output to ``(N,)`` and reject anything else."""
    if not isinstance(raw, np.ndarray):
        raise InferenceError(f"backend returned {type(raw).__name__}, not an ndarray")
    if raw.dtype != np.float32:
        raise InferenceError(f"scores must be float32, got {raw.dtype}")
    if raw.shape == (count, 1):
        raw = raw.reshape(count)
    if raw.shape != (count,):
        raise InferenceError(f"scores must have shape [{count}] or [{count}, 1], got {raw.shape}")
    if not np.all(np.isfinite(raw)):
        bad = int(np.count_nonzero(~np.isfinite(raw)))
        raise InferenceError(f"model produced {bad} non-finite score(s) (NaN/Inf)")
    return np.ascontiguousarray(raw)


def select_index(scores: Scores) -> int:
    """Argmax with tie-break: first maximal score in canonical order."""
    if scores.ndim != 1 or scores.size == 0:
        raise InferenceError("cannot select from an empty score vector")
    best = scores.max()
    return int(np.flatnonzero(scores == best)[0])


@dataclass(frozen=True, slots=True)
class Decision:
    """The chosen action and the full score vector (canonical order)."""

    action_id: str
    index: int
    action_ids: tuple[str, ...]
    scores: tuple[float, ...]


def decide(
    observation: Observation,
    pipeline: FeaturePipeline,
    scorer: Scorer,
    *,
    max_candidates: int,
) -> Decision:
    """Encode, score and select for one observation."""
    action_ids, rows = pipeline.encode(observation)
    rows = check_rows(rows, pipeline.dim, max_candidates)
    scores = check_scores(scorer.score(rows), len(action_ids))
    index = select_index(scores)
    return Decision(
        action_id=action_ids[index],
        index=index,
        action_ids=action_ids,
        scores=tuple(float(value) for value in scores),
    )


class ModelAgent(Agent):
    """SDK agent backed by a loaded model (stateless; one per seat and hand).

    The scorer and pipeline are shared read-only resources owned by the
    factory (ADR-0005 state separation). Errors propagate, so the
    :class:`~asso.sdk.MultiAgentAdapter` reports an ``AgentError`` instead of
    substituting a move.
    """

    def __init__(self, pipeline: FeaturePipeline, scorer: Scorer, *, max_candidates: int) -> None:
        self._pipeline = pipeline
        self._scorer = scorer
        self._max_candidates = max_candidates
        self.last_decision: Decision | None = None

    def act(self, observation: Observation) -> str:
        decision = decide(
            observation, self._pipeline, self._scorer, max_candidates=self._max_candidates
        )
        self.last_decision = decision
        return decision.action_id


def model_factory(
    pipeline: FeaturePipeline, scorer: Scorer, *, max_candidates: int = 4096
) -> AgentFactory:
    """Factory issuing a fresh :class:`ModelAgent` per ``(seat, hand)``."""

    def factory(_context: SeatContext) -> Agent:
        return ModelAgent(pipeline, scorer, max_candidates=max_candidates)

    return factory
