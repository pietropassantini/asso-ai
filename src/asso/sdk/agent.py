"""Agent interface (PRD §2 SDK).

An agent maps an :class:`~asso.protocol.Observation` to the canonical id of
one of its legal actions. Agents never see the engine state.

Model state is separated per seat and per hand (PRD §2): orchestrators
(:class:`~asso.sdk.adapter.MultiAgentAdapter`) never reuse an agent object
across seats or hands — they call an :data:`AgentFactory` once per
``(seat, hand)`` with a :class:`SeatContext`. Shared, read-only resources
(model weights, lookup tables) may be captured by the factory; per-decision
memory lives in the agent instance and dies with the hand.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass

from asso.engine.state import Team
from asso.protocol import Observation


@dataclass(frozen=True, slots=True)
class SeatContext:
    """Public context given to a factory when a fresh agent is created."""

    seat: int
    team: Team
    hand_number: int


class Agent(ABC):
    """Base class of every SDK agent."""

    @abstractmethod
    def act(self, observation: Observation) -> str:
        """Return the canonical id of one action in ``observation.legal_action_ids``."""

    def on_hand_end(self, observation: Observation) -> None:  # noqa: B027 - optional hook
        """Receive the final (hand-over) observation of the hand. Default: ignore."""


AgentFactory = Callable[[SeatContext], Agent]
"""Creates a fresh :class:`Agent` for one seat of one hand."""


class AgentError(Exception):
    """An agent broke the protocol: raised, returned a non-id or an illegal action.

    The orchestrator never substitutes a fallback move (PRD §5); it reports
    the seat, the move and the reason so that a tournament can apply its
    published technical-forfeit rule.
    """

    def __init__(self, seat: int, move_number: int, reason: str) -> None:
        super().__init__(f"agent at pos{seat}, move {move_number}: {reason}")
        self.seat = seat
        self.move_number = move_number
        self.reason = reason
