"""ASSO protocol — versioned per-seat views and action wire format (P03).

Protocol ``asso-protocol-0.1.0`` (ADR-0005) for rules ``scopone-0.1.0``:

- :func:`observe` builds a seat's :class:`Observation` (own hand, table,
  public piles/scores, ordered public history, position and legal actions);
  it never exposes another seat's hand, a seed or RNG state;
- :class:`Observation` round-trips through strict canonical JSON;
- actions travel as canonical ids (``7D:3C+4S`` / ``7D:-``) or as the rules
  §10 wire object, both parsed strictly.

Depends only on :mod:`asso.engine` and the standard library.
"""

from __future__ import annotations

from .actions import action_from_wire, action_id, action_to_wire, parse_action_id
from .errors import ActionIdError, ProtocolError, ProtocolVersionError
from .observation import (
    PROTOCOL_VERSION,
    Observation,
    PublicMove,
    observe,
    validate_observation,
)

__all__ = [
    "PROTOCOL_VERSION",
    "ActionIdError",
    "Observation",
    "ProtocolError",
    "ProtocolVersionError",
    "PublicMove",
    "action_from_wire",
    "action_id",
    "action_to_wire",
    "observe",
    "parse_action_id",
    "validate_observation",
]
