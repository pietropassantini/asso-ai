"""Arena domain errors and the HTTP status mapping (PRD §5, P06 envelope).

Every error carries a stable ``code`` used in the response envelope
``{"error": {"code": ..., "message": ...}}``.
"""

from __future__ import annotations


class ArenaError(Exception):
    """Base error for arena domain failures."""

    def __init__(self, message: str, *, code: str = "arena_error") -> None:
        self.message = message
        self.code = code
        super().__init__(self.message)


# --- Authentication / authorization (401 / 403) ---


class AuthenticationRequired(ArenaError):
    def __init__(self, reason: str = "authentication required") -> None:
        super().__init__(reason, code="authentication_required")


class AuthorizationDenied(ArenaError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason, code="authorization_denied")


# --- Entrants (404 / 409 / 413 / 429) ---


class EntrantNotFound(ArenaError):
    def __init__(self, entrant_id: str) -> None:
        super().__init__(f"entrant {entrant_id!r} not found", code="entrant_not_found")


class EntrantNotRegistrable(ArenaError):
    def __init__(self, entrant_id: str, reason: str) -> None:
        super().__init__(
            f"entrant {entrant_id!r} is not registrable: {reason}",
            code="entrant_not_registrable",
        )


class ArchiveTooLarge(ArenaError):
    def __init__(self, size: int, max_size: int) -> None:
        super().__init__(
            f"archive too large: {size} bytes (max {max_size})", code="archive_too_large"
        )


class BodyTooLarge(ArenaError):
    def __init__(self, size: int, max_size: int) -> None:
        super().__init__(
            f"request body too large: {size} bytes (max {max_size})", code="body_too_large"
        )


class ArchiveInvalid(ArenaError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"archive invalid: {reason}", code="archive_invalid")


class ValidationFailed(ArenaError):
    """A request that is well-formed HTTP but does not meet the contract (400)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason, code="validation_error")


class HashMismatch(ArenaError):
    def __init__(self, entrant_id: str) -> None:
        super().__init__(
            f"stored package bytes for entrant {entrant_id!r} fail the recorded SHA-256",
            code="package_hash_mismatch",
        )


# --- Tournaments (404 / 409 / 429) ---


class TournamentNotFound(ArenaError):
    def __init__(self, tournament_id: str) -> None:
        super().__init__(f"tournament {tournament_id!r} not found", code="tournament_not_found")


class TournamentConflict(ArenaError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"tournament conflict: {reason}", code="tournament_conflict")


class SnapshotConflict(ArenaError):
    def __init__(self, tournament_id: str) -> None:
        super().__init__(
            f"tournament {tournament_id!r} already started with a different snapshot",
            code="snapshot_conflict",
        )


class ResultsUnavailable(ArenaError):
    def __init__(self, tournament_id: str) -> None:
        super().__init__(
            f"tournament {tournament_id!r} has no published results",
            code="results_unavailable",
        )


class ReplayUnavailable(ArenaError):
    """P12: no replay for this tournament (not completed, holdout or no logs)."""

    def __init__(self, tournament_id: str, reason: str) -> None:
        super().__init__(
            f"tournament {tournament_id!r} has no public replay: {reason}",
            code="replay_unavailable",
        )


class PlayNotFound(ArenaError):
    def __init__(self, tournament_id: str, index: int) -> None:
        super().__init__(
            f"tournament {tournament_id!r} has no play #{index}",
            code="play_not_found",
        )


# --- Jobs (404 / 409) ---


class JobNotFound(ArenaError):
    def __init__(self, job_id: str) -> None:
        super().__init__(f"job {job_id!r} not found", code="job_not_found")


class JobLeaseExpired(ArenaError):
    def __init__(self, job_id: str) -> None:
        super().__init__(f"job {job_id!r} lease expired or revoked", code="job_lease_expired")


class JobAlreadyFinalized(ArenaError):
    def __init__(self, job_id: str) -> None:
        super().__init__(f"job {job_id!r} is already finalized", code="job_already_finalized")


# --- Quotas (429) ---


class QuotaExceeded(ArenaError):
    def __init__(self, quota_name: str, limit: int, used: int | None = None) -> None:
        suffix = "" if used is None else f" (used={used})"
        super().__init__(
            f"quota {quota_name!r} exceeded (limit={limit}){suffix}", code="quota_exceeded"
        )


class RateLimitExceeded(ArenaError):
    def __init__(self) -> None:
        super().__init__("rate limit exceeded", code="rate_limit_exceeded")


# --- Isolation / ledger (503 / 409) ---


class IsolationUnavailable(ArenaError):
    def __init__(self, detail: str = "strict isolation is unavailable on this platform") -> None:
        super().__init__(
            f"strict isolation is required but unavailable: {detail}",
            code="isolation_unavailable",
        )


class LedgerDivergence(ArenaError):
    def __init__(self, detail: str) -> None:
        super().__init__(
            f"holdout ledger diverges from the DB anchor: {detail}; operator "
            "reconciliation required (ADR-0013)",
            code="ledger_divergence",
        )


class EditionBusy(ArenaError):
    """Another official operation already holds the edition lock."""

    def __init__(self, edition_id: str) -> None:
        super().__init__(
            f"edition {edition_id!r} already has an official operation in progress; "
            "official operations are serialized per edition (ADR-0013)",
            code="edition_busy",
        )


class AdmissionRefused(ArenaError):
    """An official tournament does not meet the P10 admission contract."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"official admission refused: {reason}", code="admission_refused")


class HoldoutConsumed(ArenaError):
    def __init__(self, tournament_id: str) -> None:
        super().__init__(
            f"official holdout for tournament {tournament_id!r} was claimed and is consumed; "
            "no automatic re-run",
            code="holdout_consumed",
        )


# --- Editions (404) ---


class EditionNotFound(ArenaError):
    def __init__(self, edition_id: str) -> None:
        super().__init__(f"edition {edition_id!r} not found", code="edition_not_found")


def arena_error_body(error: ArenaError) -> dict[str, dict[str, str]]:
    """Format an ArenaError as the P06/P11 error envelope body."""
    return {"error": {"code": error.code, "message": error.message}}


# HTTP status mapping: specific classes first; the base class is the fallback.
_STATUS_MAP: dict[type[ArenaError], int] = {
    AuthenticationRequired: 401,
    AuthorizationDenied: 403,
    EntrantNotFound: 404,
    TournamentNotFound: 404,
    JobNotFound: 404,
    EditionNotFound: 404,
    PlayNotFound: 404,
    EntrantNotRegistrable: 409,
    TournamentConflict: 409,
    SnapshotConflict: 409,
    JobLeaseExpired: 409,
    JobAlreadyFinalized: 409,
    LedgerDivergence: 409,
    HoldoutConsumed: 409,
    EditionBusy: 409,
    AdmissionRefused: 409,
    ResultsUnavailable: 409,
    ReplayUnavailable: 409,
    ArchiveTooLarge: 413,
    BodyTooLarge: 413,
    QuotaExceeded: 429,
    RateLimitExceeded: 429,
    IsolationUnavailable: 503,
    ArchiveInvalid: 400,
    ValidationFailed: 400,
}


def status_for_error(error: ArenaError) -> int:
    """Return the HTTP status code for an ArenaError."""
    for cls, code in _STATUS_MAP.items():
        if isinstance(error, cls):
            return code
    return 500


__all__ = [
    "AdmissionRefused",
    "ArchiveInvalid",
    "ArchiveTooLarge",
    "ArenaError",
    "AuthenticationRequired",
    "AuthorizationDenied",
    "BodyTooLarge",
    "EditionBusy",
    "EditionNotFound",
    "EntrantNotFound",
    "EntrantNotRegistrable",
    "HashMismatch",
    "HoldoutConsumed",
    "IsolationUnavailable",
    "JobAlreadyFinalized",
    "JobLeaseExpired",
    "JobNotFound",
    "LedgerDivergence",
    "PlayNotFound",
    "QuotaExceeded",
    "RateLimitExceeded",
    "ReplayUnavailable",
    "ResultsUnavailable",
    "SnapshotConflict",
    "TournamentConflict",
    "TournamentNotFound",
    "ValidationFailed",
    "arena_error_body",
    "status_for_error",
]
