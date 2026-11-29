"""Shared helpers for the P03 protocol/SDK tests.

Random mid-hand positions are produced with the fully specified LCG of
``tests/engine_support.py``, so pinned digests are platform independent.
"""

from __future__ import annotations

from dataclasses import replace

from asso.engine import POSITIONS, GameState, apply_action, deal_hand, legal_actions
from asso.protocol import Observation, PublicMove
from asso.sdk import Agent, SeatContext
from tests.engine_support import LcgRandom


def random_position(
    rng: LcgRandom, moves: int, *, hand_number: int = 1
) -> tuple[GameState, tuple[PublicMove, ...]]:
    """Deal a hand and play `moves` uniformly random legal moves, recording history."""
    state = deal_hand(rng, hand_number=hand_number)
    history: list[PublicMove] = []
    for _ in range(moves):
        legal = legal_actions(state)
        result = apply_action(state, legal[rng.randrange(len(legal))])
        history.append(PublicMove.from_event(result.event))
        state = result.state
    return state, tuple(history)


def redistribute_hidden(state: GameState, seat: int, rng: LcgRandom) -> GameState:
    """Same public information and same hand for `seat`; other hands re-dealt at random.

    Hand sizes are preserved, so the result is a valid engine state that
    differs from `state` only in information hidden from `seat`.
    """
    hand = state.hand
    others = [position for position in POSITIONS if position != seat]
    hidden = [card for position in others for card in hand.hand_of(position)]
    rng.shuffle(hidden)
    hands = list(hand.hands)
    cursor = 0
    for position in others:
        size = len(hand.hand_of(position))
        hands[position - 1] = tuple(hidden[cursor : cursor + size])
        cursor += size
    new_hand = replace(hand, hands=(hands[0], hands[1], hands[2], hands[3]))
    new_state = replace(state, hand=new_hand)
    new_state.validate()
    return new_state


class FirstLegalAgent(Agent):
    """Deterministic test agent: always the first legal action (canonical order)."""

    def act(self, observation: Observation) -> str:
        return observation.legal_action_ids[0]


class LastLegalAgent(Agent):
    """Deterministic test agent: always the last legal action."""

    def act(self, observation: Observation) -> str:
        return observation.legal_action_ids[-1]


def first_legal(_context: SeatContext) -> Agent:
    return FirstLegalAgent()


def last_legal(_context: SeatContext) -> Agent:
    return LastLegalAgent()
