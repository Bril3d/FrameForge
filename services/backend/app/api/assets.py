from uuid import UUID

from fastapi import APIRouter, status

from app.api.dependencies import (
    CurrentUserDep,
    DbSessionDep,
    ObjectStorageDep,
    SettingsDep,
)
from app.application import assets as asset_service
from app.core.errors import ErrorResponse
from app.core.logging import request_id_ctx
from app.domain.assets import (
    AssetListResponse,
    AssetResponse,
    UploadIntentCreate,
    UploadIntentResponse,
)

assets_router = APIRouter(
    prefix="/assets",
    tags=["assets"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)

project_assets_router = APIRouter(
    prefix="/projects/{project_id}/assets",
    tags=["assets"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)


@assets_router.post(
    "/upload-intents",
    status_code=status.HTTP_201_CREATED,
    summary="Issue short-lived presigned upload URL for a raster screenshot",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_413_CONTENT_TOO_LARGE: {"model": ErrorResponse},
    },
)
async def create_upload_intent(
    payload: UploadIntentCreate,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    storage: ObjectStorageDep,
    settings: SettingsDep,
) -> UploadIntentResponse:
    """Create a pending Asset record and return a short-lived presigned PUT URL."""
    return await asset_service.create_upload_intent(
        session,
        storage=storage,
        owner=current_user,
        payload=payload,
        settings=settings,
        request_id=request_id_ctx.get(),
    )


@assets_router.post(
    "/{asset_id}/complete",
    summary="Verify, decode, normalize, and finalize an uploaded asset",
    responses={
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_413_CONTENT_TOO_LARGE: {"model": ErrorResponse},
    },
)
async def complete_asset_upload(
    asset_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    storage: ObjectStorageDep,
    settings: SettingsDep,
) -> AssetResponse:
    """Stream uploaded object from S3/MinIO, decode, strip EXIF, normalize, and record SHA-256."""
    return await asset_service.complete_asset_upload(
        session,
        storage=storage,
        owner=current_user,
        asset_id=asset_id,
        settings=settings,
        request_id=request_id_ctx.get(),
    )


@assets_router.get(
    "/{asset_id}",
    summary="Get owned asset metadata and short-lived preview URL",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def get_asset(
    asset_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    storage: ObjectStorageDep,
    settings: SettingsDep,
) -> AssetResponse:
    """Fetch an owned asset."""
    return await asset_service.get_owned_asset_response(
        session,
        storage=storage,
        owner=current_user,
        asset_id=asset_id,
        settings=settings,
    )


@project_assets_router.get(
    "",
    summary="List uploaded assets for an owned project",
)
async def list_project_assets(
    project_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    storage: ObjectStorageDep,
    settings: SettingsDep,
) -> AssetListResponse:
    """List assets owned by the caller within the given project."""
    items, total = await asset_service.list_project_assets(
        session,
        storage=storage,
        owner=current_user,
        project_id=project_id,
        settings=settings,
    )
    return AssetListResponse(items=items, total=total)
