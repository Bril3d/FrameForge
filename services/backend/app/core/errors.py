import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import request_id_ctx

logger = logging.getLogger(__name__)


class ErrorResponse(BaseModel):
    """Standardized error payload returned by the API."""

    error: str
    detail: str
    request_id: str | None = None


class AppError(Exception):
    """Base application error mapped to a consistent JSON HTTP response."""

    status_code: int = status.HTTP_400_BAD_REQUEST
    error_code: str = "bad_request"

    def __init__(self, detail: str, *, error_code: str | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        if error_code is not None:
            self.error_code = error_code


class AuthenticationError(AppError):
    """Raised when credentials are missing, invalid, or expired."""

    status_code = status.HTTP_401_UNAUTHORIZED
    error_code = "authentication_required"


class ForbiddenError(AppError):
    """Raised when an authenticated principal lacks permission."""

    status_code = status.HTTP_403_FORBIDDEN
    error_code = "forbidden"


class NotFoundError(AppError):
    """Raised when a requested resource does not exist or is not visible."""

    status_code = status.HTTP_404_NOT_FOUND
    error_code = "not_found"


class ConflictError(AppError):
    """Raised when a mutation conflicts with existing resource state."""

    status_code = status.HTTP_409_CONFLICT
    error_code = "conflict"


class PayloadTooLargeError(AppError):
    """Raised when an uploaded asset exceeds configured byte limits."""

    status_code = status.HTTP_413_CONTENT_TOO_LARGE
    error_code = "image_too_large"


class UnprocessableEntityError(AppError):
    """Raised when uploaded content fails validation or semantic rules."""

    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    error_code = "unprocessable_entity"


def register_exception_handlers(app: FastAPI) -> None:
    """Register consistent JSON error handlers on the FastAPI app."""

    @app.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
        headers = (
            {"WWW-Authenticate": "Bearer"}
            if exc.status_code == status.HTTP_401_UNAUTHORIZED
            else None
        )
        payload = ErrorResponse(
            error=exc.error_code,
            detail=exc.detail,
            request_id=request_id_ctx.get(),
        )
        return JSONResponse(
            status_code=exc.status_code,
            content=payload.model_dump(),
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors()
        summary = (
            "; ".join(
                f"{'.'.join(str(loc) for loc in err.get('loc', []))}: {err.get('msg', 'invalid')}"
                for err in errors[:5]
            )
            or "Invalid request input."
        )
        payload = ErrorResponse(
            error="validation_error",
            detail=summary,
            request_id=request_id_ctx.get(),
        )
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=payload.model_dump(),
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        payload = ErrorResponse(
            error=f"http_{exc.status_code}",
            detail=str(exc.detail),
            request_id=request_id_ctx.get(),
        )
        return JSONResponse(status_code=exc.status_code, content=payload.model_dump())

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(_request: Request, exc: Exception) -> JSONResponse:
        request_id = request_id_ctx.get()
        logger.exception("Unhandled application exception", exc_info=exc)
        payload = ErrorResponse(
            error="internal_server_error",
            detail="An unexpected internal error occurred.",
            request_id=request_id,
        )
        return JSONResponse(status_code=500, content=payload.model_dump())
