"""P03 — conformance kit: good agents pass, violating agents are reported."""

from __future__ import annotations

import itertools
import random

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
        "different action log" in failure or "replayed agent" in failure
        for failure in report.failures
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


# --- B1 regression: lifetime guard spans every hand of a conformance run ----


class CountingAgent(Agent):
    def __init__(self) -> None:
        self.calls = 0

    def act(self, observation: Observation) -> str:
        self.calls += 1
        return observation.legal_action_ids[0]


def test_cached_per_seat_factory_fails_even_without_determinism() -> None:
    cache: dict[int, CountingAgent] = {}

    def cached(context: SeatContext) -> Agent:
        return cache.setdefault(context.seat, CountingAgent())

    for deterministic in (False, True):
        cache.clear()
        report = check_agent(cached, seeds=[0, 1], require_deterministic=deterministic)
        assert not report.passed
        assert any("separate per seat and hand" in failure for failure in report.failures)
        assert all(agent.calls <= 10 for agent in cache.values())


def test_fresh_factory_passes_with_and_without_determinism() -> None:
    for deterministic in (False, True):
        report = check_agent(
            lambda _c: CountingAgent(), seeds=range(3), require_deterministic=deterministic
        )
        assert report.passed, report.failures


# --- B2 regression: deterministic per-hand memory is legal -------------------


class MemoryAgent(Agent):
    """Deterministic agent with per-hand local state (legal per ADR-0005)."""

    def __init__(self) -> None:
        self.calls = 0

    def act(self, observation: Observation) -> str:
        ids = observation.legal_action_ids
        choice = ids[self.calls % len(ids)]
        self.calls += 1
        return choice


def test_deterministic_stateful_agent_passes_default_contract() -> None:
    report = check_agent(lambda _c: MemoryAgent(), seeds=range(3))
    assert report.passed, report.failures


def test_stateful_agent_fails_explicit_stateless_contract() -> None:
    report = check_agent(lambda _c: MemoryAgent(), seeds=[0], require_stateless=True)
    assert not report.passed
    assert all("stateless probe" in failure for failure in report.failures)


def test_stateless_agents_pass_stateless_contract() -> None:
    report = check_agent(first_legal, seeds=range(2), require_stateless=True)
    assert report.passed, report.failures


class SeededRandomAgent(Agent):
    """Stochastic agent whose randomness comes from the factory (reproducible)."""

    def __init__(self, context: SeatContext) -> None:
        self.rng = random.Random(context.seat * 1000 + context.hand_number)

    def act(self, observation: Observation) -> str:
        ids = observation.legal_action_ids
        return ids[self.rng.randrange(len(ids))]


def test_stochastic_agent_seeded_by_factory_passes() -> None:
    report = check_agent(SeededRandomAgent, seeds=range(3))
    assert report.passed, report.failures
