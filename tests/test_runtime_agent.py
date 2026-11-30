"""P05 — ModelAgent: legal play through the SDK, no fallback on model failure."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from asso.engine import deal_hand
from asso.runtime import (
    InferenceError,
    ModelAgent,
    NumpyBackend,
    OnnxBackend,
    decide,
    load_model,
    load_package,
    model_bytes,
    model_factory,
    smoke_observations,
)
from asso.runtime.pipeline import FeaturePipeline
from asso.sdk import AgentError, BaselineRandom, MultiAgentAdapter, check_agent, verify_record
from tests.runtime_support import demo_package, overflow_model


class _Fixed:
    name = "fixed"

    def __init__(self, scores: object) -> None:
        self._scores = scores

    def score(self, rows: Any) -> Any:
        if callable(self._scores):
            return self._scores(rows)
        return self._scores


def test_model_agent_plays_full_hand_legally() -> None:
    package = load_package(demo_package(0))
    factory = model_factory(package.pipeline, OnnxBackend(package.model_bytes))
    record = MultiAgentAdapter.clone(factory).play_hand(deal_hand(BaselineRandom(5)))
    assert len(record.action_ids) == 40
    verify_record(record)


def test_model_agent_passes_conformance_kit() -> None:
    package = load_package(demo_package(1))
    factory = model_factory(package.pipeline, OnnxBackend(package.model_bytes))
    report = check_agent(factory, seeds=(0, 1), require_stateless=True)
    assert report.passed, report


def test_numpy_and_onnx_agents_agree_on_decisions() -> None:
    package = load_package(demo_package(3))
    official = OnnxBackend(package.model_bytes)
    reference = NumpyBackend(load_model(package.model_bytes))
    for observation in smoke_observations(seed=4, hands=1):
        a = decide(observation, package.pipeline, official, max_candidates=4096)
        b = decide(observation, package.pipeline, reference, max_candidates=4096)
        assert a.action_ids == b.action_ids == observation.legal_action_ids
        assert a.action_id in observation.legal_action_ids


def test_tie_break_selects_first_canonical_action() -> None:
    observation = next(o for o in smoke_observations(seed=0, hands=1) if len(o.legal_actions) > 2)
    zeros = _Fixed(lambda rows: np.zeros(rows.shape[0], dtype=np.float32))
    decision = decide(observation, FeaturePipeline(), zeros, max_candidates=4096)
    assert decision.action_id == observation.legal_action_ids[0]
    assert decision.index == 0


def test_last_decision_is_recorded() -> None:
    observation = smoke_observations(seed=2, hands=1)[0]
    agent = ModelAgent(
        FeaturePipeline(),
        _Fixed(lambda rows: np.arange(rows.shape[0], dtype=np.float32)),
        max_candidates=4096,
    )
    chosen = agent.act(observation)
    assert chosen == observation.legal_action_ids[-1]
    assert agent.last_decision is not None
    assert agent.last_decision.scores == tuple(
        float(i) for i in range(len(observation.legal_actions))
    )


@pytest.mark.parametrize(
    "bad",
    [
        lambda rows: np.full(rows.shape[0], np.nan, dtype=np.float32),
        lambda rows: np.zeros(rows.shape[0] + 1, dtype=np.float32),
        lambda rows: np.zeros(rows.shape[0], dtype=np.float64),
        lambda rows: [0.0] * rows.shape[0],
    ],
)
def test_bad_scores_raise_no_fallback(bad: object) -> None:
    observation = smoke_observations(seed=0, hands=1)[0]
    with pytest.raises(InferenceError):
        decide(observation, FeaturePipeline(), _Fixed(bad), max_candidates=4096)


def test_adapter_reports_agent_error_for_nan_model() -> None:
    """Regression: a NaN model yields AgentError (technical forfeit), never a move."""
    factory = model_factory(FeaturePipeline(), OnnxBackend(model_bytes(overflow_model(nan=True))))
    with pytest.raises(AgentError, match="non-finite"):
        MultiAgentAdapter.clone(factory).play_hand(deal_hand(BaselineRandom(0)))


def test_candidate_limit() -> None:
    observation = next(o for o in smoke_observations(seed=0, hands=1) if len(o.legal_actions) > 1)
    zeros = _Fixed(lambda rows: np.zeros(rows.shape[0], dtype=np.float32))
    with pytest.raises(InferenceError, match="batch size"):
        decide(observation, FeaturePipeline(), zeros, max_candidates=1)


def test_factory_issues_fresh_agents() -> None:
    from asso.sdk import SeatContext

    factory = model_factory(FeaturePipeline(), _Fixed(None))
    a = factory(SeatContext(seat=1, team="team_a", hand_number=1))
    b = factory(SeatContext(seat=1, team="team_a", hand_number=2))
    assert a is not b
