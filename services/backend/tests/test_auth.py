import base64
import time
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from app.core.config import Settings
from app.core.errors import AuthenticationError
from app.core.security import JWKSVerifier


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _generate_ed25519_keypair(kid: str = "test-kid-1") -> tuple[Ed25519PrivateKey, dict[str, Any]]:
    private_key = Ed25519PrivateKey.generate()
    public_bytes = private_key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    jwk = {
        "kty": "OKP",
        "crv": "Ed25519",
        "alg": "EdDSA",
        "use": "sig",
        "kid": kid,
        "x": _b64url(public_bytes),
    }
    return private_key, jwk


def _sign_token(
    private_key: Ed25519PrivateKey,
    *,
    kid: str = "test-kid-1",
    sub: str | None = "auth-user-123",
    iss: str = "http://127.0.0.1:3000",
    aud: str = "frameforge-api",
    exp_offset: int = 300,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "iss": iss,
        "aud": aud,
        "iat": now,
        "exp": now + exp_offset,
        "email": "bril3d@example.com",
        "name": "Bril3d",
    }
    if sub is not None:
        payload["sub"] = sub
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, private_key, algorithm="EdDSA", headers={"kid": kid})


def _auth_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "environment": "test",
        "auth_jwks_url": "http://auth.local/api/auth/jwks",
        "auth_issuer": "http://127.0.0.1:3000",
        "auth_audience": "frameforge-api",
    }
    defaults.update(overrides)
    return Settings(**defaults)


async def test_jwks_verifier_accepts_valid_eddsa_token() -> None:
    private_key, jwk = _generate_ed25519_keypair()
    token = _sign_token(private_key, extra_claims={"scope": "projects:read projects:write"})

    async def fetch_jwks() -> dict[str, Any]:
        return {"keys": [jwk]}

    verifier = JWKSVerifier(_auth_settings(), jwks_fetcher=fetch_jwks)
    principal = await verifier.verify_token(token)

    assert principal.subject == "auth-user-123"
    assert principal.email == "bril3d@example.com"
    assert principal.name == "Bril3d"
    assert principal.scopes == ("projects:read", "projects:write")


async def test_jwks_verifier_rejects_expired_token() -> None:
    private_key, jwk = _generate_ed25519_keypair()
    token = _sign_token(private_key, exp_offset=-60)

    async def fetch_jwks() -> dict[str, Any]:
        return {"keys": [jwk]}

    verifier = JWKSVerifier(_auth_settings(auth_leeway_seconds=0), jwks_fetcher=fetch_jwks)
    with pytest.raises(AuthenticationError):
        await verifier.verify_token(token)


async def test_jwks_verifier_rejects_wrong_issuer() -> None:
    private_key, jwk = _generate_ed25519_keypair()
    token = _sign_token(private_key, iss="https://evil.example")

    async def fetch_jwks() -> dict[str, Any]:
        return {"keys": [jwk]}

    verifier = JWKSVerifier(_auth_settings(), jwks_fetcher=fetch_jwks)
    with pytest.raises(AuthenticationError):
        await verifier.verify_token(token)


async def test_jwks_verifier_rejects_wrong_audience() -> None:
    private_key, jwk = _generate_ed25519_keypair()
    token = _sign_token(private_key, aud="other-service")

    async def fetch_jwks() -> dict[str, Any]:
        return {"keys": [jwk]}

    verifier = JWKSVerifier(_auth_settings(), jwks_fetcher=fetch_jwks)
    with pytest.raises(AuthenticationError):
        await verifier.verify_token(token)


async def test_jwks_verifier_rejects_tampered_signature() -> None:
    private_key, jwk = _generate_ed25519_keypair()
    other_key, _ = _generate_ed25519_keypair()
    token = _sign_token(other_key, kid="test-kid-1")
    assert private_key != other_key

    async def fetch_jwks() -> dict[str, Any]:
        return {"keys": [jwk]}

    verifier = JWKSVerifier(_auth_settings(), jwks_fetcher=fetch_jwks)
    with pytest.raises(AuthenticationError):
        await verifier.verify_token(token)


async def test_jwks_verifier_rejects_missing_sub_claim() -> None:
    private_key, jwk = _generate_ed25519_keypair()
    token = _sign_token(private_key, sub=None)

    async def fetch_jwks() -> dict[str, Any]:
        return {"keys": [jwk]}

    verifier = JWKSVerifier(_auth_settings(), jwks_fetcher=fetch_jwks)
    with pytest.raises(AuthenticationError):
        await verifier.verify_token(token)


async def test_jwks_verifier_rejects_disallowed_algorithm() -> None:
    _, jwk = _generate_ed25519_keypair()
    forged = jwt.encode(
        {
            "sub": "auth-user-123",
            "iss": "http://127.0.0.1:3000",
            "aud": "frameforge-api",
            "exp": int(time.time()) + 300,
        },
        "shared-secret-value-at-least-32-bytes",
        algorithm="HS256",
        headers={"kid": "test-kid-1"},
    )

    async def fetch_jwks() -> dict[str, Any]:
        return {"keys": [jwk]}

    verifier = JWKSVerifier(_auth_settings(), jwks_fetcher=fetch_jwks)
    with pytest.raises(AuthenticationError):
        await verifier.verify_token(forged)


async def test_jwks_verifier_refreshes_cache_on_rotated_kid() -> None:
    key1, jwk1 = _generate_ed25519_keypair(kid="kid-1")
    key2, jwk2 = _generate_ed25519_keypair(kid="kid-2")
    calls = 0

    async def fetch_jwks() -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"keys": [jwk1]} if calls == 1 else {"keys": [jwk1, jwk2]}

    verifier = JWKSVerifier(_auth_settings(), jwks_fetcher=fetch_jwks)
    await verifier.verify_token(_sign_token(key1, kid="kid-1"))
    principal = await verifier.verify_token(_sign_token(key2, kid="kid-2"))

    assert principal.subject == "auth-user-123"
    assert calls == 2


async def test_jwks_verifier_enforces_required_scopes() -> None:
    private_key, jwk = _generate_ed25519_keypair()
    token = _sign_token(private_key, extra_claims={"scope": "projects:read"})

    async def fetch_jwks() -> dict[str, Any]:
        return {"keys": [jwk]}

    verifier = JWKSVerifier(
        _auth_settings(auth_required_scopes=["projects:read", "projects:write"]),
        jwks_fetcher=fetch_jwks,
    )
    with pytest.raises(AuthenticationError):
        await verifier.verify_token(token)
