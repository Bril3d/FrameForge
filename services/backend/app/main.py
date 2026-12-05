import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import configure_logging, request_id_ctx, user_id_ctx
from app.core.security import JWKSVerifier
from app.infrastructure.db import create_engine, create_session_factory
from app.infrastructure.redis import create_redis_pool
from app.infrastructure.storage import ObjectStoragePort, S3ObjectStorage

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize and cleanly tear down database and Redis resources."""
    settings: Settings = app.state.settings
    configure_logging(settings.log_level)

    engine = create_engine(settings.database_url)
    app.state.db_engine = engine
    app.state.session_factory = create_session_factory(engine)

    app.state.redis_pool = None
    try:
        app.state.redis_pool = await create_redis_pool(settings.redis_url)
    except Exception as exc:
        logger.warning("Redis pool unavailable during startup: %s", type(exc).__name__)

    storage: ObjectStoragePort | None = getattr(app.state, "object_storage", None)
    if storage is not None:
        try:
            await storage.ensure_bucket()
        except Exception as exc:
            logger.warning("Object storage bucket initialization deferred: %s", type(exc).__name__)

    logger.info("Backend API started in %s environment", settings.environment)
    try:
        yield
    finally:
        if app.state.redis_pool is not None:
            await app.state.redis_pool.aclose()
        await engine.dispose()
        logger.info("Backend API shutdown complete")


def create_app(
    settings: Settings | None = None,
    *,
    jwks_verifier: JWKSVerifier | None = None,
    object_storage: ObjectStoragePort | None = None,
) -> FastAPI:
    """Construct and configure the FastAPI application."""
    resolved_settings = settings or get_settings()

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        lifespan=lifespan,
    )
    application.state.settings = resolved_settings
    application.state.jwks_verifier = jwks_verifier or JWKSVerifier(resolved_settings)
    application.state.object_storage = object_storage or S3ObjectStorage(resolved_settings)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "Idempotency-Key"],
    )

    @application.middleware("http")
    async def request_correlation_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid4())
        req_token = request_id_ctx.set(request_id)
        user_token = user_id_ctx.set(None)
        try:
            response = await call_next(request)
        finally:
            user_id_ctx.reset(user_token)
            request_id_ctx.reset(req_token)
        response.headers["X-Request-ID"] = request_id
        return response

    register_exception_handlers(application)
    application.include_router(api_router)
    return application


app = create_app()
