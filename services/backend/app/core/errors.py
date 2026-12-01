import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from app.core.logging import request_id_ctx

logger = logging.getLogger(__name__)


class ErrorResponse(BaseModel):
    """Standardized error payload returned by the API."""

    error: str
    detail: str
    request_id: str | None = None


def register_exception_handlers(app: FastAPI) -> None:
    """Register safe fallback exception handlers on the FastAPI app."""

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
