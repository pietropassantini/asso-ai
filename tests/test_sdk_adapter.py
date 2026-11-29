"""P03 — multi-agent adapter, hand records, per-seat/per-hand state separation."""

from __future__ import annotations

import copy
import gc
import hashlib
import json

import pytest

from asso.engine import (
    POSITIONS,
    EngineError,
    GameState,
    deal_hand,
    finish_hand,
    play_hand,
    state_digest,
)
from asso.protocol import Observation, ProtocolError
from asso.sdk import (
    Agent,
    AgentError,
    AgentLifetimeGuard,
    HandRecord,
    MultiAgentAdapter,
    SeatContext,
    seat_observations,
    verify_record,
)
from tests.engine_support import LcgRandom
from tests.protocol_support import FirstLegalAgent, first_legal, last_legal

MATCH_DIGEST = "daa092a29b335dc36ac182eb101f91caf439f8437a7b34c36ef2d4d7e59282c3"


class RecordingAgent(Agent):
    """Remembers every observation it receives (to audit what it could see)."""

    def __init__(self, context: SeatContext, log: list[RecordingAgent]) -> None:
        self.context = context
        self.seen: list[Observation] = []
        self.final: Observation | None = None
        log.append(self)

    def act(self, observation: Observation) -> str:
        self.seen.append(observation)
        return observation.legal_action_ids[-1]

    def on_hand_end(self, observation: Observation) -> None:
        self.final = observation


def _state(seed: int = 1, hand_number: int = 1) -> GameState:
    return deal_hand(LcgRandom(seed), hand_number=hand_number)


def test_play_hand_is_legal_complete_and_matches_engine_chooser() -> None:
    state = _state()
    record = MultiAgentAdapter.clone(first_legal).play_hand(state)
    assert len(record.action_ids) == 40 and record.final_state.hand_over
    engine = play_hand(state, lambda _s, legal: legal[0])
    assert tuple(a.action_id for a in engine.actions) == record.action_ids
    assert engine.final_state == record.final_state
    assert verify_record(record) == state_digest(record.final_state)


def test_each_agent_sees_only_its_own_seat_and_hand() -> None:
    log: list[RecordingAgent] = []
    adapter = MultiAgentAdapter.clone(lambda context: RecordingAgent(context, log))
    adapter.play_hand(_state(3, hand_number=1))
    adapter.play_hand(_state(4, hand_number=2))
    assert len(log) == 8  # a fresh agent per seat and per hand
    assert len({id(agent) for agent in log}) == 8
    for agent in log:
        assert len(agent.seen) == 10
        assert all(obs.seat == agent.context.seat for obs in agent.seen)
        assert all(obs.hand_number == agent.context.hand_number for obs in agent.seen)
        assert all(obs.is_my_turn for obs in agent.seen)
        assert agent.final is not None and agent.final.hand_over
        assert agent.final.seat == agent.context.seat
    assert sorted((a.context.hand_number, a.context.seat) for a in log) == [
        (hand, seat) for hand in (1, 2) for seat in POSITIONS
    ]


def test_seat_observations_reproduce_what_the_agent_saw() -> None:
    log: list[RecordingAgent] = []
    record = MultiAgentAdapter.clone(lambda c: RecordingAgent(c, log)).play_hand(_state(5))
    for agent in log:
        pairs = seat_observations(record, agent.context.seat)
        assert [obs for obs, _ in pairs] == agent.seen
        assert [chosen for _, chosen in pairs] == [obs.legal_action_ids[-1] for obs in agent.seen]
    final = seat_observations(record, 2, include_final=True)[-1]
    assert final[0].hand_over and final[1] == ""
    with pytest.raises(ProtocolError):
        seat_observations(record, 0)


def test_hand_record_round_trip_and_tamper_detection() -> None:
    record = MultiAgentAdapter.teams(first_legal, last_legal).play_hand(_state(6))
    data = json.loads(json.dumps(record.to_dict()))
    assert HandRecord.from_dict(data) == record

    tampered = copy.deepcopy(data)
    tampered["final_digest"] = "0" * 64
    with pytest.raises(ProtocolError):
        HandRecord.from_dict(tampered)

    swapped = copy.deepcopy(data)
    swapped["actions"][0], swapped["actions"][1] = swapped["actions"][1], swapped["actions"][0]
    with pytest.raises(ProtocolError):
        HandRecord.from_dict(swapped)

    for key, value in (("record_version", "x"), ("protocol_version", "x"), ("actions", "x")):
        bad = copy.deepcopy(data)
        bad[key] = value
        with pytest.raises(ProtocolError):
            HandRecord.from_dict(bad)
    with pytest.raises(ProtocolError):
        HandRecord.from_dict({**data, "extra": 1})


def test_play_match_reaches_a_decision_and_is_reproducible() -> None:
    adapter = MultiAgentAdapter.teams(first_legal, last_legal)
    first = adapter.play_match(LcgRandom(99))
    second = MultiAgentAdapter.teams(first_legal, last_legal).play_match(LcgRandom(99))
    assert first.match.match_over and first.match.winner is not None
    assert [h.action_ids for h in first.hands] == [h.action_ids for h in second.hands]
    assert len(first.hands) == len(first.scores)
    for number, (record, score) in enumerate(zip(first.hands, first.scores, strict=True), 1):
        assert record.initial_state.match.hand_number == number
        assert finish_hand(record.final_state).score == score
    hasher = hashlib.sha256()
    for record in first.hands:
        hasher.update(record.final_digest.encode("ascii"))
    assert hasher.hexdigest() == MATCH_DIGEST


# --- negative: protocol violations never fall back to another move -----------


class IllegalAgent(Agent):
    def act(self, observation: Observation) -> str:
        return "7D:4S+3C"


class NonStringAgent(Agent):
    def act(self, observation: Observation) -> str:
        return observation.legal_actions[0]  # type: ignore[return-value]


class RaisingAgent(Agent):
    def act(self, observation: Observation) -> str:
        raise RuntimeError("boom")


class RaisingAtEndAgent(FirstLegalAgent):
    def on_hand_end(self, observation: Observation) -> None:
        raise RuntimeError("end boom")


@pytest.mark.parametrize(
    ("agent_type", "reason"),
    [
        (IllegalAgent, "illegal action"),
        (NonStringAgent, "must return an action id"),
        (RaisingAgent, "act raised"),
        (RaisingAtEndAgent, "on_hand_end raised"),
    ],
)
def test_agent_violations_raise_agent_error(agent_type: type[Agent], reason: str) -> None:
    factories = {seat: first_legal for seat in POSITIONS}
    factories[2] = lambda _context: agent_type()
    with pytest.raises(AgentError) as info:
        MultiAgentAdapter(factories).play_hand(_state())
    assert info.value.seat == 2
    assert reason in info.value.reason


def test_shared_agent_instance_across_seats_is_rejected() -> None:
    shared = FirstLegalAgent()
    with pytest.raises(AgentError, match="separate per seat and hand"):
        MultiAgentAdapter.clone(lambda _context: shared).play_hand(_state())


def test_agent_reused_across_hands_is_rejected() -> None:
    cache: dict[int, Agent] = {}

    def cached(context: SeatContext) -> Agent:
        return cache.setdefault(context.seat, FirstLegalAgent())

    adapter = MultiAgentAdapter.clone(cached)
    adapter.play_hand(_state(1))
    with pytest.raises(AgentError, match="separate per seat and hand"):
        adapter.play_hand(_state(2, hand_number=2))


def test_alternating_agent_pools_are_rejected_on_non_adjacent_hands() -> None:
    """B1 regression: hand 3 re-using hand 1's objects must be refused."""
    pools = [[FirstLegalAgent() for _ in POSITIONS] for _ in range(2)]

    def rotating(context: SeatContext) -> Agent:
        return pools[(context.hand_number - 1) % 2][context.seat - 1]

    adapter = MultiAgentAdapter.clone(rotating)
    adapter.play_hand(_state(1, hand_number=1))
    adapter.play_hand(_state(2, hand_number=2))
    with pytest.raises(AgentError, match="separate per seat and hand"):
        adapter.play_hand(_state(3, hand_number=3))


def test_guard_shared_across_adapters_catches_reuse() -> None:
    cache: dict[int, Agent] = {}

    def cached(context: SeatContext) -> Agent:
        return cache.setdefault(context.seat, FirstLegalAgent())

    guard = AgentLifetimeGuard()
    MultiAgentAdapter.clone(cached, guard=guard).play_hand(_state(1))
    with pytest.raises(AgentError, match="separate per seat and hand"):
        MultiAgentAdapter.clone(cached, guard=guard).play_hand(_state(2))


def test_guard_identity_semantics() -> None:
    guard = AgentLifetimeGuard()
    agent = FirstLegalAgent()
    assert guard.admit(agent)
    assert not guard.admit(agent)
    assert len(guard) == 1
    del agent
    gc.collect()
    assert len(guard) == 0  # weak: a dead agent's recycled id is never "reuse"


def test_fresh_agents_over_many_hands_never_trip_the_guard() -> None:
    adapter = MultiAgentAdapter.clone(first_legal)
    for hand_number in range(1, 31):
        adapter.play_hand(_state(hand_number, hand_number=hand_number))
    assert len(adapter.guard) <= 4 * 30


def test_factory_errors_are_reported() -> None:
    def broken(_context: SeatContext) -> Agent:
        raise RuntimeError("no model")

    with pytest.raises(AgentError, match="factory raised"):
        MultiAgentAdapter.clone(broken).play_hand(_state())
    with pytest.raises(AgentError, match="did not return an Agent"):
        MultiAgentAdapter.clone(lambda _c: object()).play_hand(_state())  # type: ignore[arg-type,return-value]


def test_adapter_configuration_is_validated() -> None:
    with pytest.raises(ValueError):
        MultiAgentAdapter({1: first_legal, 2: first_legal, 3: first_legal})
    with pytest.raises(ValueError):
        MultiAgentAdapter.clone(first_legal).play_match(LcgRandom(1), max_hands=0)
    with pytest.raises(EngineError):
        MultiAgentAdapter.clone(first_legal).play_match(LcgRandom(1), max_hands=1, target_score=99)


def test_finished_match_cannot_be_played() -> None:
    result = MultiAgentAdapter.clone(first_legal).play_match(LcgRandom(2))
    last = finish_hand(result.hands[-1].final_state).state
    with pytest.raises(EngineError):
        MultiAgentAdapter.clone(first_legal).play_hand(last)
