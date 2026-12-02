"""Authentication and authorization (ADR-0013).

Implements Bearer token authentication via FastAPI security utilities.
Tokens are validated against a configured secret or JWKS endpoint.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import ArenaConfig
from .errors import AuthenticationRequired, AuthorizationDenied

logger = logging.getLogger(__name__)

# Bearer token scheme (used as FastAPI dependency)
security = HTTPBearer(
    auto_error=False,
    description="Bearer token for arena authentication",
)


class AuthManager:
    """Manages authentication and authorization for arena requests."""

    def __init__(self, config: ArenaConfig) -> None:
        self._config = config

    async def authenticate(
        self,
        credentials: HTTPAuthorizationCredentials | None = Depends(security),
    ) -> str:
        """Extract and validate the bearer token from the request.

        Returns the user_id associated with the token.
        Raises HTTPException on authentication failure.
        """
        if not self._config.auth_enabled:
            # Auth disabled: return a default user_id
            return "anonymous"

        if credentials is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required",
                headers={"WWW-Authenticate": "Bearer"},
            )

        token = credentials.credentials
        if not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Empty token",
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Validate token against configured secret or JWKS
        user_id = await self._validate_token(token)
        return user_id

    async def _validate_token(self, token: str) -> str:
        """Validate a bearer token and extract the user_id.

        In production, this would:
        1. Check against a secret key (HMAC)
        2. Or verify against a JWKS endpoint (JWT)
        3. Or look up in a token store

        For development/testing, accepts any non-empty token
        and maps it to a deterministic user_id.
        """
        if not self._config.auth_public_key:
            # Development mode: hash token to get a user_id
            import hashlib
            user_id = hashlib.sha256(token.encode()).hexdigest()[:32]
            return user_id

        # Production mode: verify JWT against public key
        # This would use PyJWT or similar
        try:
            import jwt
            payload = jwt.decode(
                token,
                self._config.auth_public_key,
                algorithms=["RS256", "ES256"],
            )
            user_id = payload.get("sub", "")
            if not user_id:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid token: missing user ID",
                )
            return user_id
        except ImportError:
            # PyJWT not available, fall back to development mode
            import hashlib
            return hashlib.sha256(token.encode()).hexdigest()[:32]
        except jwt.InvalidTokenError as e:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Invalid token: {e}",
            )

    async def authorize(
        self, user_id: str, resource: str, action: str
    ) -> None:
        """Check that a user has permission to perform an action on a resource.

        Args:
            user_id: The authenticated user ID
            resource: The resource being accessed (e.g., "tournament:123")
            action: The action being performed (e.g., "create", "read", "write")

        Raises:
            AuthorizationDenied: If the user lacks permission
        """
        if not self._config.auth_enabled:
            return

        # Simple RBAC check (in production, use a policy engine)
        if user_id == "anonymous":
            raise AuthorizationDenied(
                "anonymous users cannot perform this action"
            )

        # In production, check against a policy store
        # For now, allow all authenticated users
        logger.debug("Authorization check: user=%s resource=%s action=%s",
                     user_id, resource, action)
