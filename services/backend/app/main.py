import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.errors import ErrorResponse, register_exception_handlers
from app.core.logging import configure_logging, request_id_ctx, user_id_ctx
from app.core.rate_limit import SlidingWindowRateLimiter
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


def _resolve_client_ip(request: Request, *, trust_proxy_headers: bool) -> str:
    if trust_proxy_headers:
        real_ip = request.headers.get("X-Real-IP")
        if real_ip and real_ip.strip():
            return real_ip.strip()
        forwarded_for = request.headers.get("X-Forwarded-For")
        if forwarded_for:
            first = forwarded_for.split(",")[0].strip()
            if first:
                return first
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def create_app(
    settings: Settings | None = None,
    *,
    jwks_verifier: JWKSVerifier | None = None,
    object_storage: ObjectStoragePort | None = None,
    rate_limiter: SlidingWindowRateLimiter | None = None,
) -> FastAPI:
    """Construct and configure the FastAPI application."""
    resolved_settings = settings or get_settings()
    is_production = resolved_settings.environment == "production"

    application = FastAPI(
        title=resolved_settings.app_name,
        version=resolved_settings.app_version,
        lifespan=lifespan,
        docs_url=None if is_production else "/docs",
        redoc_url=None if is_production else "/redoc",
        openapi_url=None if is_production else "/openapi.json",
    )
    application.state.settings = resolved_settings
    application.state.jwks_verifier = jwks_verifier or JWKSVerifier(resolved_settings)
    application.state.object_storage = object_storage or S3ObjectStorage(resolved_settings)
    application.state.rate_limiter = rate_limiter or SlidingWindowRateLimiter(window_seconds=60)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID", "Idempotency-Key"],
    )

    @application.middleware("http")
    async def request_correlation_and_security_middleware(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid4())
        req_token = request_id_ctx.set(request_id)
        user_token = user_id_ctx.set(None)
        try:
            path = request.url.path
            should_rate_limit = (
                resolved_settings.rate_limit_enabled
                and resolved_settings.environment != "test"
                and path not in {"/api/v1/health", "/api/v1/ready"}
                and request.method != "OPTIONS"
            )
            if should_rate_limit:
                client_ip = _resolve_client_ip(
                    request,
                    trust_proxy_headers=resolved_settings.trusted_proxy_headers,
                )
                is_mutation = request.method in {"POST", "PUT", "PATCH", "DELETE"}
                limit = (
                    resolved_settings.rate_limit_mutation_per_minute
                    if is_mutation
                    else resolved_settings.rate_limit_requests_per_minute
                )
                bucket_kind = "mut" if is_mutation else "read"
                limiter: SlidingWindowRateLimiter = application.state.rate_limiter
                allowed, retry_after = await limiter.check_and_consume(
                    key=f"{bucket_kind}:{client_ip}",
                    limit=limit,
                    redis_pool=getattr(application.state, "redis_pool", None),
                )
                if not allowed:
                    err = ErrorResponse(
                        error="rate_limit_exceeded",
                        detail="Too many requests. Please retry after a short delay.",
                        request_id=request_id,
                    )
                    return JSONResponse(
                        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                        content=err.model_dump(),
                        headers={
                            "Retry-After": str(retry_after),
                            "X-Request-ID": request_id,
                            "X-Content-Type-Options": "nosniff",
                        },
                    )
            response = await call_next(request)
        finally:
            user_id_ctx.reset(user_token)
            request_id_ctx.reset(req_token)
        response.headers["X-Request-ID"] = request_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Permissions-Policy",
            "camera=(), microphone=(), geolocation=()",
        )
        return response

    register_exception_handlers(application)
    application.include_router(api_router)
    return application


app = create_app()
