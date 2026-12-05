"""phase 7 build sandbox metadata and isolation tracking fields

Revision ID: 0007_phase7_build_metadata
Revises: 0006_phase6_generation_metadata
Create Date: 2026-12-05 15:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_phase7_build_metadata"
down_revision: str | Sequence[str] | None = "0006_phase6_generation_metadata"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("builds", sa.Column("project_id", sa.UUID(), nullable=True))
    op.execute(
        "UPDATE builds b SET project_id = g.project_id "
        "FROM generations g WHERE b.generation_id = g.id AND b.project_id IS NULL"
    )
    op.alter_column("builds", "project_id", nullable=False)

    op.add_column("builds", sa.Column("job_id", sa.UUID(), nullable=True))
    op.add_column(
        "builds",
        sa.Column(
            "sandbox_mode",
            sa.String(length=32),
            server_default=sa.text("'local_dev_stub'"),
            nullable=False,
        ),
    )
    op.add_column(
        "builds",
        sa.Column(
            "isolation_verified",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column("builds", sa.Column("artifact_prefix", sa.String(length=512), nullable=True))
    op.add_column(
        "builds",
        sa.Column(
            "artifact_manifest_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column("builds", sa.Column("error_code", sa.String(length=64), nullable=True))

    op.create_foreign_key(
        "fk_builds_project_id_projects",
        "builds",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_foreign_key(
        "fk_builds_job_id_jobs",
        "builds",
        "jobs",
        ["job_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_builds_project_id"), "builds", ["project_id"], unique=False)
    op.create_index(op.f("ix_builds_job_id"), "builds", ["job_id"], unique=False)
    op.create_index(
        "ix_builds_project_created_at",
        "builds",
        ["project_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_builds_project_created_at", table_name="builds")
    op.drop_index(op.f("ix_builds_job_id"), table_name="builds")
    op.drop_index(op.f("ix_builds_project_id"), table_name="builds")
    op.drop_constraint("fk_builds_job_id_jobs", "builds", type_="foreignkey")
    op.drop_constraint("fk_builds_project_id_projects", "builds", type_="foreignkey")
    op.drop_column("builds", "error_code")
    op.drop_column("builds", "artifact_manifest_json")
    op.drop_column("builds", "artifact_prefix")
    op.drop_column("builds", "isolation_verified")
    op.drop_column("builds", "sandbox_mode")
    op.drop_column("builds", "job_id")
    op.drop_column("builds", "project_id")
