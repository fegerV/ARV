"""Extend media_jobs with leases, backoff and DB-level dedupe.

Revision ID: 20261128_1300_extend_media_jobs
Revises: 20261128_1200_create_media_jobs
Create Date: 2026-11-28 13:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261128_1300_extend_media_jobs"
down_revision: Union[str, None] = "20261128_1200_create_media_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for column in (
        sa.Column("worker_id", sa.String(length=64), nullable=True),
        sa.Column("lease_until", sa.DateTime(), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(), nullable=True),
        sa.Column("available_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
    ):
        op.add_column("media_jobs", column)

    # A crashed worker leaves rows in `processing`; they must be reclaimable.
    op.execute(
        "UPDATE media_jobs SET status = 'pending', worker_id = NULL, lease_until = NULL "
        "WHERE status = 'processing'"
    )
    # Collapse duplicate live jobs before adding the uniqueness guarantee.
    op.execute(
        "DELETE FROM media_jobs WHERE status IN ('pending', 'processing') AND id NOT IN "
        "(SELECT MIN(id) FROM media_jobs WHERE status IN ('pending', 'processing') "
        "GROUP BY video_id, job_type)"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_media_jobs_live "
        "ON media_jobs (video_id, job_type) WHERE status IN ('pending', 'processing')"
    )
    op.create_index("ix_media_jobs_lease", "media_jobs", ["lease_until"])
    op.create_index("ix_media_jobs_available", "media_jobs", ["status", "available_at", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_media_jobs_available", table_name="media_jobs")
    op.drop_index("ix_media_jobs_lease", table_name="media_jobs")
    op.execute("DROP INDEX IF EXISTS uq_media_jobs_live")
    for name in ("max_attempts", "completed_at", "available_at", "heartbeat_at", "lease_until", "worker_id"):
        op.drop_column("media_jobs", name)
