"""HTTP error hierarchy for the REST server (fail-closed, no silent fallback)."""

from __future__ import annotations


class ServerError(Exception):
    """An error an HTTP handler can render as a deterministic HTTP response."""

    def __init__(self, code: str, status: int, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message

    def to_dict(self) -> dict[str, object]:
        return {"error": {"code": self.code, "message": self.message}}


def make_error(code: str, status: int, message: str) -> ServerError:
    return ServerError(code, status, message)


class AuthError(ServerError):
    def __init__(self, message: str = "authentication required") -> None:
        super().__init__("authentication_failed", 401, message)


class NotFoundError(ServerError):
    def __init__(self, message: str) -> None:
        super().__init__("not_found", 404, message)


class ConflictError(ServerError):
    def __init__(self, message: str) -> None:
        super().__init__("conflict", 409, message)


class PayloadTooLargeError(ServerError):
    def __init__(self, message: str) -> None:
        super().__init__("payload_too_large", 413, message)


class QuotaExceededError(ServerError):
    def __init__(self, message: str) -> None:
        super().__init__("quota_exceeded", 429, message)


class InvalidRequestError(ServerError):
    def __init__(self, message: str) -> None:
        super().__init__("invalid_request", 400, message)


class IllegalActionError(ServerError):
    def __init__(self, message: str) -> None:
        super().__init__("illegal_action", 422, message)


class StateError(ServerError):
    def __init__(self, code: str, status: int, message: str) -> None:
        super().__init__(code, status, message)
