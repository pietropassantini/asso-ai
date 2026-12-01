"""ASSO official bench (P10, ADR-0012): frozen protocol, paired deals, ratings.

- :mod:`asso.bench.protocol` — preregistered protocol
  ``asso-bench-protocol-0.1.0`` (unit, design, inference, sizing, ratings,
  forfeit, budgets) pinned by digest;
- :mod:`asso.bench.seeds` — public development seeds and reserved holdout
  seeds (HMAC of a private key; only its commitment is published);
- :mod:`asso.bench.schedule` — paired distributions, 4 seat/dealer rotations
  x team swap, clone and balanced mixed tables;
- :mod:`asso.bench.runner` — entrants frozen by hash, isolated package
  execution under the protocol budgets, technical forfeits with audit;
- :mod:`asso.bench.stats` — block bootstrap CIs, sign-flip permutation test,
  Holm, sizing, Elo;
- :mod:`asso.bench.report` — report, digests, recomputation and replay;
- :mod:`asso.bench.ledger` — frozen plans and the hash-chained holdout ledger;
- :mod:`asso.bench.official` — development pilot and registered holdout run.
"""

from __future__ import annotations

from .errors import BenchError
from .ledger import BenchPlan, HoldoutLedger
from .official import run_holdout, run_pilot
from .protocol import (
    BENCH_PROTOCOL_VERSION,
    OFFICIAL_PROTOCOL,
    OFFICIAL_PROTOCOL_DIGEST,
    REPORT_VERSION,
    SCHEDULE_VERSION,
    BenchProtocol,
    require_official,
)
from .report import analyse, build_report, verify_report
from .runner import (
    BenchRun,
    Entrant,
    Play,
    baseline_entrant,
    custom_entrant,
    open_package_entrant,
    run_bench,
)
from .schedule import base_deal, clone_seatings, mixed_seatings, mixed_tables, rotated_deal
from .seeds import deal_seed, generate_key, holdout_commitment, holdout_seed, is_reserved

__all__ = [
    "BENCH_PROTOCOL_VERSION",
    "OFFICIAL_PROTOCOL",
    "OFFICIAL_PROTOCOL_DIGEST",
    "REPORT_VERSION",
    "SCHEDULE_VERSION",
    "BenchError",
    "BenchPlan",
    "BenchProtocol",
    "BenchRun",
    "Entrant",
    "HoldoutLedger",
    "Play",
    "analyse",
    "base_deal",
    "baseline_entrant",
    "build_report",
    "clone_seatings",
    "custom_entrant",
    "deal_seed",
    "generate_key",
    "holdout_commitment",
    "holdout_seed",
    "is_reserved",
    "mixed_seatings",
    "mixed_tables",
    "open_package_entrant",
    "require_official",
    "rotated_deal",
    "run_bench",
    "run_holdout",
    "run_pilot",
    "verify_report",
]
