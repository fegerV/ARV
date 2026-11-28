"""Add idempotency key to mobile analytics events.

Revision ID: 20261129_1000_add_analytics_event_id
Revises: 20261128_1400_create_device_diagnostics
Create Date: 2026-11-29 10:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261129_1000_add_analytics_event_id"
down_revision: Union[str, None] = "20261128_1400_create_device_diagnostics"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("ar_analytics_events", sa.Column("event_id", sa.String(length=64), nullable=True))
    # Index rather than ALTER CONSTRAINT: SQLite supports this directly.
    op.create_index(
        "uq_analytics_events_event_id", "ar_analytics_events", ["event_id"], unique=True
    )


def downgrade() -> None:
    op.drop_index("uq_analytics_events_event_id", table_name="ar_analytics_events")
    op.drop_column("ar_analytics_events", "event_id")
