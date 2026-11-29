"""P03 — conformance kit: good agents pass, violating agents are reported."""

from __future__ import annotations

import itertools

from asso.protocol import Observation
from asso.sdk import Agent, SeatContext, check_agent
from tests.protocol_support import first_legal, last_legal


def test_deterministic_agents_pass() -> None:
    for factory in (first_legal, last_legal):
        report = check_agent(factory, seeds=range(3))
        assert report.passed, report.failures
        assert report.hands_played == 3 and report.decisions == 120


class IllegalAgent(Agent):
    def act(self, observation: Observation) -> str:
        return "7D:4S+3C"  # non-canonical id: never legal


def test_illegal_agent_fails() -> None:
    report = check_agent(lambda _c: IllegalAgent(), seeds=range(2))
    assert not report.passed
    assert len(report.failures) == 2 and "illegal action" in report.failures[0]


_COUNTER = itertools.count()


class HiddenGlobalStateAgent(Agent):
    """Decision depends on a process-global counter, not on the observation."""

    def act(self, observation: Observation) -> str:
        ids = observation.legal_action_ids
        return ids[next(_COUNTER) % len(ids)]


def test_agent_depending_on_hidden_global_state_fails() -> None:
    report = check_agent(lambda _c: HiddenGlobalStateAgent(), seeds=range(2))
    assert not report.passed
    assert any(
        "different action log" in failure or "fresh agent" in failure for failure in report.failures
    )


def test_nondeterminism_is_tolerated_when_not_required() -> None:
    report = check_agent(
        lambda _c: HiddenGlobalStateAgent(), seeds=range(2), require_deterministic=False
    )
    assert report.passed


def test_empty_seed_list_does_not_pass() -> None:
    report = check_agent(first_legal, seeds=())
    assert not report.passed and report.hands_played == 0


def test_shared_instance_factory_fails() -> None:
    shared = last_legal(SeatContext(seat=1, team="team_a", hand_number=1))
    report = check_agent(lambda _c: shared, seeds=range(1))
    assert not report.passed and "separate per seat and hand" in report.failures[0]
