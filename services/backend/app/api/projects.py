from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response, status

from app.api.dependencies import CurrentUserDep, DbSessionDep
from app.application import projects as project_service
from app.core.errors import ErrorResponse
from app.core.logging import request_id_ctx
from app.domain.projects import (
    ProjectCreate,
    ProjectListResponse,
    ProjectResponse,
    ProjectUpdate,
    UserResponse,
)

auth_router = APIRouter(tags=["auth"])
projects_router = APIRouter(
    prefix="/projects",
    tags=["projects"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)


@auth_router.get(
    "/me",
    summary="Current authenticated user",
    responses={status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse}},
)
async def get_me(current_user: CurrentUserDep) -> UserResponse:
    """Return the authenticated application user profile."""
    return UserResponse.model_validate(current_user)


@projects_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Create project",
)
async def create_project(
    payload: ProjectCreate,
    current_user: CurrentUserDep,
    session: DbSessionDep,
) -> ProjectResponse:
    """Create a new project owned by the authenticated caller."""
    project = await project_service.create_project(
        session,
        owner=current_user,
        payload=payload,
        request_id=request_id_ctx.get(),
    )
    return ProjectResponse.model_validate(project)


@projects_router.get("", summary="List owned projects")
async def list_projects(
    current_user: CurrentUserDep,
    session: DbSessionDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ProjectListResponse:
    """List projects owned by the authenticated caller."""
    items, total = await project_service.list_projects(
        session,
        owner=current_user,
        limit=limit,
        offset=offset,
    )
    return ProjectListResponse(
        items=[ProjectResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@projects_router.get(
    "/{project_id}",
    summary="Get owned project",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def get_project(
    project_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
) -> ProjectResponse:
    """Fetch a project owned by the authenticated caller."""
    project = await project_service.get_owned_project(
        session,
        owner=current_user,
        project_id=project_id,
    )
    return ProjectResponse.model_validate(project)


@projects_router.patch(
    "/{project_id}",
    summary="Update owned project",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def update_project(
    project_id: UUID,
    payload: ProjectUpdate,
    current_user: CurrentUserDep,
    session: DbSessionDep,
) -> ProjectResponse:
    """Update an owned project."""
    project = await project_service.update_project(
        session,
        owner=current_user,
        project_id=project_id,
        payload=payload,
        request_id=request_id_ctx.get(),
    )
    return ProjectResponse.model_validate(project)


@projects_router.delete(
    "/{project_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete owned project",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def delete_project(
    project_id: UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
) -> Response:
    """Delete an owned project."""
    await project_service.delete_project(
        session,
        owner=current_user,
        project_id=project_id,
        request_id=request_id_ctx.get(),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
