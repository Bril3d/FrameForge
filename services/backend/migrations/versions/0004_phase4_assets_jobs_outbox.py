"""phase 4 assets, jobs, and transactional outbox

Revision ID: 0004_phase4_assets_jobs_outbox
Revises: 0003_core_domain_models
Create Date: 2026-12-05 13:10:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "0004_phase4_assets_jobs_outbox"
down_revision: str | Sequence[str] | None = "0003_core_domain_models"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("assets", sa.Column("original_filename", sa.String(length=255), nullable=True))
    op.add_column(
        "assets", sa.Column("normalized_object_key", sa.String(length=512), nullable=True)
    )
    op.add_column("assets", sa.Column("normalized_mime_type", sa.String(length=128), nullable=True))
    op.add_column("assets", sa.Column("normalized_byte_size", sa.BigInteger(), nullable=True))
    op.add_column("assets", sa.Column("color_mode", sa.String(length=32), nullable=True))
    op.add_column(
        "assets",
        sa.Column("exif_stripped", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column(
        "assets",
        sa.Column(
            "orientation_normalized",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column("assets", sa.Column("error_code", sa.String(length=64), nullable=True))
    op.create_unique_constraint(
        "uq_assets_normalized_object_key", "assets", ["normalized_object_key"]
    )

    op.add_column("jobs", sa.Column("asset_id", sa.UUID(), nullable=True))
    op.add_column("jobs", sa.Column("idempotency_key", sa.String(length=128), nullable=True))
    op.add_column(
        "jobs",
        sa.Column("max_retries", sa.Integer(), server_default=sa.text("2"), nullable=False),
    )
    op.add_column("jobs", sa.Column("error_detail", sa.Text(), nullable=True))
    op.add_column(
        "jobs",
        sa.Column(
            "payload_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.add_column(
        "jobs",
        sa.Column(
            "result_json",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )
    op.create_foreign_key(
        "fk_jobs_asset_id_assets",
        "jobs",
        "assets",
        ["asset_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_jobs_asset_id"), "jobs", ["asset_id"], unique=False)
    op.create_index(
        "uq_jobs_owner_type_idempotency",
        "jobs",
        ["owner_id", "job_type", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "outbox_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("aggregate_type", sa.String(length=64), nullable=False),
        sa.Column("aggregate_id", sa.UUID(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("payload_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_outbox_events_aggregate",
        "outbox_events",
        ["aggregate_type", "aggregate_id"],
        unique=False,
    )
    op.create_index(
        "ix_outbox_events_status_available_at",
        "outbox_events",
        ["status", "available_at"],
        unique=False,
    )
    op.create_index(op.f("ix_outbox_events_status"), "outbox_events", ["status"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_outbox_events_status"), table_name="outbox_events")
    op.drop_index("ix_outbox_events_status_available_at", table_name="outbox_events")
    op.drop_index("ix_outbox_events_aggregate", table_name="outbox_events")
    op.drop_table("outbox_events")

    op.drop_index("uq_jobs_owner_type_idempotency", table_name="jobs")
    op.drop_index(op.f("ix_jobs_asset_id"), table_name="jobs")
    op.drop_constraint("fk_jobs_asset_id_assets", "jobs", type_="foreignkey")
    op.drop_column("jobs", "result_json")
    op.drop_column("jobs", "payload_json")
    op.drop_column("jobs", "error_detail")
    op.drop_column("jobs", "max_retries")
    op.drop_column("jobs", "idempotency_key")
    op.drop_column("jobs", "asset_id")

    op.drop_constraint("uq_assets_normalized_object_key", "assets", type_="unique")
    op.drop_column("assets", "error_code")
    op.drop_column("assets", "orientation_normalized")
    op.drop_column("assets", "exif_stripped")
    op.drop_column("assets", "color_mode")
    op.drop_column("assets", "normalized_byte_size")
    op.drop_column("assets", "normalized_mime_type")
    op.drop_column("assets", "normalized_object_key")
    op.drop_column("assets", "original_filename")
