"""Real bench execution for arena jobs (P10 scheduling, reporting, verification).

Development tournaments run :func:`asso.bench.runner.run_bench` on the public
development namespace and build the report with logs. Official tournaments
follow the P10 official lifecycle: ``BenchPlan`` frozen and claimed in a
per-edition :class:`~asso.bench.ledger.HoldoutLedger` on local persistent
storage, holdout seeds from a key file that never touches DB/API/repo, and
``run_holdout``. Every report is verified with
:func:`asso.bench.report.verify_report`; the published ``certified`` state is
exactly the verifier's.

Models always execute through ``open_package_entrant(..., isolation="strict")``
inside an :class:`~contextlib.ExitStack`, one isolated worker process per
model for the whole execution. When strict isolation is unavailable the job
fails closed (:class:`~asso.arena.errors.IsolationUnavailable`); the arena
never silently degrades.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from asso.bench.errors import BenchError
from asso.bench.ledger import GENESIS, BenchPlan, HoldoutLedger
from asso.bench.official import run_holdout
from asso.bench.protocol import OFFICIAL_PROTOCOL, OFFICIAL_PROTOCOL_DIGEST
from asso.bench.report import build_report, verify_report
from asso.bench.runner import Entrant as BenchEntrant
from asso.bench.runner import open_package_entrant, run_bench
from asso.bench.seeds import generate_key, holdout_commitment, read_key, write_key
from asso.runtime.limits import DEFAULT_LIMITS
from asso.runtime.sandbox import IsolationUnavailable as RuntimeIsolationUnavailable
from asso.runtime.validate import validate_package

from .config import ArenaConfig
from .errors import HashMismatch, IsolationUnavailable, LedgerDivergence
from .models import ExecutionClass, TournamentMode

logger = logging.getLogger(__name__)

_ISOLATION_ERROR = "IsolationUnavailable"


@dataclass(frozen=True)
class RosterEntry:
    """One frozen roster slot (from the tournament snapshot)."""

    entrant_id: str
    label: str
    package_sha256: str


@dataclass(frozen=True)
class ValidationOutcome:
    valid: bool
    certified: bool
    manifest: dict[str, Any] | None
    reason: str | None
    isolation_unavailable: bool = False


@dataclass(frozen=True)
class TournamentOutcome:
    report: dict[str, Any]
    verification: dict[str, Any]
    certified: bool
    new_anchor: tuple[str, int] | None = None
    """(head, seq) to persist for official editions; None for development."""


def _shape_last_dim(shape: Any) -> int | None:
    """The declared input width from a P05 model shape (``["N", 257]``)."""
    if isinstance(shape, list) and shape:
        dim = shape[-1]
        if isinstance(dim, int) and dim > 0:
            return dim
    return None


def _shape_rank(shape: Any) -> int | None:
    if isinstance(shape, list) and shape:
        return len(shape)
    return None


def normalized_manifest(package: dict[str, Any]) -> dict[str, Any]:
    """Map the P05 validation summary to the registry's flat metadata fields.

    ``asso.runtime.validate.summary`` exposes the declared name at the top
    level and the model facts nested under ``model``; the entrant columns are
    flat (``manifest_name``, ``input_dim``, ``output_rank``, ``opset``).
    Review recheck of 5218536: the arena read a nonexistent ``manifest`` key,
    so validated entrants kept null metadata.
    """
    model = package.get("model")
    model = model if isinstance(model, dict) else {}
    return {
        "name": str(package.get("name") or ""),
        "input_dim": _shape_last_dim((model.get("input") or {}).get("shape")),
        "output_rank": _shape_rank((model.get("output") or {}).get("shape")),
        "opset": model.get("opset") if isinstance(model.get("opset"), int) else None,
    }


def run_validation(package_bytes: bytes) -> ValidationOutcome:
    """Strict P05 smoke test (``validate_package(strict=True)``).

    Isolation unavailability is an infrastructure failure (fail closed,
    retryable), never a model rejection: the entrant stays pending.
    """
    try:
        report = validate_package(package_bytes, strict=True, limits=DEFAULT_LIMITS)
    except RuntimeIsolationUnavailable as exc:
        return ValidationOutcome(
            valid=False,
            certified=False,
            manifest=None,
            reason=f"{type(exc).__name__}: {exc}",
            isolation_unavailable=True,
        )
    if any(_ISOLATION_ERROR in error for error in report.errors):
        return ValidationOutcome(
            valid=False,
            certified=False,
            manifest=None,
            reason="strict isolation unavailable during validation",
            isolation_unavailable=True,
        )
    manifest: dict[str, Any] | None = None
    if report.package is not None:
        manifest = normalized_manifest(report.package)
    return ValidationOutcome(
        valid=report.valid,
        certified=report.certified,
        manifest=manifest,
        reason=None if report.valid else "; ".join(report.errors),
    )


def edition_storage(config: ArenaConfig, edition_id: str) -> Path:
    """The per-edition local persistent storage directory."""
    return Path(config.storage_dir) / "editions" / edition_id


def ensure_holdout_key(config: ArenaConfig, edition_id: str) -> bytes:
    """The edition's holdout key: generated once, kept on local storage only."""
    directory = edition_storage(config, edition_id)
    directory.mkdir(parents=True, exist_ok=True)
    key_path = directory / "holdout.key"
    if not key_path.exists():
        write_key(key_path, generate_key())
    return read_key(key_path)


def open_ledger(config: ArenaConfig, edition_id: str) -> HoldoutLedger:
    """The single per-edition P10 ledger file (chain verified on load)."""
    directory = edition_storage(config, edition_id)
    directory.mkdir(parents=True, exist_ok=True)
    return HoldoutLedger(directory / "holdout-ledger.jsonl")


def check_anchor(ledger: HoldoutLedger, anchor: tuple[str, int] | None) -> None:
    """The ledger file and the DB anchor must describe the same chain head.

    The two are written by different transactions (the ledger file first, the
    PostgreSQL anchor after), so every combination that cannot be explained by
    a committed run is a divergence and blocks automatic starts
    (operator reconciliation, ADR-0013):

    - fresh ledger + no anchor (or a genesis anchor) → the first run may start;
    - **populated ledger + missing/genesis anchor** → the ledger advanced and
      the DB never committed (crash between the two writes): refuse;
    - anchored head/seq != ledger head/seq (including a removed or truncated
      file) → refuse;
    - empty ledger + a non-genesis anchor → refuse (the file lost history).
    """
    anchored_head, anchored_seq = (GENESIS, 0) if anchor is None else anchor
    ledger_seq = len(ledger.entries) - 1
    if ledger_seq < 0:
        if anchored_head != GENESIS or anchored_seq != 0:
            raise LedgerDivergence(
                f"the ledger file is empty but the DB anchor is "
                f"{anchored_head[:12]}… (seq {anchored_seq})"
            )
        return
    if anchored_head == GENESIS and anchored_seq == 0:
        raise LedgerDivergence(
            f"the ledger already holds {len(ledger.entries)} entr(y/ies) "
            f"(head {ledger.head[:12]}…) but the DB anchor is still at genesis: "
            "a run was written to the ledger without a committed DB anchor"
        )
    if ledger.head != anchored_head or ledger_seq != anchored_seq:
        raise LedgerDivergence(
            f"ledger head {ledger.head[:12]}… (seq {ledger_seq}) "
            f"does not match the DB anchor {anchored_head[:12]}… (seq {anchored_seq})"
        )


def open_roster(
    roster: list[RosterEntry], packages: dict[str, bytes], stack: ExitStack
) -> list[BenchEntrant]:
    """Open every frozen entrant once, strict isolation, hashes re-verified."""
    entrants: list[BenchEntrant] = []
    for entry in roster:
        data = packages.get(entry.entrant_id)
        if data is None:
            raise HashMismatch(entry.entrant_id)
        entrants.append(open_package_entrant(data, entry.label, stack, isolation="strict"))
    return entrants


def execute_tournament(
    *,
    mode: TournamentMode,
    distributions: int,
    execution_class: ExecutionClass,
    roster: list[RosterEntry],
    packages: dict[str, bytes],
    sizing_reference: str | None,
    anchor: tuple[str, int] | None,
    config: ArenaConfig,
    edition_id: str | None,
    progress: Callable[[int, int], None] | None = None,
) -> TournamentOutcome:
    """Run one whole tournament and verify its report (blocking; thread it)."""
    with ExitStack() as stack:
        try:
            bench_entrants = open_roster(roster, packages, stack)
        except RuntimeIsolationUnavailable as exc:
            raise IsolationUnavailable(str(exc)) from exc
        if execution_class == ExecutionClass.OFFICIAL:
            if edition_id is None:
                raise IsolationUnavailable("official tournaments need an edition")
            key = ensure_holdout_key(config, edition_id)
            try:
                ledger = open_ledger(config, edition_id)
            except BenchError as exc:
                raise LedgerDivergence(f"ledger file unreadable ({exc})") from exc
            check_anchor(ledger, anchor)
            plan = BenchPlan(
                protocol_digest=OFFICIAL_PROTOCOL_DIGEST,
                mode=mode.value,
                distributions=distributions,
                holdout_commitment=holdout_commitment(key),
                entrants=tuple((entry.label, entry.package_sha256) for entry in roster),
                sizing_reference=sizing_reference or "",
            )
            try:
                ledger.freeze_plan(plan)
            except BenchError:
                if not ledger.plan_registered(plan.digest()):
                    raise
                # Restart window: the plan is already frozen, not yet claimed.
                logger.info("plan %s already frozen (restart window)", plan.digest()[:12])
            report = run_holdout(
                plan,
                bench_entrants,
                key=key,
                ledger=ledger,
                logs=True,
                progress=progress,
            )
            verification = verify_report(report, key=key, ledger=ledger)
            new_anchor = (ledger.head, len(ledger.entries) - 1)
            return TournamentOutcome(
                report=report,
                verification=verification,
                certified=bool(verification.get("certified", False)),
                new_anchor=new_anchor,
            )
        run = run_bench(
            bench_entrants,
            mode=mode.value,
            namespace="development",
            distributions=distributions,
            protocol=OFFICIAL_PROTOCOL,
            progress=progress,
        )
        report = build_report(run, logs=True)
        verification = verify_report(report)
        return TournamentOutcome(
            report=report,
            verification=verification,
            certified=bool(verification.get("certified", False)),
        )


async def execute_tournament_async(
    **kwargs: Any,
) -> TournamentOutcome:
    """Threaded wrapper so heartbeats can proceed during the blocking run."""
    return await asyncio.to_thread(execute_tournament, **kwargs)


__all__ = [
    "RosterEntry",
    "TournamentOutcome",
    "ValidationOutcome",
    "check_anchor",
    "edition_storage",
    "ensure_holdout_key",
    "execute_tournament",
    "execute_tournament_async",
    "normalized_manifest",
    "open_ledger",
    "open_roster",
    "run_validation",
]
