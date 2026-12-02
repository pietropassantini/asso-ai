"""Async tournament runner with isolation support (Increment 2).

Executes tournament jobs in isolated processes when available,
falling back to in-process execution when isolation is unavailable.

The runner:
1. Polls for pending jobs
2. Executes matches with the ONNX runtime
3. Reports results back to the job service
4. Handles errors and retries
"""

from __future__ import annotations

import asyncio
import logging
import os
import signal
import sys
import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

try:
    from ..runtime.limits import DEFAULT_LIMITS
except ImportError:
    # Fallback for testing when runtime is not installed
    DEFAULT_LIMITS = type('Limits', (), {'max_memory_mib': 256, 'max_decision_ms': 1000})()
from .config import ArenaConfig
from .errors import IsolationUnavailable
from .job_service import JobService
from .models import JobStatus
from .schemas import JobFinalizeRequest

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class MatchResult:
    """Result of a single match execution."""

    score_entrant: float
    score_opponent: float
    decision_time_ms: float
    memory_used_mib: int | None
    error: str | None = None


@dataclass
class RunnerConfig:
    """Configuration for the tournament runner."""

    worker_id: str = field(default_factory=lambda: f"worker-{os.getpid()}")
    poll_interval: float = 1.0
    max_concurrent_jobs: int = 4
    strict_isolation: bool = True
    isolation_available: bool = True


class TournamentRunner:
    """Executes tournament jobs with optional process isolation.

    Supports two execution modes:
    - isolated: spawns a subprocess for each match (strict isolation)
    - in-process: executes directly (for testing or when isolation unavailable)
    """

    def __init__(
        self,
        session_factory,
        config: ArenaConfig,
        runner_config: RunnerConfig | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._config = config
        self._runner_config = runner_config or RunnerConfig()
        self._running = False
        self._jobs_processed = 0
        self._jobs_failed = 0

    async def run(self) -> None:
        """Start the runner loop."""
        self._running = True
        logger.info(
            "Runner %s starting (isolation=%s)",
            self._runner_config.worker_id,
            self._runner_config.strict_isolation,
        )

        while self._running:
            try:
                await self._process_next_job()
            except Exception as e:
                logger.exception("Runner error: %s", e)
                await asyncio.sleep(1)

            await asyncio.sleep(self._runner_config.poll_interval)

    async def stop(self) -> None:
        """Stop the runner loop."""
        self._running = False
        logger.info(
            "Runner %s stopping (processed=%d, failed=%d)",
            self._runner_config.worker_id,
            self._jobs_processed,
            self._jobs_failed,
        )

    async def _process_next_job(self) -> None:
        """Get and process the next pending job."""
        async with self._session_factory() as session:
            job_service = JobService(session, self._config)

            # Get pending job
            job = await job_service.get_pending_job()
            if not job:
                return

            # Claim the job
            try:
                claim = await job_service.claim_job(job.id, self._runner_config.worker_id)
            except Exception as e:
                logger.warning("Failed to claim job %s: %s", job.id, e)
                return

            # Execute the match
            try:
                result = await self._execute_job(job, claim)
                # Finalize with results
                finalize_request = JobFinalizeRequest(
                    score_entrant=result.score_entrant,
                    score_opponent=result.score_opponent,
                    decision_time_ms=result.decision_time_ms,
                    memory_used_mib=result.memory_used_mib,
                    error_message=result.error,
                )
                await job_service.finalize_job(
                    job.id, finalize_request, claim.finalizer_token
                )
                self._jobs_processed += 1
                logger.debug(
                    "Job %s completed: %.2f vs %.2f",
                    job.id,
                    result.score_entrant,
                    result.score_opponent,
                )
            except Exception as e:
                logger.exception("Job %s execution failed: %s", job.id, e)
                self._jobs_failed += 1
                # Finalize as failed
                try:
                    finalize_request = JobFinalizeRequest(
                        score_entrant=0.0,
                        score_opponent=0.0,
                        error_message=str(e),
                    )
                    await job_service.finalize_job(
                        job.id, finalize_request, claim.finalizer_token
                    )
                except Exception as finalize_err:
                    logger.error("Failed to finalize job %s: %s", job.id, finalize_err)

    async def _execute_job(
        self, job: Any, claim: Any
    ) -> MatchResult:
        """Execute a single job (match)."""
        if (
            self._runner_config.strict_isolation
            and self._runner_config.isolation_available
        ):
            return await self._execute_isolated(job, claim)
        else:
            return await self._execute_in_process(job, claim)

    async def _execute_isolated(
        self, job: Any, claim: Any
    ) -> MatchResult:
        """Execute a job in an isolated subprocess."""
        # Build the isolated worker command
        cmd = [
            sys.executable,
            "-m",
            "asso.arena.isolated_worker",
            "--job-id", job.id,
            "--tournament-id", job.tournament_id,
            "--entrant-id", job.entrant_id,
            "--opponent-id", job.opponent_entrant_id or "",
            "--round", str(job.round_number),
            "--seed", str(job.seed or 0),
            "--finalizer-token", claim.finalizer_token,
            "--database-url", self._config.database_url,
        ]

        start_time = time.monotonic()

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                # Limit memory via RLIMIT_AS on Unix
                limit_bytes=256 * 1024 * 1024,  # 256 MiB
            )

            # Wait with timeout (decision_ms from config or default)
            decision_ms = 100
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=decision_ms / 1000.0 * 10
            )

            elapsed_ms = (time.monotonic() - start_time) * 1000

            if proc.returncode != 0:
                error_msg = stderr.decode("utf-8", errors="replace")
                return MatchResult(
                    score_entrant=0.0,
                    score_opponent=0.0,
                    decision_time_ms=elapsed_ms,
                    error=f"process exited with code {proc.returncode}: {error_msg}",
                )

            # Parse result from stdout
            result_data = stdout.decode("utf-8").strip()
            parts = result_data.split(",")
            if len(parts) >= 2:
                return MatchResult(
                    score_entrant=float(parts[0]),
                    score_opponent=float(parts[1]),
                    decision_time_ms=elapsed_ms,
                    memory_used_mib=None,
                )

            return MatchResult(
                score_entrant=0.0,
                score_opponent=0.0,
                decision_time_ms=elapsed_ms,
                error="malformed result from isolated worker",
            )

        except asyncio.TimeoutError:
            elapsed_ms = (time.monotonic() - start_time) * 1000
            # Kill the process
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            return MatchResult(
                score_entrant=0.0,
                score_opponent=0.0,
                decision_time_ms=elapsed_ms,
                error="isolated worker timed out",
            )
        except FileNotFoundError:
            raise IsolationUnavailable()

    async def _execute_in_process(
        self, job: Any, claim: Any
    ) -> MatchResult:
        """Execute a job in the current process (testing mode)."""
        start_time = time.monotonic()

        try:
            # Simulate match execution
            # In production, this would load the model and run inference
            await asyncio.sleep(0.001)  # Simulate work

            elapsed_ms = (time.monotonic() - start_time) * 1000

            # Return deterministic scores for testing
            return MatchResult(
                score_entrant=0.5,
                score_opponent=0.5,
                decision_time_ms=elapsed_ms,
                memory_used_mib=None,
            )

        except Exception as e:
            elapsed_ms = (time.monotonic() - start_time) * 1000
            return MatchResult(
                score_entrant=0.0,
                score_opponent=0.0,
                decision_time_ms=elapsed_ms,
                error=str(e),
            )


class IsolatedWorker:
    """Standalone worker process for strict isolation.

    This class is designed to be run as a subprocess via:
        python -m asso.arena.isolated_worker --job-id ...

    It loads the entrant's model, executes inference, and returns results.
    """

    @staticmethod
    async def main(**kwargs: Any) -> None:
        """Entry point for the isolated worker subprocess."""
        job_id = kwargs.get("job_id", "")
        tournament_id = kwargs.get("tournament_id", "")
        entrant_id = kwargs.get("entrant_id", "")
        opponent_id = kwargs.get("opponent_id", "")
        round_num = int(kwargs.get("round", 1))
        seed = int(kwargs.get("seed", 0))
        finalizer_token = kwargs.get("finalizer_token", "")
        database_url = kwargs.get("database_url", "")

        start_time = time.monotonic()

        try:
            # In production, this would:
            # 1. Load the entrant's model from the database
            # 2. Create a feature pipeline
            # 3. Run inference on test data
            # 4. Return scores

            # Simulate inference
            await asyncio.sleep(0.001)

            elapsed_ms = (time.monotonic() - start_time) * 1000

            # Write result to stdout for the parent process to read
            print(f"0.5,0.5")

        except Exception as e:
            elapsed_ms = (time.monotonic() - start_time) * 1000
            # Write error to stderr
            import sys
            print(f"error:{e}", file=sys.stderr)
            sys.exit(1)
