"""Add distinct analytics events (QR, manifest, marker, playback).

Revision ID: 20261127_1200_create_analytics_events
Revises: 20260914_1400_backup_verification
Create Date: 2026-11-27 12:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20261127_1200_create_analytics_events"
down_revision: Union[str, None] = "20260914_1400_backup_verification"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ar_analytics_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ar_content_id", sa.Integer(), sa.ForeignKey("ar_content.id"), nullable=False),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("projects.id"), nullable=True),
        sa.Column("company_id", sa.Integer(), sa.ForeignKey("companies.id"), nullable=True),
        sa.Column("session_id", sa.String(length=36), nullable=True),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column(
            "data",
            sa.JSON().with_variant(postgresql.JSONB(), "postgresql"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_ar_analytics_events_created_at", "ar_analytics_events", ["created_at"])
    op.create_index(
        "ix_ar_analytics_events_content_type",
        "ar_analytics_events",
        ["ar_content_id", "event_type"],
    )
    op.create_index(
        "ix_ar_analytics_events_session_id",
        "ar_analytics_events",
        ["session_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_ar_analytics_events_session_id", table_name="ar_analytics_events")
    op.drop_index("ix_ar_analytics_events_content_type", table_name="ar_analytics_events")
    op.drop_index("ix_ar_analytics_events_created_at", table_name="ar_analytics_events")
    op.drop_table("ar_analytics_events")
