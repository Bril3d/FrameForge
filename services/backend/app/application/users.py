from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AuthenticationError
from app.core.security import AuthenticatedPrincipal
from app.infrastructure.models import User, utc_now


async def ensure_user_for_principal(
    session: AsyncSession,
    principal: AuthenticatedPrincipal,
) -> User:
    """Resolve or provision the application User linked to a Better Auth identity."""
    if not principal.email:
        raise AuthenticationError("Authenticated token is missing an email claim.")

    existing = (
        await session.execute(select(User).where(User.auth_user_id == principal.subject))
    ).scalar_one_or_none()
    if existing is not None:
        if existing.email != principal.email or existing.display_name != principal.name:
            existing.email = principal.email
            existing.display_name = principal.name
            await session.commit()
            await session.refresh(existing)
        return existing

    stmt = pg_insert(User).values(
        id=uuid4(),
        auth_user_id=principal.subject,
        email=principal.email,
        display_name=principal.name,
        created_at=utc_now(),
        updated_at=utc_now(),
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=[User.auth_user_id],
        set_={
            "email": stmt.excluded.email,
            "display_name": stmt.excluded.display_name,
            "updated_at": utc_now(),
        },
    )
    try:
        async with session.begin_nested():
            await session.execute(stmt)
    except IntegrityError:
        # Concurrent first-request provisioning may collide on unique indexes; re-select below.
        pass

    result = await session.execute(select(User).where(User.auth_user_id == principal.subject))
    user = result.scalar_one()
    await session.commit()
    return user
