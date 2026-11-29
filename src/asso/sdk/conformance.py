"""Agent conformance kit (PRD §2 SDK: "test di conformità").

:func:`check_agent` plays seeded hands with the agent under test on every
seat (clone) and reports — instead of raising — every protocol violation:

- the agent raised, returned a non-string or an action id that is not legal;
- the factory shared an agent object across seats or hands;
- (``require_deterministic``) replaying the same seeded hand produced a
  different action log, or a fresh agent given the same observation after a
  JSON round-trip chose a different action — i.e. the decision depended on
  something other than the observation.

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
from .agent import AgentError, AgentFactory, SeatContext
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
) -> ConformanceReport:
    """Run the conformance checks on `factory` for each deal seed."""
    failures: list[str] = []
    hands = 0
    decisions = 0
    for seed in seeds:
        state = deal_hand(random.Random(seed))
        try:
            record = MultiAgentAdapter.clone(factory).play_hand(state)
        except AgentError as exc:
            failures.append(f"seed {seed}: {exc}")
            continue
        hands += 1
        decisions += len(record.action_ids)
        verify_record(record)
        if not require_deterministic:
            continue
        try:
            again = MultiAgentAdapter.clone(factory).play_hand(state)
        except AgentError as exc:
            failures.append(f"seed {seed} (repeat): {exc}")
            continue
        if again.action_ids != record.action_ids:
            failures.append(f"seed {seed}: repeated hand produced a different action log")
        failures.extend(_probe_fresh_agents(factory, record, seed))
    return ConformanceReport(hands_played=hands, decisions=decisions, failures=tuple(failures))


def _probe_fresh_agents(factory: AgentFactory, record: HandRecord, seed: int) -> list[str]:
    """A fresh agent fed the round-tripped observation must pick the same action."""
    failures: list[str] = []
    hand_number = record.initial_state.match.hand_number
    for seat in (1, 2, 3, 4):
        for observation, chosen in seat_observations(record, seat):
            wire = Observation.from_json(observation.to_json())
            context = SeatContext(seat=seat, team=team_of_position(seat), hand_number=hand_number)
            try:
                choice = factory(context).act(wire)
            except Exception as exc:
                failures.append(f"seed {seed} pos{seat} move {wire.move_number}: raised {exc!r}")
                continue
            if choice != chosen:
                failures.append(
                    f"seed {seed} pos{seat} move {wire.move_number}: fresh agent chose "
                    f"{choice!r}, in-hand agent chose {chosen!r}"
                )
    return failures
