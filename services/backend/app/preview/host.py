from __future__ import annotations

import asyncio
import mimetypes
import shutil
import tempfile
from pathlib import Path, PurePosixPath
from uuid import UUID

from fastapi import FastAPI, HTTPException, Response, status

from app.builds.preview import build_preview_csp, verify_preview_signature
from app.builds.validators import ALLOWED_BUILD_OUTPUT_EXTENSIONS, MAX_BUILD_OUTPUT_FILE_BYTES
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.domain.assets import validate_object_key
from app.infrastructure.storage import ObjectStoragePort, S3ObjectStorage

_MEDIA_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".woff2": "font/woff2",
    ".png": "image/png",
    ".webp": "image/webp",
}


def _validate_preview_relpath(raw_path: str) -> str:
    stripped = (raw_path or "index.html").strip("/")
    if not stripped:
        stripped = "index.html"
    if "\x00" in stripped or "\\" in stripped:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invalid artifact path.")
    pure = PurePosixPath(stripped)
    if pure.is_absolute() or any(
        part in ("", ".", "..") or part.startswith(".") for part in pure.parts
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found.")
    if pure.suffix.lower() not in ALLOWED_BUILD_OUTPUT_EXTENSIONS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Artifact not found.")
    return pure.as_posix()


def create_preview_app(
    *,
    settings: Settings | None = None,
    object_storage: ObjectStoragePort | None = None,
) -> FastAPI:
    """Create the origin-isolated preview HTTP host with no auth DB or Gemini secrets."""
    resolved_settings = settings or get_settings()
    configure_logging(resolved_settings.log_level)
    resolved_storage: ObjectStoragePort = object_storage or S3ObjectStorage(resolved_settings)

    preview_app = FastAPI(
        title="FrameForge Isolated Preview Host",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        redirect_slashes=False,
    )
    csp_header = build_preview_csp(
        resolved_settings.app_origins,
        preview_origin=resolved_settings.preview_origin,
    )

    def _security_headers() -> dict[str, str]:
        return {
            "Content-Security-Policy": csp_header,
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
            "Cross-Origin-Resource-Policy": "cross-origin",
            "Access-Control-Allow-Origin": "*",
        }

    @preview_app.get("/healthz")
    async def preview_health() -> dict[str, str]:
        return {"status": "ok", "service": "frameforge-preview"}

    @preview_app.get(
        "/p/{project_id}/{generation_id}/{build_id}/{expires}/{signature}/{file_path:path}"
    )
    async def serve_preview_artifact(
        project_id: UUID,
        generation_id: UUID,
        build_id: UUID,
        expires: int,
        signature: str,
        file_path: str,
    ) -> Response:
        """Serve verified static build artifacts strictly from artifacts/.../dist/ only."""
        if not verify_preview_signature(
            settings=resolved_settings,
            project_id=project_id,
            generation_id=generation_id,
            build_id=build_id,
            expires=expires,
            signature=signature,
        ):
            return Response(
                content="Forbidden",
                status_code=status.HTTP_403_FORBIDDEN,
                headers=_security_headers(),
            )

        clean_rel = _validate_preview_relpath(file_path)
        object_key = validate_object_key(
            f"artifacts/{project_id}/{generation_id}/{build_id}/dist/{clean_rel}",
            expected_prefix="artifacts",
        )
        head = await resolved_storage.head_object(object_key)
        if head is None:
            return Response(
                content="Not Found",
                status_code=status.HTTP_404_NOT_FOUND,
                headers=_security_headers(),
            )

        tmp_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="ff_prev_"))
        try:
            dest = tmp_dir / "artifact"
            await resolved_storage.download_to_file_bounded(
                object_key,
                dest,
                max_bytes=MAX_BUILD_OUTPUT_FILE_BYTES,
            )
            body = await asyncio.to_thread(dest.read_bytes)
        finally:
            await asyncio.to_thread(shutil.rmtree, tmp_dir, True)

        ext = PurePosixPath(clean_rel).suffix.lower()
        media_type = (
            _MEDIA_TYPES.get(ext)
            or mimetypes.guess_type(clean_rel)[0]
            or "application/octet-stream"
        )
        headers = _security_headers()
        return Response(content=body, media_type=media_type, headers=headers)

    return preview_app


app = create_preview_app()
