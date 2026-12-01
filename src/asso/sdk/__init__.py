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
- :func:`check_agent`: conformance kit;
- :mod:`asso.sdk.baselines` — Random/Greedy/Classic reference agents
  (``asso-baselines-0.1.0``, P04) with documented heuristics and
  seed-controlled randomness;
- :mod:`asso.sdk.memory_encoder` — public-memory encoder
  ``asso-memory@0.1.0`` (canonical row + cards played per relative seat,
  P09; stateless, derived from the public history only);
- :func:`compare_paired` — development paired comparison of two factories
  (``asso-paired-dev-0.1.0``, P04; the official statistical protocol is P10).

The engine does not depend on the SDK; the SDK does not depend on a runtime.
``.asso`` export belongs to the runtime/format step (P05).
"""

from __future__ import annotations

from .adapter import RECORD_VERSION, HandRecord, MatchRecord, MultiAgentAdapter, record_from_actions
from .agent import Agent, AgentError, AgentFactory, AgentLifetimeGuard, SeatContext
from .baselines import (
    BASELINE_NAMES,
    BASELINES_VERSION,
    CLASSIC_WEIGHTS,
    RNG_VERSION,
    BaselineRandom,
    ClassicAgent,
    GreedyAgent,
    RandomAgent,
    baseline_factory,
    classic_factory,
    derive_seed,
    greedy_factory,
    random_factory,
    safe_classic_weights,
)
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
from .memory_encoder import (
    MEMORY_ENCODER_ID,
    MEMORY_ENCODER_NAME,
    MEMORY_ENCODER_VERSION,
    MEMORY_FEATURE_DIM,
    MEMORY_FEATURE_NAMES,
    encode_memory_batch,
    memory_block,
    memory_encoder_spec,
    memory_encoder_spec_digest,
)
from .paired import (
    COMPARISON_VERSION,
    ORIENTATIONS,
    Orientation,
    PairedComparison,
    PairedHand,
    compare_paired,
)
from .replay import seat_observations, verify_record

__all__ = [
    "BASELINES_VERSION",
    "BASELINE_NAMES",
    "CLASSIC_WEIGHTS",
    "COMPARISON_VERSION",
    "ENCODER_NAME",
    "ENCODER_VERSION",
    "FEATURE_DIM",
    "FEATURE_NAMES",
    "MEMORY_ENCODER_ID",
    "MEMORY_ENCODER_NAME",
    "MEMORY_ENCODER_VERSION",
    "MEMORY_FEATURE_DIM",
    "MEMORY_FEATURE_NAMES",
    "ORIENTATIONS",
    "RECORD_VERSION",
    "RNG_VERSION",
    "Agent",
    "AgentError",
    "AgentFactory",
    "AgentLifetimeGuard",
    "BaselineRandom",
    "ClassicAgent",
    "ConformanceReport",
    "EncodedBatch",
    "EncoderError",
    "GreedyAgent",
    "HandRecord",
    "MatchRecord",
    "MultiAgentAdapter",
    "Orientation",
    "PairedComparison",
    "PairedHand",
    "RandomAgent",
    "SeatContext",
    "baseline_factory",
    "check_agent",
    "classic_factory",
    "compare_paired",
    "derive_seed",
    "encode",
    "encode_action",
    "encode_batch",
    "encode_memory_batch",
    "encode_state",
    "encoder_spec",
    "encoder_spec_digest",
    "greedy_factory",
    "memory_block",
    "memory_encoder_spec",
    "memory_encoder_spec_digest",
    "random_factory",
    "record_from_actions",
    "safe_classic_weights",
    "seat_observations",
    "verify_record",
]
