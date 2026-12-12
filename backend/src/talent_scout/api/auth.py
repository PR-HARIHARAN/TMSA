"""Supabase JWT authentication (JWKS and legacy HS256) with anonymous quota awareness."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Annotated, Any
from uuid import UUID

import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient

from talent_scout.api.errors import APIError
from talent_scout.config import Settings

_BEARER = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedUser:
    """Verified Supabase user identity extracted from a JWT."""

    user_id: UUID
    is_anonymous: bool
    role: str
    daily_run_limit: int


class JWTVerifier:
    """Verifies Supabase JWTs using JWKS (with caching) or legacy HS256 shared secret."""

    def __init__(self, settings: Settings) -> None:
        self.mode = settings.supabase_jwt_mode
        self.audience = settings.supabase_jwt_audience
        self.secret = settings.supabase_jwt_secret.get_secret_value().strip()
        self.supabase_url = settings.supabase_url.strip().rstrip("/")
        self._jwk_client: PyJWKClient | None = None

        if self.mode == "jwks" and self.supabase_url:
            jwks_url = f"{self.supabase_url}/auth/v1/.well-known/jwks.json"
            self._jwk_client = PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)

    def verify_token_sync(self, token: str) -> AuthenticatedUser:
        """Decode and validate a bearer JWT synchronously (run in thread when fetching JWKS)."""
        try:
            if self.mode == "hs256":
                if not self.secret:
                    raise APIError(
                        status_code=500,
                        code="auth_misconfigured",
                        message="SUPABASE_JWT_SECRET is not configured for hs256 mode.",
                    )
                claims: dict[str, Any] = jwt.decode(
                    token,
                    self.secret,
                    algorithms=["HS256"],
                    audience=self.audience,
                )
            else:
                if self._jwk_client is None:
                    raise APIError(
                        status_code=500,
                        code="auth_misconfigured",
                        message="SUPABASE_URL is required for JWKS authentication.",
                    )
                signing_key = self._jwk_client.get_signing_key_from_jwt(token)
                claims = jwt.decode(
                    token,
                    signing_key.key,
                    algorithms=["ES256", "RS256"],
                    audience=self.audience,
                )
        except APIError:
            raise
        except jwt.ExpiredSignatureError as exc:
            raise APIError(
                status_code=401,
                code="token_expired",
                message="Authentication token has expired.",
            ) from exc
        except jwt.PyJWTError as exc:
            raise APIError(
                status_code=401,
                code="invalid_token",
                message="Invalid authentication token.",
            ) from exc

        sub = claims.get("sub")
        try:
            user_id = UUID(str(sub))
        except (ValueError, TypeError) as exc:
            raise APIError(
                status_code=401,
                code="invalid_token",
                message="Token subject (sub) is missing or not a valid UUID.",
            ) from exc

        is_anonymous = bool(claims.get("is_anonymous", False))
        role = str(claims.get("role") or "authenticated")
        daily_limit = 10 if is_anonymous else 100
        return AuthenticatedUser(
            user_id=user_id,
            is_anonymous=is_anonymous,
            role=role,
            daily_run_limit=daily_limit,
        )

    async def verify_token(self, token: str) -> AuthenticatedUser:
        return await asyncio.to_thread(self.verify_token_sync, token)


async def get_current_user(
    request: Request,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_BEARER)] = None,
) -> AuthenticatedUser:
    """FastAPI dependency enforcing valid Supabase bearer auth."""
    if creds is None or not creds.credentials.strip():
        raise APIError(
            status_code=401,
            code="missing_auth",
            message="Authorization bearer token is required.",
        )

    verifier: JWTVerifier = request.app.state.jwt_verifier
    user = await verifier.verify_token(creds.credentials.strip())
    request.state.user_id = str(user.user_id)
    return user
