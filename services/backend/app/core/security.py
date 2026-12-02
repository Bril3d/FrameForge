import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from jwt import InvalidTokenError, PyJWK

from app.core.config import Settings
from app.core.errors import AuthenticationError

logger = logging.getLogger(__name__)

JwksFetcher = Callable[[], Awaitable[dict[str, Any]]]


@dataclass(frozen=True, slots=True)
class AuthenticatedPrincipal:
    """Verified identity extracted from a JWKS-validated service JWT."""

    subject: str
    email: str | None = None
    name: str | None = None
    scopes: tuple[str, ...] = ()
    token_id: str | None = None


def _extract_scopes(claims: dict[str, Any]) -> tuple[str, ...]:
    raw_scope = claims.get("scope")
    if isinstance(raw_scope, str):
        return tuple(part for part in raw_scope.split() if part)
    raw_scopes = claims.get("scopes")
    if isinstance(raw_scopes, list):
        return tuple(str(item) for item in raw_scopes if str(item).strip())
    return ()


class JWKSVerifier:
    """Verify Better Auth service JWTs against a remote JWKS endpoint."""

    def __init__(
        self,
        settings: Settings,
        *,
        jwks_fetcher: JwksFetcher | None = None,
    ) -> None:
        self._settings = settings
        self._jwks_fetcher = jwks_fetcher or self._default_fetch_jwks
        self._keys_by_kid: dict[str, PyJWK] = {}
        self._cache_expires_at: float = 0.0
        self._lock = asyncio.Lock()

    async def _default_fetch_jwks(self) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                timeout=self._settings.readiness_timeout_seconds
            ) as client:
                response = await client.get(self._settings.auth_jwks_url)
                response.raise_for_status()
                payload = response.json()
        except Exception as exc:
            raise AuthenticationError("Unable to verify token signing keys.") from exc

        if not isinstance(payload, dict) or not isinstance(payload.get("keys"), list):
            raise AuthenticationError("Invalid JWKS response format.")
        return payload

    async def _refresh_keys(self) -> None:
        jwks_payload = await self._jwks_fetcher()
        raw_keys = jwks_payload.get("keys")
        if not isinstance(raw_keys, list):
            raise AuthenticationError("Invalid JWKS key set.")

        parsed: dict[str, PyJWK] = {}
        for raw_key in raw_keys:
            if not isinstance(raw_key, dict):
                continue
            kid = raw_key.get("kid")
            if not isinstance(kid, str) or not kid:
                continue
            try:
                parsed[kid] = PyJWK.from_dict(raw_key)
            except Exception:
                continue

        self._keys_by_kid = parsed
        self._cache_expires_at = time.monotonic() + self._settings.auth_jwks_cache_ttl_seconds

    async def _get_signing_key(self, kid: str) -> PyJWK:
        now = time.monotonic()
        if now >= self._cache_expires_at or kid not in self._keys_by_kid:
            async with self._lock:
                now_locked = time.monotonic()
                if now_locked >= self._cache_expires_at or kid not in self._keys_by_kid:
                    await self._refresh_keys()

        signing_key = self._keys_by_kid.get(kid)
        if signing_key is None:
            raise AuthenticationError("Unknown token signing key.")
        return signing_key

    async def verify_token(self, token: str) -> AuthenticatedPrincipal:
        """Verify signature, issuer, audience, expiry, algorithm, and claims."""
        if not token or not token.strip():
            raise AuthenticationError("Authentication token is required.")

        try:
            header = jwt.get_unverified_header(token)
        except InvalidTokenError as exc:
            raise AuthenticationError("Malformed authentication token.") from exc

        alg = header.get("alg")
        if not isinstance(alg, str) or alg not in self._settings.auth_allowed_algorithms:
            raise AuthenticationError("Unsupported token signing algorithm.")

        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise AuthenticationError("Token header is missing a key identifier.")

        signing_key = await self._get_signing_key(kid)

        try:
            claims = jwt.decode(
                token,
                key=signing_key.key,
                algorithms=self._settings.auth_allowed_algorithms,
                audience=self._settings.auth_audience,
                issuer=self._settings.auth_issuer,
                leeway=self._settings.auth_leeway_seconds,
                options={
                    "require": ["exp", "iss", "aud", "sub"],
                    "verify_signature": True,
                    "verify_exp": True,
                    "verify_iss": True,
                    "verify_aud": True,
                },
            )
        except InvalidTokenError as exc:
            logger.warning("JWT decode rejected: %s", type(exc).__name__)
            raise AuthenticationError("Invalid or expired authentication token.") from exc

        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject.strip():
            raise AuthenticationError("Token subject claim is invalid.")

        scopes = _extract_scopes(claims)
        required_scopes = set(self._settings.auth_required_scopes)
        if required_scopes and not required_scopes.issubset(scopes):
            raise AuthenticationError("Token lacks required authorization scopes.")

        email = claims.get("email")
        name = claims.get("name")
        jti = claims.get("jti")
        return AuthenticatedPrincipal(
            subject=subject.strip(),
            email=email.strip() if isinstance(email, str) and email.strip() else None,
            name=name.strip() if isinstance(name, str) and name.strip() else None,
            scopes=scopes,
            token_id=jti if isinstance(jti, str) else None,
        )
