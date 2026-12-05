"""phase 6 generation metadata and immutable versioning fields

Revision ID: 0006_phase6_generation_metadata
Revises: 0005_phase5_analysis_metadata
Create Date: 2026-12-05 14:25:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_phase6_generation_metadata"
down_revision: str | Sequence[str] | None = "0005_phase5_analysis_metadata"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("generations", sa.Column("job_id", sa.UUID(), nullable=True))
    op.add_column(
        "generations",
        sa.Column(
            "provider_name",
            sa.String(length=64),
            server_default=sa.text("'gemini'"),
            nullable=False,
        ),
    )
    op.add_column(
        "generations",
        sa.Column(
            "prompt_version",
            sa.String(length=64),
            server_default=sa.text("'phase6-v1'"),
            nullable=False,
        ),
    )
    op.add_column("generations", sa.Column("refinement_notes", sa.Text(), nullable=True))
    op.add_column(
        "generations",
        sa.Column(
            "clarification_notes",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "generations",
        sa.Column(
            "repair_iterations",
            sa.Integer(),
            server_default=sa.text("0"),
            nullable=False,
        ),
    )
    op.add_column(
        "generations",
        sa.Column(
            "token_usage_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column("generations", sa.Column("rendered_prefix", sa.String(length=512), nullable=True))
    op.add_column(
        "generations",
        sa.Column(
            "rendered_manifest_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column("generations", sa.Column("error_code", sa.String(length=64), nullable=True))
    op.add_column("generations", sa.Column("duration_ms", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_generations_job_id_jobs",
        "generations",
        "jobs",
        ["job_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_generations_job_id"), "generations", ["job_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_generations_job_id"), table_name="generations")
    op.drop_constraint("fk_generations_job_id_jobs", "generations", type_="foreignkey")
    op.drop_column("generations", "duration_ms")
    op.drop_column("generations", "error_code")
    op.drop_column("generations", "rendered_manifest_json")
    op.drop_column("generations", "rendered_prefix")
    op.drop_column("generations", "token_usage_json")
    op.drop_column("generations", "repair_iterations")
    op.drop_column("generations", "clarification_notes")
    op.drop_column("generations", "refinement_notes")
    op.drop_column("generations", "prompt_version")
    op.drop_column("generations", "provider_name")
    op.drop_column("generations", "job_id")
