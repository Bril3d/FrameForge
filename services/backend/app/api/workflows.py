from uuid import UUID

from fastapi import APIRouter, Request, status

from app.api.dependencies import (
    CurrentUserDep,
    DbSessionDep,
    ObjectStorageDep,
    SettingsDep,
)
from app.core.errors import ErrorResponse
from app.domain.workflows import (
    WorkflowApprovalRequest,
    WorkflowRunListResponse,
    WorkflowRunResponse,
    WorkflowStartRequest,
)
from app.workflows.graph import WorkflowService, build_default_workflow_dependencies

workflows_router = APIRouter(
    prefix="/workflows",
    tags=["workflows"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)

project_workflows_router = APIRouter(
    prefix="/projects/{project_id}/workflows",
    tags=["workflows"],
    responses={
        status.HTTP_401_UNAUTHORIZED: {"model": ErrorResponse},
        status.HTTP_404_NOT_FOUND: {"model": ErrorResponse},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ErrorResponse},
    },
)


def _get_workflow_service(
    request: Request,
    storage: ObjectStorageDep,
    settings: SettingsDep,
) -> WorkflowService:
    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is None:
        raise RuntimeError("Database session factory is not initialized.")
    deps = build_default_workflow_dependencies(
        session_factory=session_factory,
        storage=storage,
        settings=settings,
    )
    return WorkflowService(deps=deps)


@project_workflows_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Start an explicit LangGraph end-to-end reconstruction workflow",
)
async def start_project_workflow(
    project_id: UUID,
    payload: WorkflowStartRequest,
    request: Request,
    current_user: CurrentUserDep,
    storage: ObjectStorageDep,
    settings: SettingsDep,
) -> WorkflowRunResponse:
    """Start durable LangGraph pipeline up to approval gate or bounded completion."""
    service = _get_workflow_service(request, storage, settings)
    row = await service.start_workflow(
        owner_external_subject=current_user.auth_user_id,
        project_id=project_id,
        asset_id=payload.asset_id,
        require_approval=payload.require_approval,
        max_repairs=payload.max_repairs,
    )
    return WorkflowRunResponse.model_validate(row)


@project_workflows_router.get(
    "",
    summary="List LangGraph workflow runs for an owned project",
)
async def list_project_workflows(
    project_id: UUID,
    request: Request,
    current_user: CurrentUserDep,
    storage: ObjectStorageDep,
    settings: SettingsDep,
    _session: DbSessionDep,
) -> WorkflowRunListResponse:
    """Return project workflow executions owned by caller."""
    service = _get_workflow_service(request, storage, settings)
    items, total = await service.list_project_workflows(
        owner_external_subject=current_user.auth_user_id,
        project_id=project_id,
    )
    return WorkflowRunListResponse(
        items=[WorkflowRunResponse.model_validate(item) for item in items],
        total=total,
    )


@workflows_router.get(
    "/{workflow_id}",
    summary="Get an owned LangGraph workflow execution state",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def get_workflow(
    workflow_id: UUID,
    request: Request,
    current_user: CurrentUserDep,
    storage: ObjectStorageDep,
    settings: SettingsDep,
) -> WorkflowRunResponse:
    """Inspect durable workflow state, current stage, progress, and approval status."""
    service = _get_workflow_service(request, storage, settings)
    row = await service.get_owned_workflow(
        owner_external_subject=current_user.auth_user_id,
        workflow_id=workflow_id,
    )
    return WorkflowRunResponse.model_validate(row)


@workflows_router.post(
    "/{workflow_id}/approve",
    summary="Approve or reject a paused consequential workflow action",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def approve_workflow(
    workflow_id: UUID,
    payload: WorkflowApprovalRequest,
    request: Request,
    current_user: CurrentUserDep,
    storage: ObjectStorageDep,
    settings: SettingsDep,
) -> WorkflowRunResponse:
    """Resume paused LangGraph thread from PostgreSQL checkpoint with explicit decision."""
    service = _get_workflow_service(request, storage, settings)
    row = await service.approve_workflow(
        owner_external_subject=current_user.auth_user_id,
        workflow_id=workflow_id,
        approved=payload.approved,
        reason=payload.reason,
    )
    return WorkflowRunResponse.model_validate(row)


@workflows_router.post(
    "/{workflow_id}/cancel",
    summary="Cancel an active or awaiting-approval workflow run",
    responses={status.HTTP_404_NOT_FOUND: {"model": ErrorResponse}},
)
async def cancel_workflow(
    workflow_id: UUID,
    request: Request,
    current_user: CurrentUserDep,
    storage: ObjectStorageDep,
    settings: SettingsDep,
) -> WorkflowRunResponse:
    """Cancel an owned workflow run safely and persist audit event."""
    service = _get_workflow_service(request, storage, settings)
    row = await service.cancel_workflow(
        owner_external_subject=current_user.auth_user_id,
        workflow_id=workflow_id,
    )
    return WorkflowRunResponse.model_validate(row)
