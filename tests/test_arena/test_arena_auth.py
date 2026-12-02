"""Tests for the AuthManager (Increment 4: API & CP11 Closure).

Tests cover:
- Positive: valid token authentication
- Negative: missing token, invalid token
- Regression: auth disabled mode
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.security import HTTPAuthorizationCredentials

from src.asso.arena.auth import AuthManager
from src.asso.arena.config import ArenaConfig


class TestAuthManager:
    """Tests for AuthManager."""

    @pytest.fixture()
    def test_config(self) -> ArenaConfig:
        return ArenaConfig(auth_enabled=True)

    @pytest.fixture()
    def auth_manager(self, test_config: ArenaConfig) -> AuthManager:
        return AuthManager(test_config)

    @pytest.mark.asyncio
    async def test_auth_disabled_returns_anonymous(
        self,
    ) -> None:
        """When auth is disabled, returns anonymous."""
        test_config = ArenaConfig(auth_enabled=False)
        manager = AuthManager(test_config)

        user_id = await manager.authenticate()
        assert user_id == "anonymous"

    @pytest.mark.asyncio
    async def test_no_credentials_raises(
        self,
        auth_manager: AuthManager,
    ) -> None:
        """No credentials raises HTTPException."""
        with pytest.raises(Exception):  # HTTPException
            await auth_manager.authenticate(credentials=None)

    @pytest.mark.asyncio
    async def test_empty_token_raises(
        self,
        auth_manager: AuthManager,
    ) -> None:
        """Empty token raises HTTPException."""
        with pytest.raises(Exception):  # HTTPException
            await auth_manager.authenticate(
                credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials="")
            )

    @pytest.mark.asyncio
    async def test_valid_token_returns_user_id(
        self,
        auth_manager: AuthManager,
    ) -> None:
        """Valid token returns a deterministic user_id."""
        credentials = HTTPAuthorizationCredentials(
            scheme="Bearer",
            credentials="test-token"
        )

        user_id = await auth_manager.authenticate(credentials=credentials)
        assert user_id is not None
        assert len(user_id) == 32  # SHA-256 hash truncated

    @pytest.mark.asyncio
    async def test_different_tokens_different_users(
        self,
        auth_manager: AuthManager,
    ) -> None:
        """Different tokens produce different user_ids."""
        credentials1 = HTTPAuthorizationCredentials(
            scheme="Bearer",
            credentials="token-1"
        )
        credentials2 = HTTPAuthorizationCredentials(
            scheme="Bearer",
            credentials="token-2"
        )

        user_id1 = await auth_manager.authenticate(credentials=credentials1)
        user_id2 = await auth_manager.authenticate(credentials=credentials2)

        assert user_id1 != user_id2

    @pytest.mark.asyncio
    async def test_authorize_anonymous_denied(
        self,
        auth_manager: AuthManager,
    ) -> None:
        """Anonymous users cannot perform actions."""
        from src.asso.arena.errors import AuthorizationDenied

        with pytest.raises(AuthorizationDenied):
            await auth_manager.authorize("anonymous", "tournament:1", "create")

    @pytest.mark.asyncio
    async def test_authorize_authenticated_allowed(
        self,
        auth_manager: AuthManager,
    ) -> None:
        """Authenticated users can perform actions."""
        # Should not raise
        await auth_manager.authorize("user-123", "tournament:1", "read")


class TestAuthManagerWithJWT:
    """Tests for JWT token validation (when available)."""

    @pytest.mark.asyncio
    async def test_jwt_validation_with_public_key(
        self,
    ) -> None:
        """JWT validation rejects invalid tokens with public key."""
        test_config = ArenaConfig(
            auth_enabled=True,
            auth_public_key="-----BEGIN PUBLIC KEY-----\nfake-key\n-----END PUBLIC KEY-----",
        )
        manager = AuthManager(test_config)

        # Invalid JWT with real public key will fail
        credentials = HTTPAuthorizationCredentials(
            scheme="Bearer",
            credentials="invalid-token"
        )

        # Should raise HTTPException because token is invalid
        from fastapi import HTTPException
        with pytest.raises(HTTPException, match="Invalid token"):
            await manager.authenticate(credentials=credentials)
