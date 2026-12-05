from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.application.users import ensure_user_for_principal
from app.core.config import Settings, get_settings
from app.core.errors import AuthenticationError
from app.core.logging import user_id_ctx
from app.core.security import AuthenticatedPrincipal, JWKSVerifier
from app.infrastructure.models import User
from app.infrastructure.storage import ObjectStoragePort

_bearer_scheme = HTTPBearer(auto_error=False)


def get_app_settings(request: Request) -> Settings:
    """Resolve runtime Settings attached to FastAPI app state."""
    state_settings = getattr(request.app.state, "settings", None)
    if isinstance(state_settings, Settings):
        return state_settings
    return get_settings()


def get_jwks_verifier(request: Request) -> JWKSVerifier:
    """Resolve the shared JWKSVerifier instance from app state."""
    verifier = getattr(request.app.state, "jwks_verifier", None)
    if not isinstance(verifier, JWKSVerifier):
        raise AuthenticationError("Authentication verifier is unavailable.")
    return verifier


async def get_db_session(request: Request) -> AsyncIterator[AsyncSession]:
    """Yield an async database session per request."""
    session_factory: async_sessionmaker[AsyncSession] | None = getattr(
        request.app.state, "session_factory", None
    )
    if session_factory is None:
        raise RuntimeError("Database session factory is not initialized.")
    async with session_factory() as session:
        yield session


def get_object_storage(request: Request) -> ObjectStoragePort:
    """Resolve the configured ObjectStoragePort from app state."""
    storage: ObjectStoragePort | None = getattr(request.app.state, "object_storage", None)
    if storage is None:
        raise RuntimeError("Object storage adapter is not initialized.")
    return storage


def get_redis_pool(request: Request) -> Any | None:
    """Resolve the shared ARQ Redis pool (or None if temporarily unavailable)."""
    return getattr(request.app.state, "redis_pool", None)


SettingsDep = Annotated[Settings, Depends(get_app_settings)]
DbSessionDep = Annotated[AsyncSession, Depends(get_db_session)]
JwksVerifierDep = Annotated[JWKSVerifier, Depends(get_jwks_verifier)]
ObjectStorageDep = Annotated[ObjectStoragePort, Depends(get_object_storage)]
RedisPoolDep = Annotated[Any | None, Depends(get_redis_pool)]
BearerCredentialsDep = Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)]


async def get_current_principal(
    credentials: BearerCredentialsDep,
    verifier: JwksVerifierDep,
) -> AuthenticatedPrincipal:
    """Validate the Bearer JWT against JWKS and return the verified principal."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Missing bearer authentication token.")
    principal = await verifier.verify_token(credentials.credentials)
    user_id_ctx.set(principal.subject)
    return principal


CurrentPrincipalDep = Annotated[AuthenticatedPrincipal, Depends(get_current_principal)]


async def get_current_user(
    principal: CurrentPrincipalDep,
    session: DbSessionDep,
) -> User:
    """Resolve or provision the application User for the verified principal."""
    user = await ensure_user_for_principal(session, principal)
    user_id_ctx.set(str(user.id))
    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]
