from __future__ import annotations

import hashlib
import hmac
import time
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import UUID

from app.core.config import Settings


class PreviewConfigError(ValueError):
    """Raised when preview origin security invariants are violated."""


@dataclass(frozen=True)
class SignedPreviewUrl:
    """Short-lived signed preview URL scoped to an isolated preview origin."""

    preview_url: str
    expires_epoch: int
    signature: str
    csp_policy: str
    sandbox_attributes: tuple[str, ...] = ("allow-scripts",)


def _normalize_origin(origin: str) -> str:
    parsed = urlsplit(origin.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise PreviewConfigError(f"Invalid origin URL: {origin!r}")
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def assert_isolated_preview_origin(settings: Settings) -> str:
    """Ensure preview_origin never shares an origin with FrameForge application origins."""
    normalized_preview = _normalize_origin(settings.preview_origin)
    app_origins = {_normalize_origin(item) for item in settings.app_origins}
    if normalized_preview in app_origins:
        raise PreviewConfigError(
            "PREVIEW_ORIGIN must be isolated from APP_ORIGINS "
            "(never serve generated apps on the app origin)."
        )
    return normalized_preview


def _signing_message(
    *,
    project_id: UUID,
    generation_id: UUID,
    build_id: UUID,
    expires_epoch: int,
) -> bytes:
    return f"{project_id}:{generation_id}:{build_id}:{expires_epoch}".encode()


def _sign(secret: str, message: bytes) -> str:
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def build_preview_csp(
    app_origins: list[str],
    preview_origin: str | None = None,
) -> str:
    """Construct strict Content-Security-Policy blocking outbound network & plugins."""
    normalized = " ".join(_normalize_origin(origin) for origin in app_origins) or "'none'"
    self_sources = "'self'"
    if preview_origin:
        self_sources = f"'self' {_normalize_origin(preview_origin)}"
    return (
        "default-src 'none'; "
        f"script-src {self_sources}; "
        f"style-src {self_sources}; "
        f"img-src {self_sources} data:; "
        f"font-src {self_sources}; "
        "connect-src 'none'; "
        "form-action 'none'; "
        "frame-src 'none'; "
        "object-src 'none'; "
        "base-uri 'none'; "
        f"frame-ancestors {normalized}"
    )


def create_signed_preview_url(
    *,
    settings: Settings,
    project_id: UUID,
    generation_id: UUID,
    build_id: UUID,
    now_epoch: int | None = None,
) -> SignedPreviewUrl:
    """Mint a short-lived capability URL pointing to the isolated preview host."""
    preview_origin = assert_isolated_preview_origin(settings)
    current = now_epoch if now_epoch is not None else int(time.time())
    expires_epoch = current + settings.preview_token_ttl_seconds
    msg = _signing_message(
        project_id=project_id,
        generation_id=generation_id,
        build_id=build_id,
        expires_epoch=expires_epoch,
    )
    signature = _sign(settings.preview_signing_secret, msg)
    preview_url = (
        f"{preview_origin}/p/{project_id}/{generation_id}/{build_id}/"
        f"{expires_epoch}/{signature}/index.html"
    )
    return SignedPreviewUrl(
        preview_url=preview_url,
        expires_epoch=expires_epoch,
        signature=signature,
        csp_policy=build_preview_csp(
            settings.app_origins,
            preview_origin=preview_origin,
        ),
        sandbox_attributes=("allow-scripts",),
    )


def verify_preview_signature(
    *,
    settings: Settings,
    project_id: UUID,
    generation_id: UUID,
    build_id: UUID,
    expires: int,
    signature: str,
    now_epoch: int | None = None,
) -> bool:
    """Verify preview capability signature and expiry in constant time."""
    current = now_epoch if now_epoch is not None else int(time.time())
    if expires < current:
        return False
    expected = _sign(
        settings.preview_signing_secret,
        _signing_message(
            project_id=project_id,
            generation_id=generation_id,
            build_id=build_id,
            expires_epoch=expires,
        ),
    )
    return hmac.compare_digest(expected, signature)
