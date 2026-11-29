"""Agent conformance kit (PRD §2 SDK: "test di conformità").

:func:`check_agent` plays seeded hands with the agent under test on every
seat (clone) and reports — instead of raising — every protocol violation.

Mandatory checks (always on):

- the agent raised, returned a non-string or an action id that is not legal;
- the factory issued the same agent object to two ``(seat, hand)`` slots. All
  hands, repeats and probes of one :func:`check_agent` call share a single
  :class:`~asso.sdk.agent.AgentLifetimeGuard`, so a factory cache is caught
  across non-adjacent hands and different deals.

Determinism (``require_deterministic``, default on):

- replaying the same seeded hand produces the same action log; and
- per seat, a fresh agent fed the *same ordered prefix* of observations
  (each after a JSON round-trip) chooses the same action at every decision.

Stateful agents with per-hand memory are legal: determinism means "same
ordered inputs → same outputs", not "same latest observation → same output".
A stochastic agent must derive its randomness from the factory (e.g. a seed
in the factory closure, reproducible per ``SeatContext``) to pass; otherwise
run with ``require_deterministic=False``, which keeps the mandatory checks.

Statelessness (``require_stateless``, default off) is a separate, explicitly
named stricter contract: a fresh agent given only the latest observation must
choose the same action. Use it for agents that claim to be pure functions of
the observation.

A passing report is evidence of protocol conformance only; it says nothing
about playing strength.
"""

from __future__ import annotations

import random
from collections.abc import Iterable
from dataclasses import dataclass

from asso.engine import deal_hand, team_of_position
from asso.protocol import Observation

from .adapter import HandRecord, MultiAgentAdapter
from .agent import Agent, AgentError, AgentFactory, AgentLifetimeGuard, SeatContext
from .replay import seat_observations, verify_record

DEFAULT_SEEDS: tuple[int, ...] = tuple(range(8))


@dataclass(frozen=True, slots=True)
class ConformanceReport:
    """Outcome of :func:`check_agent`."""

    hands_played: int
    decisions: int
    failures: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return not self.failures and self.hands_played > 0


def check_agent(
    factory: AgentFactory,
    *,
    seeds: Iterable[int] = DEFAULT_SEEDS,
    require_deterministic: bool = True,
    require_stateless: bool = False,
) -> ConformanceReport:
    """Run the conformance checks on `factory`, one hand per deal seed.

    Hand numbers increase across seeds (1, 2, 3, ...) through one adapter and
    one lifetime guard, so the lifetime check spans several hands.
    """
    guard = AgentLifetimeGuard()
    adapter = MultiAgentAdapter.clone(factory, guard=guard)
    failures: list[str] = []
    hands = 0
    decisions = 0
    for hand_number, seed in enumerate(seeds, start=1):
        state = deal_hand(random.Random(seed), hand_number=hand_number)
        try:
            record = adapter.play_hand(state)
        except AgentError as exc:
            failures.append(f"seed {seed}: {exc}")
            continue
        hands += 1
        decisions += len(record.action_ids)
        verify_record(record)
        if require_deterministic:
            try:
                again = adapter.play_hand(state)
            except AgentError as exc:
                failures.append(f"seed {seed} (repeat): {exc}")
                continue
            if again.action_ids != record.action_ids:
                failures.append(f"seed {seed}: repeated hand produced a different action log")
            failures.extend(_probe_ordered_prefix(factory, guard, record, seed))
        if require_stateless:
            failures.extend(_probe_stateless(factory, guard, record, seed))
    return ConformanceReport(hands_played=hands, decisions=decisions, failures=tuple(failures))


def _fresh(
    factory: AgentFactory, guard: AgentLifetimeGuard, context: SeatContext, label: str
) -> tuple[Agent | None, str | None]:
    try:
        agent = factory(context)
    except Exception as exc:
        return None, f"{label}: factory raised {exc!r}"
    if not isinstance(agent, Agent):
        return None, f"{label}: factory did not return an Agent"
    if not guard.admit(agent):
        return None, f"{label}: factory re-used an agent object (separate per seat and hand)"
    return agent, None


def _probe_ordered_prefix(
    factory: AgentFactory, guard: AgentLifetimeGuard, record: HandRecord, seed: int
) -> list[str]:
    """Per seat, a fresh agent replaying the same ordered observations must agree."""
    failures: list[str] = []
    hand_number = record.initial_state.match.hand_number
    for seat in (1, 2, 3, 4):
        context = SeatContext(seat=seat, team=team_of_position(seat), hand_number=hand_number)
        agent, error = _fresh(factory, guard, context, f"seed {seed} pos{seat}")
        if agent is None:
            failures.append(str(error))
            continue
        for observation, chosen in seat_observations(record, seat):
            wire = Observation.from_json(observation.to_json())
            try:
                choice = agent.act(wire)
            except Exception as exc:
                failures.append(f"seed {seed} pos{seat} move {wire.move_number}: raised {exc!r}")
                break
            if choice != chosen:
                failures.append(
                    f"seed {seed} pos{seat} move {wire.move_number}: replayed agent chose "
                    f"{choice!r}, in-hand agent chose {chosen!r}"
                )
                break
    return failures


def _probe_stateless(
    factory: AgentFactory, guard: AgentLifetimeGuard, record: HandRecord, seed: int
) -> list[str]:
    """Stricter contract: a fresh agent given only the latest observation must agree."""
    failures: list[str] = []
    hand_number = record.initial_state.match.hand_number
    for seat in (1, 2, 3, 4):
        context = SeatContext(seat=seat, team=team_of_position(seat), hand_number=hand_number)
        for observation, chosen in seat_observations(record, seat):
            label = f"seed {seed} pos{seat} move {observation.move_number}"
            agent, error = _fresh(factory, guard, context, label)
            if agent is None:
                failures.append(str(error))
                return failures
            try:
                choice = agent.act(Observation.from_json(observation.to_json()))
            except Exception as exc:
                failures.append(f"{label}: raised {exc!r}")
                continue
            if choice != chosen:
                failures.append(
                    f"{label}: stateless probe chose {choice!r}, in-hand agent chose {chosen!r}"
                )
    return failures
