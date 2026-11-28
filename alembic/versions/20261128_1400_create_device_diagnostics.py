"""Add privacy-preserving device compatibility diagnostics.

Revision ID: 20261128_1400_create_device_diagnostics
Revises: 20261128_1300_extend_media_jobs
Create Date: 2026-11-28 14:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261128_1400_create_device_diagnostics"
down_revision: Union[str, None] = "20261128_1300_extend_media_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "device_diagnostics",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("event_id", sa.String(length=64), nullable=False, unique=True),
        sa.Column("installation_id", sa.String(length=64), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False, server_default="arcore_check"),
        sa.Column("app_version", sa.String(length=32), nullable=True),
        sa.Column("version_code", sa.Integer(), nullable=True),
        sa.Column("api_level", sa.Integer(), nullable=True),
        sa.Column("android_version", sa.String(length=32), nullable=True),
        sa.Column("manufacturer", sa.String(length=64), nullable=True),
        sa.Column("device_model", sa.String(length=96), nullable=True),
        sa.Column("arcore_version", sa.String(length=32), nullable=True),
        sa.Column("arcore_check", sa.String(length=48), nullable=True),
        sa.Column("arcore_session_result", sa.String(length=48), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_device_diagnostics_event_type", "device_diagnostics", ["event_type", "created_at"])
    op.create_index("ix_device_diagnostics_installation", "device_diagnostics", ["installation_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_device_diagnostics_installation", table_name="device_diagnostics")
    op.drop_index("ix_device_diagnostics_event_type", table_name="device_diagnostics")
    op.drop_table("device_diagnostics")
