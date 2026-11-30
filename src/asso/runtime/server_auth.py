"""Static bearer-token authentication for the REST server.

No external identity service, no token store: the operator sets a token
explicitly (flag or ``ASSO_API_TOKEN`` env var) or the server refuses to
start. Comparison is constant-time. The token is never logged, printed or
returned in any response.
"""

from __future__ import annotations

import hmac
import os

ENV_VAR = "ASSO_API_TOKEN"


class ApiKeyAuth:
    """Single static bearer token (ADR-0008). `token` is never logged."""

    def __init__(self, token: str) -> None:
        if not isinstance(token, str) or not token:
            raise ValueError("API token must be a non-empty string")
        self._token = token

    @classmethod
    def from_env(cls) -> ApiKeyAuth:
        token = os.environ.get(ENV_VAR, "")
        if not token:
            raise ValueError(
                f"no API token provided: pass --token or set {ENV_VAR} (see `asso serve --help`)"
            )
        return cls(token)

    def verify(self, authorization_header: str | None) -> bool:
        if authorization_header is None:
            return False
        parts = authorization_header.split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer":
            return False
        # constant-time compare of the raw values
        return hmac.compare_digest(parts[1].encode("utf-8"), self._token.encode("utf-8"))

    def token_hint(self) -> str:
        """Non-secret diagnostic: last 4 chars, never the raw token."""
        return "***" + self._token[-4:] if len(self._token) >= 4 else "***"
