from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.domain.projects import ProjectCreate, ProjectUpdate
from app.infrastructure.models import AuditEvent, Project, User


async def create_project(
    session: AsyncSession,
    *,
    owner: User,
    payload: ProjectCreate,
    request_id: str | None = None,
) -> Project:
    """Create a project owned by the caller and record an audit event."""
    project = Project(
        owner_id=owner.id,
        name=payload.name,
        description=payload.description,
        target_framework=payload.target_framework,
    )
    session.add(project)
    await session.flush()

    session.add(
        AuditEvent(
            actor_user_id=owner.id,
            action="project.created",
            resource_type="project",
            resource_id=project.id,
            metadata_json={"name": project.name, "target_framework": project.target_framework},
            request_id=request_id,
        )
    )
    await session.commit()
    await session.refresh(project)
    return project


async def list_projects(
    session: AsyncSession,
    *,
    owner: User,
    limit: int = 20,
    offset: int = 0,
) -> tuple[list[Project], int]:
    """List projects owned by the caller ordered newest-first."""
    total_stmt = select(func.count()).select_from(Project).where(Project.owner_id == owner.id)
    total = int((await session.execute(total_stmt)).scalar_one())

    items_stmt = (
        select(Project)
        .where(Project.owner_id == owner.id)
        .order_by(Project.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    items = list((await session.execute(items_stmt)).scalars().all())
    return items, total


async def get_owned_project(
    session: AsyncSession,
    *,
    owner: User,
    project_id: UUID,
) -> Project:
    """Fetch a single project only if owned by the caller."""
    stmt = select(Project).where(Project.id == project_id, Project.owner_id == owner.id)
    project = (await session.execute(stmt)).scalar_one_or_none()
    if project is None:
        raise NotFoundError("Project not found.")
    return project


async def update_project(
    session: AsyncSession,
    *,
    owner: User,
    project_id: UUID,
    payload: ProjectUpdate,
    request_id: str | None = None,
) -> Project:
    """Update allowlisted fields on an owned project and record an audit event."""
    project = await get_owned_project(session, owner=owner, project_id=project_id)

    changes: dict[str, object] = {}
    if payload.name is not None:
        project.name = payload.name
        changes["name"] = payload.name
    if payload.description is not None:
        project.description = payload.description
        changes["description"] = payload.description
    if payload.status is not None:
        project.status = payload.status
        changes["status"] = payload.status

    session.add(
        AuditEvent(
            actor_user_id=owner.id,
            action="project.updated",
            resource_type="project",
            resource_id=project.id,
            metadata_json={"updated_fields": sorted(changes.keys())},
            request_id=request_id,
        )
    )
    await session.commit()
    await session.refresh(project)
    return project


async def delete_project(
    session: AsyncSession,
    *,
    owner: User,
    project_id: UUID,
    request_id: str | None = None,
) -> None:
    """Delete an owned project and record an audit event."""
    project = await get_owned_project(session, owner=owner, project_id=project_id)
    deleted_id = project.id
    deleted_name = project.name

    await session.delete(project)
    session.add(
        AuditEvent(
            actor_user_id=owner.id,
            action="project.deleted",
            resource_type="project",
            resource_id=deleted_id,
            metadata_json={"name": deleted_name},
            request_id=request_id,
        )
    )
    await session.commit()
