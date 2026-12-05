import asyncio
import contextlib
import shutil
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.projects import get_owned_project
from app.core.config import Settings
from app.core.errors import AppError, NotFoundError, PayloadTooLargeError, UnprocessableEntityError
from app.domain.assets import (
    AssetResponse,
    UploadIntentCreate,
    UploadIntentResponse,
    build_normalized_object_key,
    build_raw_upload_object_key,
    sanitize_filename,
)
from app.infrastructure.models import Asset, AuditEvent, User
from app.infrastructure.storage import ObjectStoragePort
from app.vision.normalize import normalize_raster_image_file


async def _serialize_asset(
    asset: Asset,
    storage: ObjectStoragePort,
    settings: Settings,
) -> AssetResponse:
    preview_url: str | None = None
    if asset.processing_status == "ready" and asset.normalized_object_key:
        preview_url = await storage.create_presigned_get_url(
            key=asset.normalized_object_key,
            expires_in_seconds=settings.s3_presign_download_ttl_seconds,
        )
    response = AssetResponse.model_validate(asset)
    return response.model_copy(update={"preview_url": preview_url})


async def create_upload_intent(
    session: AsyncSession,
    *,
    storage: ObjectStoragePort,
    owner: User,
    payload: UploadIntentCreate,
    settings: Settings,
    request_id: str | None = None,
) -> UploadIntentResponse:
    """Create a pending Asset record and short-lived presigned PUT URL for direct upload."""
    project = await get_owned_project(session, owner=owner, project_id=payload.project_id)
    if payload.byte_size > settings.upload_max_bytes:
        raise PayloadTooLargeError(
            f"Requested upload byte size exceeds maximum allowed {settings.upload_max_bytes} bytes."
        )

    safe_filename = sanitize_filename(payload.filename)
    asset_id = uuid4()
    object_key = build_raw_upload_object_key(project.id, asset_id)

    asset = Asset(
        id=asset_id,
        project_id=project.id,
        owner_id=owner.id,
        object_key=object_key,
        original_filename=safe_filename,
        mime_type=payload.content_type,
        byte_size=payload.byte_size,
        processing_status="pending",
    )
    session.add(asset)
    session.add(
        AuditEvent(
            actor_user_id=owner.id,
            action="asset.upload_intent_created",
            resource_type="asset",
            resource_id=asset_id,
            metadata_json={
                "project_id": str(project.id),
                "content_type": payload.content_type,
                "declared_bytes": payload.byte_size,
            },
            request_id=request_id,
        )
    )
    await session.commit()

    upload_url = await storage.create_presigned_put_url(
        key=object_key,
        content_type=payload.content_type,
        expires_in_seconds=settings.s3_presign_upload_ttl_seconds,
    )
    expires_at = datetime.now(UTC) + timedelta(seconds=settings.s3_presign_upload_ttl_seconds)

    return UploadIntentResponse(
        asset_id=asset_id,
        project_id=project.id,
        object_key=object_key,
        upload_url=upload_url,
        upload_method="PUT",
        required_headers={"Content-Type": payload.content_type},
        expires_at=expires_at,
        max_bytes=settings.upload_max_bytes,
    )


async def get_owned_asset(
    session: AsyncSession,
    *,
    owner: User,
    asset_id: UUID,
) -> Asset:
    """Fetch a single asset only if owned by the caller."""
    stmt = select(Asset).where(Asset.id == asset_id, Asset.owner_id == owner.id)
    asset = (await session.execute(stmt)).scalar_one_or_none()
    if asset is None:
        raise NotFoundError("Asset not found.")
    return asset


async def _mark_asset_rejected(
    session: AsyncSession,
    storage: ObjectStoragePort,
    *,
    owner: User,
    asset: Asset,
    error_code: str,
    request_id: str | None,
) -> None:
    with contextlib.suppress(Exception):
        await storage.delete_object(asset.object_key)
    asset.processing_status = "rejected"
    asset.error_code = error_code
    session.add(
        AuditEvent(
            actor_user_id=owner.id,
            action="asset.rejected",
            resource_type="asset",
            resource_id=asset.id,
            metadata_json={"project_id": str(asset.project_id), "error_code": error_code},
            request_id=request_id,
        )
    )
    await session.commit()


async def complete_asset_upload(
    session: AsyncSession,
    *,
    storage: ObjectStoragePort,
    owner: User,
    asset_id: UUID,
    settings: Settings,
    request_id: str | None = None,
) -> AssetResponse:
    """Validate uploaded bytes via streaming decode, normalize image, store immutable key."""
    asset = await get_owned_asset(session, owner=owner, asset_id=asset_id)

    if asset.processing_status == "ready":
        return await _serialize_asset(asset, storage, settings)
    if asset.processing_status == "rejected":
        raise UnprocessableEntityError(
            "Uploaded asset failed validation and cannot be completed.",
            error_code=asset.error_code or "asset_rejected",
        )

    head = await storage.head_object(asset.object_key)
    if head is None:
        raise UnprocessableEntityError(
            "Uploaded object was not found in storage.",
            error_code="upload_object_missing",
        )
    if head.content_length <= 0:
        await _mark_asset_rejected(
            session,
            storage,
            owner=owner,
            asset=asset,
            error_code="empty_upload",
            request_id=request_id,
        )
        raise UnprocessableEntityError(
            "Uploaded file is empty.",
            error_code="empty_upload",
        )
    if head.content_length > settings.upload_max_bytes:
        await _mark_asset_rejected(
            session,
            storage,
            owner=owner,
            asset=asset,
            error_code="image_too_large",
            request_id=request_id,
        )
        raise PayloadTooLargeError("Uploaded image exceeds the maximum allowed byte size.")

    work_dir = Path(await asyncio.to_thread(tempfile.mkdtemp, prefix="ff_asset_"))
    raw_path = work_dir / "raw.bin"
    norm_path = work_dir / "normalized.png"

    try:
        try:
            actual_raw_bytes, _raw_sha256 = await storage.download_to_file_bounded(
                asset.object_key,
                raw_path,
                max_bytes=settings.upload_max_bytes,
            )
        except AppError as exc:
            await _mark_asset_rejected(
                session,
                storage,
                owner=owner,
                asset=asset,
                error_code=exc.error_code,
                request_id=request_id,
            )
            raise

        try:
            info = await asyncio.to_thread(
                normalize_raster_image_file,
                raw_path,
                norm_path,
                max_width=settings.upload_max_width,
                max_height=settings.upload_max_height,
                max_pixels=settings.upload_max_pixels,
            )
        except AppError as exc:
            await _mark_asset_rejected(
                session,
                storage,
                owner=owner,
                asset=asset,
                error_code=exc.error_code,
                request_id=request_id,
            )
            raise

        normalized_key = build_normalized_object_key(
            asset.project_id, asset.id, info.checksum_sha256
        )
        await storage.upload_from_file(
            normalized_key,
            norm_path,
            content_type=info.normalized_mime_type,
            sha256_hex=info.checksum_sha256,
        )

        asset.mime_type = info.detected_mime_type
        asset.byte_size = actual_raw_bytes
        asset.width = info.width
        asset.height = info.height
        asset.checksum_sha256 = info.checksum_sha256
        asset.normalized_object_key = normalized_key
        asset.normalized_mime_type = info.normalized_mime_type
        asset.normalized_byte_size = info.byte_size
        asset.color_mode = info.color_mode
        asset.exif_stripped = info.exif_stripped
        asset.orientation_normalized = info.orientation_normalized
        asset.processing_status = "ready"
        asset.error_code = None

        session.add(
            AuditEvent(
                actor_user_id=owner.id,
                action="asset.completed",
                resource_type="asset",
                resource_id=asset.id,
                metadata_json={
                    "project_id": str(asset.project_id),
                    "detected_mime_type": info.detected_mime_type,
                    "width": info.width,
                    "height": info.height,
                    "checksum_sha256": info.checksum_sha256,
                    "normalized_object_key": normalized_key,
                },
                request_id=request_id,
            )
        )
        await session.commit()
        await session.refresh(asset)
        return await _serialize_asset(asset, storage, settings)
    finally:
        await asyncio.to_thread(shutil.rmtree, work_dir, True)


async def get_owned_asset_response(
    session: AsyncSession,
    *,
    storage: ObjectStoragePort,
    owner: User,
    asset_id: UUID,
    settings: Settings,
) -> AssetResponse:
    """Return an owned asset serialized with a short-lived preview URL when ready."""
    asset = await get_owned_asset(session, owner=owner, asset_id=asset_id)
    return await _serialize_asset(asset, storage, settings)


async def list_project_assets(
    session: AsyncSession,
    *,
    storage: ObjectStoragePort,
    owner: User,
    project_id: UUID,
    settings: Settings,
) -> tuple[list[AssetResponse], int]:
    """List assets belonging to an owned project ordered newest-first."""
    await get_owned_project(session, owner=owner, project_id=project_id)

    total_stmt = (
        select(func.count())
        .select_from(Asset)
        .where(Asset.project_id == project_id, Asset.owner_id == owner.id)
    )
    total = int((await session.execute(total_stmt)).scalar_one())

    items_stmt = (
        select(Asset)
        .where(Asset.project_id == project_id, Asset.owner_id == owner.id)
        .order_by(Asset.created_at.desc())
        .limit(50)
    )
    assets = list((await session.execute(items_stmt)).scalars().all())
    serialized = [await _serialize_asset(asset, storage, settings) for asset in assets]
    return serialized, total
