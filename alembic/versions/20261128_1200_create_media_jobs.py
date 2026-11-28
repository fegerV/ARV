"""Add durable media-processing jobs.

Revision ID: 20261128_1200_create_media_jobs
Revises: 20261127_1200_create_analytics_events
Create Date: 2026-11-28 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261128_1200_create_media_jobs"
down_revision: Union[str, None] = "20261127_1200_create_analytics_events"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "media_jobs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("video_id", sa.Integer(), sa.ForeignKey("videos.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ar_content_id", sa.Integer(), sa.ForeignKey("ar_content.id", ondelete="CASCADE"), nullable=True),
        sa.Column("job_type", sa.String(length=30), nullable=False, server_default="thumbnail"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.String(length=1000), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_media_jobs_status", "media_jobs", ["status", "created_at"])
    op.create_index("ix_media_jobs_video_type", "media_jobs", ["video_id", "job_type"])


def downgrade() -> None:
    op.drop_index("ix_media_jobs_video_type", table_name="media_jobs")
    op.drop_index("ix_media_jobs_status", table_name="media_jobs")
    op.drop_table("media_jobs")
