"""ASSO SDK — agent interface, canonical encoder, multi-agent adapter (P03).

- :class:`Agent` / :data:`AgentFactory`: an agent maps an observation to a
  canonical action id; a fresh agent is created per seat and per hand;
- :mod:`asso.sdk.encoder`: official encoder ``asso-canonical@0.1.0``
  (observation + candidate action -> 257 finite floats, batched over N moves);
- :class:`MultiAgentAdapter`: plays hands/matches through the engine, never
  substitutes a fallback move; :class:`AgentLifetimeGuard` rejects any agent
  object issued twice across seats or hands;
- :class:`HandRecord`, :func:`verify_record`, :func:`seat_observations`:
  replayable logs and per-seat decision traces;
- :func:`check_agent`: conformance kit.

The engine does not depend on the SDK; the SDK does not depend on a runtime.
``.asso`` export belongs to the runtime/format step (P05).
"""

from __future__ import annotations

from .adapter import RECORD_VERSION, HandRecord, MatchRecord, MultiAgentAdapter, record_from_actions
from .agent import Agent, AgentError, AgentFactory, AgentLifetimeGuard, SeatContext
from .conformance import ConformanceReport, check_agent
from .encoder import (
    ENCODER_NAME,
    ENCODER_VERSION,
    FEATURE_DIM,
    FEATURE_NAMES,
    EncodedBatch,
    EncoderError,
    encode,
    encode_action,
    encode_batch,
    encode_state,
    encoder_spec,
    encoder_spec_digest,
)
from .replay import seat_observations, verify_record

__all__ = [
    "ENCODER_NAME",
    "ENCODER_VERSION",
    "FEATURE_DIM",
    "FEATURE_NAMES",
    "RECORD_VERSION",
    "Agent",
    "AgentError",
    "AgentFactory",
    "AgentLifetimeGuard",
    "ConformanceReport",
    "EncodedBatch",
    "EncoderError",
    "HandRecord",
    "MatchRecord",
    "MultiAgentAdapter",
    "SeatContext",
    "check_agent",
    "encode",
    "encode_action",
    "encode_batch",
    "encode_state",
    "encoder_spec",
    "encoder_spec_digest",
    "record_from_actions",
    "seat_observations",
    "verify_record",
]
