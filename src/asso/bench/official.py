"""Official flows: development pilot and the registered holdout run."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from .errors import BenchError
from .ledger import BenchPlan, HoldoutLedger
from .protocol import OFFICIAL_PROTOCOL, BenchProtocol, require_official
from .report import build_report
from .runner import Entrant, Mode, run_bench
from .seeds import key_commitment


def run_pilot(
    entrants: Sequence[Entrant],
    *,
    mode: Mode = "clone",
    distributions: int | None = None,
    protocol: BenchProtocol = OFFICIAL_PROTOCOL,
    logs: bool = False,
    progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Pilot on public development seeds (PRD §5: 1000 distributions by default).

    The report carries, per clone pair, the preregistered sizing
    (``required_distributions``) used to freeze a holdout plan.
    """
    count = protocol.pilot_distributions if distributions is None else distributions
    run = run_bench(
        entrants,
        mode=mode,
        namespace="development",
        distributions=count,
        protocol=protocol,
        progress=progress,
    )
    return build_report(run, logs=logs)


def run_holdout(
    plan: BenchPlan,
    entrants: Sequence[Entrant],
    *,
    key: bytes,
    ledger: HoldoutLedger,
    logs: bool = True,
    progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Run a frozen plan on the reserved holdout seeds and record it (once)."""
    require_official(OFFICIAL_PROTOCOL)
    if plan.protocol_digest != OFFICIAL_PROTOCOL.digest():
        raise BenchError("the plan does not use the frozen official protocol")
    if key_commitment(key) != plan.key_commitment:
        raise BenchError("the holdout key does not match the plan commitment")
    plan.check_entrants(entrants)
    plan_digest = ledger.authorize_run(plan)
    run = run_bench(
        entrants,
        mode=plan.mode,
        namespace="holdout",
        distributions=plan.distributions,
        key=key,
        protocol=OFFICIAL_PROTOCOL,
        progress=progress,
    )
    report = build_report(run, logs=logs, plan_digest=plan_digest)
    ledger.record_run(plan, report)
    return report


__all__ = ["run_holdout", "run_pilot"]
