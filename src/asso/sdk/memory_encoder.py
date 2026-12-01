"""Public-memory encoder ``asso-memory@0.1.0`` (PRD §4 P09, ADR-0011).

The canonical encoder (``asso-canonical@0.1.0``) does not encode *who*
played *what*: it sees the table, the two team piles and the hand sizes, but
the order and authorship of the public history are lost. This encoder is the
versioned "memoria pubblica" of P09: every row is the canonical row followed
by a **public-memory block** derived only from ``observation.history``.

Layout (``MEMORY_FEATURE_DIM`` = 257 + 160 = 417 values):

==============  ===  ====================================================
block           dim  meaning
==============  ===  ====================================================
canonical       257  exactly :func:`asso.sdk.encoder.encode` (unchanged)
played_by:self   40  1.0 if I played the card earlier in this hand
played_by:next   40  ... the seat playing after me
played_by:partner 40 ... my partner
played_by:prev   40  ... the seat playing before me
==============  ===  ====================================================

Seats are relative to the observer (same convention as the canonical
encoder). The memory block is a pure function of the public history, which
the protocol validates against the observation, so the encoder inherits the
non-interference guarantee: two engine states with the same observation
yield identical rows. It is **stateless** — memory lives in the observation,
never in an agent object — so state separation per seat and hand (ADR-0005)
is unchanged and the runtime can compute it without arbitrary Python.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from typing import Any, Final

from asso.engine import DECK_IDS, Action
from asso.protocol import Observation

from .encoder import (
    CARD_INDEX,
    ENCODER_NAME,
    ENCODER_VERSION,
    FEATURE_NAMES,
    RELATIVE_SEATS,
    EncodedBatch,
    EncoderError,
    encode_action,
    encode_state,
    encoder_spec_digest,
)

MEMORY_ENCODER_NAME: Final[str] = "asso-memory"
MEMORY_ENCODER_VERSION: Final[str] = "0.1.0"
MEMORY_ENCODER_ID: Final[str] = f"{MEMORY_ENCODER_NAME}@{MEMORY_ENCODER_VERSION}"

MEMORY_BLOCK_NAMES: Final[tuple[str, ...]] = tuple(
    f"played_by:{seat}:{card_id}" for seat in RELATIVE_SEATS for card_id in DECK_IDS
)
MEMORY_FEATURE_NAMES: Final[tuple[str, ...]] = (*FEATURE_NAMES, *MEMORY_BLOCK_NAMES)
MEMORY_FEATURE_DIM: Final[int] = len(MEMORY_FEATURE_NAMES)


def memory_block(observation: Observation) -> tuple[float, ...]:
    """The 160 public-memory features (cards played per relative seat)."""
    seat = observation.seat
    block = [0.0] * (len(RELATIVE_SEATS) * len(DECK_IDS))
    for move in observation.history:
        offset = (move.position - seat) % 4
        card = move.action.card
        index = offset * len(DECK_IDS) + CARD_INDEX[card.id]
        if block[index] != 0.0:  # pragma: no cover - protocol rejects repeated cards
            raise EncoderError(f"card {card.id} played twice in the public history")
        block[index] = 1.0
    return tuple(block)


def encode_memory_batch(
    observation: Observation, actions: Sequence[Action] | None = None
) -> EncodedBatch:
    """Encode N candidates with the memory block (default: every legal action)."""
    candidates = observation.legal_actions if actions is None else tuple(actions)
    if len(set(candidates)) != len(candidates):
        raise EncoderError("duplicate candidate actions in batch")
    state = encode_state(observation)
    memory = memory_block(observation)
    rows = tuple((*state, *encode_action(observation, action), *memory) for action in candidates)
    return EncodedBatch(
        action_ids=tuple(action.action_id for action in candidates),
        rows=rows,
        encoder=MEMORY_ENCODER_ID,
        width=MEMORY_FEATURE_DIM,
    )


def memory_encoder_spec() -> dict[str, Any]:
    """Machine-readable spec; it embeds the canonical spec digest it extends."""
    return {
        "name": MEMORY_ENCODER_NAME,
        "version": MEMORY_ENCODER_VERSION,
        "dim": MEMORY_FEATURE_DIM,
        "dtype": "float32",
        "extends": f"{ENCODER_NAME}@{ENCODER_VERSION}",
        "extends_spec_sha256": encoder_spec_digest(),
        "card_order": list(DECK_IDS),
        "relative_seats": list(RELATIVE_SEATS),
        "features": list(MEMORY_FEATURE_NAMES),
    }


def memory_encoder_spec_digest() -> str:
    """SHA-256 of the canonical JSON of :func:`memory_encoder_spec` (pinned by tests)."""
    payload = json.dumps(memory_encoder_spec(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


__all__ = [
    "MEMORY_BLOCK_NAMES",
    "MEMORY_ENCODER_ID",
    "MEMORY_ENCODER_NAME",
    "MEMORY_ENCODER_VERSION",
    "MEMORY_FEATURE_DIM",
    "MEMORY_FEATURE_NAMES",
    "encode_memory_batch",
    "memory_block",
    "memory_encoder_spec",
    "memory_encoder_spec_digest",
]
