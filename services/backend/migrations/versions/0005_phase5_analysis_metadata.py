"""phase 5 analysis job link and runtime versions

Revision ID: 0005_phase5_analysis_metadata
Revises: 0004_phase4_assets_jobs_outbox
Create Date: 2026-12-05 13:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_phase5_analysis_metadata"
down_revision: str | Sequence[str] | None = "0004_phase4_assets_jobs_outbox"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("analyses", sa.Column("job_id", sa.UUID(), nullable=True))
    op.add_column(
        "analyses",
        sa.Column(
            "runtime_versions",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column("analyses", sa.Column("error_code", sa.String(length=64), nullable=True))
    op.create_foreign_key(
        "fk_analyses_job_id_jobs",
        "analyses",
        "jobs",
        ["job_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_analyses_job_id"), "analyses", ["job_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_analyses_job_id"), table_name="analyses")
    op.drop_constraint("fk_analyses_job_id_jobs", "analyses", type_="foreignkey")
    op.drop_column("analyses", "error_code")
    op.drop_column("analyses", "runtime_versions")
    op.drop_column("analyses", "job_id")
