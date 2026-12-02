"""Arena-specific errors and HTTP status mapping (ADR-0013, PRD §5)."""

from __future__ import annotations

from http import HTTPStatus


class ArenaError(Exception):
    """Base error for arena domain failures."""

    def __init__(self, message: str, *, code: str | None = None) -> None:
        self.message = message
        self.code = code or "arena_error"
        super().__init__(self.message)


class EntrantNotFound(ArenaError):
    def __init__(self, entrant_id: str) -> None:
        super().__init__(f"entrant {entrant_id!r} not found", code="entrant_not_found")


class EntrantAlreadyActive(ArenaError):
    def __init__(self, entrant_id: str) -> None:
        super().__init__(f"entrant {entrant_id!r} is already active", code="entrant_already_active")


class EntrantValidationError(ArenaError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"entrant validation failed: {reason}", code="entrant_validation_error")


class EntrantRejected(ArenaError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"entrant rejected: {reason}", code="entrant_rejected")


class TournamentNotFound(ArenaError):
    def __init__(self, tournament_id: str) -> None:
        super().__init__(f"tournament {tournament_id!r} not found", code="tournament_not_found")


class TournamentAlreadyStarted(ArenaError):
    def __init__(self, tournament_id: str) -> None:
        super().__init__(
            f"tournament {tournament_id!r} already started", code="tournament_already_started"
        )


class TournamentConflict(ArenaError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"tournament conflict: {reason}", code="tournament_conflict")


class JobNotFound(ArenaError):
    def __init__(self, job_id: str) -> None:
        super().__init__(f"job {job_id!r} not found", code="job_not_found")


class JobAlreadyClaimed(ArenaError):
    def __init__(self, job_id: str) -> None:
        super().__init__(f"job {job_id!r} already claimed", code="job_already_claimed")


class JobLeaseExpired(ArenaError):
    def __init__(self, job_id: str) -> None:
        super().__init__(f"job {job_id!r} lease expired", code="job_lease_expired")


class JobInvalidFinalizer(ArenaError):
    def __init__(self, job_id: str) -> None:
        super().__init__(
            f"job {job_id!r} finalizer token mismatch", code="job_invalid_finalizer"
        )


class QuotaExceeded(ArenaError):
    def __init__(self, quota_name: str, limit: int, used: int) -> None:
        super().__init__(
            f"quota {quota_name!r} exceeded (limit={limit}, used={used})",
            code="quota_exceeded",
        )


class ArchiveTooLarge(ArenaError):
    def __init__(self, size: int, max_size: int) -> None:
        super().__init__(
            f"archive too large: {size} bytes (max {max_size})", code="archive_too_large"
        )


class ArchiveInvalid(ArenaError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"archive invalid: {reason}", code="archive_invalid")


class IsolationUnavailable(ArenaError):
    def __init__(self) -> None:
        super().__init__(
            "strict isolation is required but unavailable on this platform",
            code="isolation_unavailable",
        )


class AuthenticationRequired(ArenaError):
    def __init__(self) -> None:
        super().__init__("authentication required", code="authentication_required")


class AuthorizationDenied(ArenaError):
    def __init__(self, reason: str) -> None:
        super().__init__(f"authorization denied: {reason}", code="authorization_denied")


class RateLimitExceeded(ArenaError):
    def __init__(self) -> None:
        super().__init__("rate limit exceeded", code="rate_limit_exceeded")


def arena_error_response(error: ArenaError) -> dict[str, dict[str, str]]:
    """Format an ArenaError as the P06/P11 error envelope."""
    return {"error": {"code": error.code, "message": error.message}}


# HTTP status code mapping
_STATUS_MAP: type[HTTPStatus] | dict[type[ArenaError], int] = {
    ArenaError: 500,
    EntrantNotFound: 404,
    EntrantAlreadyActive: 409,
    EntrantValidationError: 400,
    EntrantRejected: 400,
    TournamentNotFound: 404,
    TournamentAlreadyStarted: 409,
    TournamentConflict: 409,
    JobNotFound: 404,
    JobAlreadyClaimed: 409,
    JobLeaseExpired: 409,
    JobInvalidFinalizer: 409,
    QuotaExceeded: 429,
    ArchiveTooLarge: 413,
    ArchiveInvalid: 400,
    IsolationUnavailable: 503,
    AuthenticationRequired: 401,
    AuthorizationDenied: 403,
    RateLimitExceeded: 429,
}


def status_for_error(error: ArenaError) -> int:
    """Return the HTTP status code for an ArenaError."""
    for cls, code in _STATUS_MAP.items():
        if isinstance(error, cls):
            return code
    return 500
