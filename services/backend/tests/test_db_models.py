import uuid

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.infrastructure.models import (
    Analysis,
    Asset,
    AuditEvent,
    Build,
    EvaluationRun,
    Generation,
    Job,
    Project,
    User,
)


async def test_relational_models_and_constraints(db_session: AsyncSession) -> None:
    user = User(
        auth_user_id=f"auth-{uuid.uuid4()}",
        email=f"owner-{uuid.uuid4()}@example.com",
        display_name="Owner",
    )
    db_session.add(user)
    await db_session.flush()

    project = Project(
        owner_id=user.id,
        name="Landing Page",
        description="Hero + pricing",
    )
    db_session.add(project)
    await db_session.flush()

    asset = Asset(
        project_id=project.id,
        owner_id=user.id,
        object_key=f"uploads/{project.id}/screen.png",
        mime_type="image/png",
        byte_size=1024,
        width=1440,
        height=900,
        checksum_sha256="a" * 64,
    )
    db_session.add(asset)
    await db_session.flush()

    analysis = Analysis(
        project_id=project.id,
        asset_id=asset.id,
        vision_model_version="baseline-v1",
        ocr_output={"blocks": []},
        detected_regions=[],
        layout_observations={},
    )
    db_session.add(analysis)
    await db_session.flush()

    generation = Generation(
        project_id=project.id,
        analysis_id=analysis.id,
        version=1,
        spec_schema_version="1.0",
        design_spec={"components": []},
        generator_version="det-v1",
        model_version="none",
    )
    db_session.add(generation)
    await db_session.flush()

    build = Build(
        project_id=project.id,
        generation_id=generation.id,
        build_image_version="node-24-v1",
        status="queued",
    )
    db_session.add(build)
    await db_session.flush()

    eval_run = EvaluationRun(
        generation_id=generation.id,
        build_id=build.id,
        metrics={"ssim": 0.0},
        test_results={},
        evaluator_version="eval-v1",
    )
    job = Job(
        owner_id=user.id,
        project_id=project.id,
        job_type="analyze_asset",
        status="queued",
        stage="created",
    )
    audit = AuditEvent(
        actor_user_id=user.id,
        action="project.created",
        resource_type="project",
        resource_id=project.id,
        metadata_json={"name": project.name},
    )
    db_session.add_all([eval_run, job, audit])
    await db_session.commit()

    assert user.id is not None
    assert user.created_at.tzinfo is not None
    assert project.owner_id == user.id
    assert generation.version == 1

    # Verify unique (project_id, version) constraint on generations
    duplicate_generation = Generation(
        project_id=project.id,
        analysis_id=analysis.id,
        version=1,
        spec_schema_version="1.0",
        design_spec={"components": []},
        generator_version="det-v1",
        model_version="none",
    )
    db_session.add(duplicate_generation)
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()
