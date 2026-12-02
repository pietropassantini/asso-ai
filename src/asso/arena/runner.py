"""The dedicated arena runner (separate process from the API).

One runner process polls the persistent queue, claims a job (commit before
any computation), executes it — strict P05 validation for uploads, a whole
P10 tournament for tournament jobs — while heartbeating the lease, then
finalizes job state, report, anchor and audit in a single transaction.
Worker claim/finalization stays private to the runner: there is no public
HTTP path to claim or finalize jobs.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import os
from typing import Any

from asso.bench.errors import BenchError

from .auth import Actor
from .config import ArenaConfig
from .database import session_scope
from .editions import anchor_of, edition_operation_lock
from .errors import (
    ArenaError,
    EditionBusy,
    HashMismatch,
    IsolationUnavailable,
    LedgerDivergence,
)
from .execution import (
    RosterEntry,
    TournamentOutcome,
    execute_tournament_async,
    run_validation,
)
from .job_service import ClaimedJob, JobService
from .models import (
    Entrant,
    ExecutionClass,
    JobStatus,
    JobType,
    LedgerAnchor,
    Tournament,
    TournamentMode,
)
from .tournament_service import TournamentService

logger = logging.getLogger(__name__)


class ArenaRunner:
    """Executes validation and tournament jobs with configurable concurrency."""

    def __init__(self, config: ArenaConfig, worker_id: str | None = None) -> None:
        self._config = config
        self._worker_id = worker_id or f"runner-{os.getpid()}"
        self._actor = Actor.system_runner(self._worker_id)
        self._stopping = asyncio.Event()
        self._semaphore = asyncio.Semaphore(max(1, config.runner_concurrency))

    @property
    def worker_id(self) -> str:
        return self._worker_id

    async def run_forever(self) -> None:
        """Poll the queue until stopped (intended entry point of the process)."""
        logger.info(
            "arena runner %s starting (concurrency=%d)",
            self._worker_id,
            self._config.runner_concurrency,
        )
        while not self._stopping.is_set():
            try:
                await self.expire_stale()
                processed = await self.process_next()
            except Exception:
                logger.exception("runner loop error")
                processed = None
            if processed is None:
                await asyncio.sleep(self._config.runner_poll_interval_seconds)
        logger.info("arena runner %s stopped", self._worker_id)

    def stop(self) -> None:
        self._stopping.set()

    async def expire_stale(self) -> list[Any]:
        async with session_scope(self._config.database_url) as session:
            service = JobService(session, self._config)
            return await service.expire_stale()

    async def process_next(self) -> str | None:
        """Claim and run one job; returns the processed job id (or None)."""
        claim = await self._claim_any()
        if claim is None:
            return None
        async with self._semaphore:
            return await self._run_claim(claim)

    async def _claim_any(self) -> ClaimedJob | None:
        async with session_scope(self._config.database_url) as session:
            service = JobService(session, self._config)
            return await service.claim_next(worker_id=self._worker_id)

    async def _run_claim(self, claim: ClaimedJob) -> str:
        if claim.job_type == JobType.VALIDATION:
            await self._run_validation(claim)
        else:
            await self._run_tournament(claim)
        return claim.job_id

    # --- validation jobs -------------------------------------------------

    async def _run_validation(self, claim: ClaimedJob) -> None:
        # Load the bytes inside the claim transaction (hash re-verified).
        async with session_scope(self._config.database_url) as session:
            result = await session.get(Entrant, claim.entity_id)
            if result is None:
                await self._fail(claim, f"entrant {claim.entity_id} disappeared")
                return
            package_bytes = bytes(result.package_bytes)
            recorded = result.package_sha256
            if hashlib.sha256(package_bytes).hexdigest() != recorded:
                await self._fail(claim, f"hash mismatch for entrant {claim.entity_id}")
                return
        outcome = await asyncio.to_thread(run_validation, package_bytes)
        if outcome.isolation_unavailable:
            # Infrastructure failure: the entrant is NOT rejected; fail closed.
            await self._fail(claim, outcome.reason or "strict isolation unavailable")
            return
        async with session_scope(self._config.database_url) as session:
            from .entrant_service import EntrantService

            jobs = JobService(session, self._config)
            entrants = EntrantService(session, self._config)
            try:
                await entrants.apply_validation_result(
                    actor=self._actor,
                    entrant_id=claim.entity_id,
                    valid=outcome.valid,
                    manifest=outcome.manifest,
                    reason=outcome.reason,
                    job_id=claim.job_id,
                )
                await jobs.finalize(
                    job_id=claim.job_id,
                    lease_token=claim.lease_token,
                    status=JobStatus.COMPLETED if outcome.valid else JobStatus.FAILED,
                    error=outcome.reason,
                    audit={"job_type": "validation", "entity_id": claim.entity_id},
                    actor=self._actor,
                )
            except ArenaError as exc:
                logger.warning("validation finalize conflict for %s: %s", claim.job_id, exc)
                await session.rollback()

    # --- tournament jobs ---------------------------------------------------

    async def _run_tournament(self, claim: ClaimedJob) -> None:
        async with session_scope(self._config.database_url) as session:
            tournament = await session.get(Tournament, claim.entity_id)
            if tournament is None:
                await self._fail(claim, f"tournament {claim.entity_id} disappeared")
                return
            roster = [
                RosterEntry(
                    entrant_id=entry["entrant_id"],
                    label=entry["label"],
                    package_sha256=entry["package_sha256"],
                )
                for entry in (tournament.roster or [])
            ]
            packages: dict[str, bytes] = {}
            for entry in roster:
                entrant = await session.get(Entrant, entry.entrant_id)
                if entrant is None:
                    await self._fail(claim, f"entrant {entry.entrant_id} disappeared")
                    return
                packages[entry.entrant_id] = bytes(entrant.package_bytes)
            for entry in roster:
                if hashlib.sha256(packages[entry.entrant_id]).hexdigest() != entry.package_sha256:
                    await self._fail(claim, f"package hash mismatch: {entry.label}")
                    return
            mode = tournament.mode
            distributions = tournament.distributions
            execution_class = tournament.execution_class
            sizing_reference = tournament.sizing_reference
            edition_id = tournament.edition_id
        # Claim committed; computation happens outside any transaction.
        if execution_class == ExecutionClass.OFFICIAL and edition_id is not None:
            # ADR-0013: one official operation per edition at a time. The lock
            # spans the anchor read, every ledger mutation and the finalize
            # commit, so two pending official tournaments on one edition cannot
            # interleave and no anchor write can escape.
            async with edition_operation_lock(self._config.database_url, edition_id):
                await self._execute_claimed(
                    claim,
                    roster,
                    packages,
                    mode,
                    distributions,
                    execution_class,
                    sizing_reference,
                    edition_id,
                )
            return
        await self._execute_claimed(
            claim,
            roster,
            packages,
            mode,
            distributions,
            execution_class,
            sizing_reference,
            edition_id,
        )

    async def _execute_claimed(
        self,
        claim: ClaimedJob,
        roster: list[RosterEntry],
        packages: dict[str, bytes],
        mode: TournamentMode,
        distributions: int,
        execution_class: ExecutionClass,
        sizing_reference: str | None,
        edition_id: str | None,
    ) -> None:
        anchor: tuple[str, int] | None = None
        if execution_class == ExecutionClass.OFFICIAL and edition_id is not None:
            # Read the anchor *inside* the edition lock, immediately before use.
            async with session_scope(self._config.database_url) as session:
                anchor = await anchor_of(session, edition_id)
        heartbeat = asyncio.create_task(self._heartbeat_loop(claim))
        try:
            outcome = await execute_tournament_async(
                mode=mode,
                distributions=distributions,
                execution_class=execution_class,
                roster=roster,
                packages=packages,
                sizing_reference=sizing_reference,
                anchor=anchor,
                config=self._config,
                edition_id=edition_id,
                progress=self._log_progress,
            )
        except IsolationUnavailable as exc:
            heartbeat.cancel()
            await self._fail(claim, str(exc))
            await self._fail_tournament(claim.entity_id, str(exc))
            return
        except HashMismatch as exc:
            heartbeat.cancel()
            await self._fail(claim, str(exc))
            await self._fail_tournament(claim.entity_id, str(exc))
            return
        except EditionBusy as exc:
            heartbeat.cancel()
            await self._interrupt(claim, str(exc))
            await self._fail_tournament(claim.entity_id, str(exc))
            return
        except LedgerDivergence as exc:
            # The ledger and its DB anchor disagree: never start or re-run
            # automatically, hand the edition to operator reconciliation.
            heartbeat.cancel()
            await self._interrupt(claim, str(exc))
            await self._fail_tournament(
                claim.entity_id,
                f"operator reconciliation required: {exc}",
            )
            return
        except BenchError as exc:
            heartbeat.cancel()
            message = f"{type(exc).__name__}: {exc}"
            if "already run on holdout" in message or "was not frozen" in message:
                # The holdout claim is consumed: never re-run automatically.
                await self._interrupt(claim, message)
                await self._fail_tournament(claim.entity_id, message)
                return
            await self._fail(claim, message)
            await self._fail_tournament(claim.entity_id, message)
            return
        finally:
            heartbeat.cancel()
            with contextlib.suppress(BaseException):
                await heartbeat
        await self._persist_outcome(claim, outcome, edition_id)

    async def _persist_outcome(
        self, claim: ClaimedJob, outcome: TournamentOutcome, edition_id: str | None
    ) -> None:
        """Report, tournament state, anchor and audit in one transaction."""
        async with session_scope(self._config.database_url) as session:
            jobs = JobService(session, self._config)
            tournaments = TournamentService(session, self._config)
            tournament = await session.get(Tournament, claim.entity_id)
            if tournament is None:  # pragma: no cover - deleted mid-run
                logger.error("tournament %s vanished before finalize", claim.entity_id)
                return
            try:
                await tournaments.complete(
                    actor=self._actor,
                    tournament=tournament,
                    job=await jobs.get_job(claim.job_id),
                    report_payload=outcome.report,
                    verification=outcome.verification,
                )
                if outcome.new_anchor is not None and edition_id is not None:
                    head, seq = outcome.new_anchor
                    row = await session.get(LedgerAnchor, edition_id)
                    if row is None:
                        row = LedgerAnchor(edition_id=edition_id, head=head, seq=seq)
                        session.add(row)
                    else:
                        row.head = head
                        row.seq = seq
                    await session.flush()
                await jobs.finalize(
                    job_id=claim.job_id,
                    lease_token=claim.lease_token,
                    status=JobStatus.COMPLETED,
                    audit={
                        "job_type": "tournament",
                        "results_digest": outcome.report.get("results_digest"),
                        "certified": outcome.certified,
                        "forfeits": len(
                            (outcome.report.get("operational") or {}).get("forfeit_audit", [])
                        ),
                        "edition_id": edition_id,
                    },
                    actor=self._actor,
                )
            except ArenaError as exc:
                logger.warning("tournament finalize conflict for %s: %s", claim.job_id, exc)
                await session.rollback()

    async def _heartbeat_loop(self, claim: ClaimedJob) -> None:
        interval = self._config.heartbeat_interval_seconds
        while True:
            await asyncio.sleep(interval)
            try:
                async with session_scope(self._config.database_url) as session:
                    service = JobService(session, self._config)
                    alive = await service.heartbeat(claim.job_id, claim.lease_token)
                if not alive:
                    logger.warning("lease lost for job %s", claim.job_id)
            except Exception:
                logger.exception("heartbeat failed for job %s", claim.job_id)

    async def _fail(self, claim: ClaimedJob, message: str) -> None:
        async with session_scope(self._config.database_url) as session:
            jobs = JobService(session, self._config)
            try:
                await jobs.finalize(
                    job_id=claim.job_id,
                    lease_token=claim.lease_token,
                    status=JobStatus.FAILED,
                    error=message,
                    audit={"job_type": claim.job_type.value, "entity_id": claim.entity_id},
                    actor=self._actor,
                )
            except ArenaError as exc:
                logger.warning("failed finalize for job %s: %s", claim.job_id, exc)
                await session.rollback()

    async def _interrupt(self, claim: ClaimedJob, message: str) -> None:
        async with session_scope(self._config.database_url) as session:
            jobs = JobService(session, self._config)
            try:
                await jobs.finalize(
                    job_id=claim.job_id,
                    lease_token=claim.lease_token,
                    status=JobStatus.INTERRUPTED,
                    error=message,
                    audit={
                        "job_type": claim.job_type.value,
                        "entity_id": claim.entity_id,
                        "interrupted": True,
                    },
                    actor=self._actor,
                )
            except ArenaError as exc:
                logger.warning("interrupted finalize for job %s: %s", claim.job_id, exc)
                await session.rollback()

    async def _fail_tournament(self, tournament_id: str, message: str) -> None:
        async with session_scope(self._config.database_url) as session:
            tournaments = TournamentService(session, self._config)
            tournament = await session.get(Tournament, tournament_id)
            if tournament is None:  # pragma: no cover - deleted mid-run
                return
            await tournaments.fail(actor=self._actor, tournament=tournament, reason=message)

    def _log_progress(self, done: int, total: int) -> None:
        if done == total or done % 25 == 0:
            logger.info("tournament progress: %d/%d distributions", done, total)


async def requeue_expired_jobs(config: ArenaConfig) -> list[Any]:
    """Standalone requeue pass (usable by an operator or the runner loop)."""
    runner = ArenaRunner(config)
    return await runner.expire_stale()


def main(argv: list[str] | None = None) -> int:
    """Entry point of the dedicated runner process (``python -m asso.arena.runner``)."""
    import argparse
    from dataclasses import replace
    from pathlib import Path

    parser = argparse.ArgumentParser(description="ASSO Arena runner")
    parser.add_argument("--database-url", default=None, help="Override ARENA_DATABASE_URL")
    parser.add_argument("--storage-dir", default=None, help="Override ARENA_STORAGE_DIR")
    parser.add_argument("--concurrency", type=int, default=None)
    parser.add_argument("--poll-interval", type=float, default=None)
    parser.add_argument("--once", action="store_true", help="Process at most one job, then exit")
    parser.add_argument("--log-level", default="info")
    args = parser.parse_args(argv)

    config = ArenaConfig.from_env()
    overrides: dict[str, object] = {}
    if args.database_url:
        overrides["database_url"] = args.database_url
    if args.storage_dir:
        overrides["storage_dir"] = Path(args.storage_dir)
    if args.concurrency is not None:
        overrides["runner_concurrency"] = args.concurrency
    if args.poll_interval is not None:
        overrides["runner_poll_interval_seconds"] = args.poll_interval
    if overrides:
        config = replace(config, **overrides)  # type: ignore[arg-type]

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    runner = ArenaRunner(config)

    async def _run() -> int:
        if args.once:
            await runner.expire_stale()
            await runner.process_next()
            return 0
        await runner.run_forever()
        return 0

    return asyncio.run(_run())


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = ["ArenaRunner", "main", "requeue_expired_jobs"]
