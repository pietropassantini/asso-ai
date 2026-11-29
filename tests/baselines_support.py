"""Shared helpers for the P04 baseline tests: crafted mid-hand positions.

:func:`crafted_position` builds a fully valid engine state whose acting seat
holds exactly ``hand``, the table is ``table`` and the public piles are as
given (or auto-filled); the remaining deck cards fill the other seats so
every §12 invariant holds. The observation is then built by the real
protocol path with an *empty* history — a legal suffix view, since a hand
loaded mid-way has no earlier public log (ADR-0005).

The acting seat plays moves ``seat, seat+4, ...`` (hand 1: dealer pos 4,
pos 1 opens), so with ``10 - len(hand)`` of its cards already played the
current move number is ``4 * (10 - len(hand)) + seat`` — e.g. a 1-card hand
on seat 4 is move 40, the last move of the smazzata.
"""

from __future__ import annotations

from collections.abc import Iterable

from asso.engine import (
    CANONICAL_DECK,
    MOVES_PER_HAND,
    POSITIONS,
    Card,
    GameState,
    HandState,
    MatchState,
    moves_played_by,
)
from asso.engine.state import Team
from asso.protocol import Observation, observe

DEFAULT_DEALER = 4  # hand 1 (rules §11.3): pos 1 opens, moves run 1,2,3,4…


def crafted_position(
    *,
    seat: int,
    hand: Iterable[str],
    table: Iterable[str] = (),
    pile_a: Iterable[str] | None = None,
    pile_b: Iterable[str] | None = None,
    scope: tuple[int, int] = (0, 0),
    last_capturing: Team | None = None,
) -> Observation:
    """Observation for the acting `seat` of a crafted mid-hand position.

    `pile_a`/`pile_b` are the two public captured piles; when omitted they
    are auto-filled deterministically (canonical order, first half / second
    half of the cards that remain after the other seats). Explicit piles
    must have exactly the size the §12 partition forces.
    """
    if seat not in POSITIONS:
        raise ValueError(f"seat must be 1..4, got {seat!r}")
    hand_cards = _cards(hand)
    table_cards = _sorted_cards(table)
    explicit_a = _sorted_cards(pile_a) if pile_a is not None else None
    explicit_b = _sorted_cards(pile_b) if pile_b is not None else None
    used = set(hand_cards) | set(table_cards)
    if len(used) != len(hand_cards) + len(table_cards):
        raise ValueError("crafted position repeats a card")
    for explicit in (explicit_a, explicit_b):
        if explicit is not None and set(explicit) & used:
            raise ValueError("crafted pile re-uses a hand or table card")
        if explicit is not None:
            used.update(explicit)

    move_number = 4 * (10 - len(hand_cards)) + seat
    if not 1 <= move_number <= MOVES_PER_HAND:
        raise ValueError(f"hand of {len(hand_cards)} cards on seat {seat} has no valid move")
    expected_sizes = {
        position: 10 - moves_played_by(position, move_number) for position in POSITIONS
    }
    if expected_sizes[seat] != len(hand_cards):
        raise ValueError(
            f"seat {seat} must hold {expected_sizes[seat]} cards at move {move_number}, "
            f"got {len(hand_cards)}"
        )

    leftover = _sorted_cards(card.id for card in CANONICAL_DECK if card not in used)
    hands: list[tuple[Card, ...]] = []
    cursor = 0
    for position in POSITIONS:
        if position == seat:
            hands.append(hand_cards)
            continue
        size = expected_sizes[position]
        if cursor + size > len(leftover):
            raise ValueError("crafted piles leave too few cards for the other seats")
        hands.append(tuple(leftover[cursor : cursor + size]))
        cursor += size
    rest = tuple(leftover[cursor:])
    expected_total = (
        40
        - len(hand_cards)
        - len(table_cards)
        - sum(expected_sizes[position] for position in POSITIONS if position != seat)
    )
    if explicit_a is not None or explicit_b is not None:
        final_a = explicit_a or ()
        final_b = explicit_b or ()
        if rest:
            raise ValueError("crafted piles leave cards unassigned")
        if len(final_a) + len(final_b) != expected_total:
            raise ValueError(
                f"crafted piles must hold exactly {expected_total} cards, "
                f"got {len(final_a)} + {len(final_b)}"
            )
    else:
        split = (len(rest) + 1) // 2
        final_a = rest[:split]
        final_b = rest[split:]

    state = GameState(
        match=MatchState(hand_number=1),
        hand=HandState(
            dealer=DEFAULT_DEALER,
            turn=seat,
            move_number=move_number,
            hands=(hands[0], hands[1], hands[2], hands[3]),
            table=table_cards,
            captured=(final_a, final_b),
            scope=scope,
            last_capturing_team=last_capturing,
        ),
    )
    state.validate()
    return observe(state, seat, ())


def _cards(card_ids: Iterable[str]) -> tuple[Card, ...]:
    ids = tuple(card_ids)
    if len(set(ids)) != len(ids):
        raise ValueError("crafted position repeats a card id")
    return tuple(Card.from_id(card_id) for card_id in ids)


def _sorted_cards(card_ids: Iterable[str]) -> tuple[Card, ...]:
    return tuple(sorted(_cards(card_ids), key=lambda card: card.sort_key))
