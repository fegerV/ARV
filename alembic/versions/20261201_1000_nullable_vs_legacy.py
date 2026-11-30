"""Allow current ORM inserts without discarding legacy schedule data.

The initial schema required schedule_type and is_active without server defaults.
Current schedules use timestamp windows and status instead. start_date, end_date
and days_of_week are already nullable; keep all five legacy columns and values.
No schedule times, statuses, foreign keys or user data change on upgrade.
"""

import sqlalchemy as sa
from alembic import op

revision = "20261201_1000_nullable_vs_legacy"
down_revision = "20261129_1000_add_analytics_event_id"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {c["name"]: c for c in sa.inspect(op.get_bind()).get_columns("video_schedules")}
    # SQLite's initial migration may create the current ORM schema directly.
    with op.batch_alter_table("video_schedules") as batch:
        for name in ("schedule_type", "is_active"):
            if name in columns:
                batch.alter_column(name, existing_type=columns[name]["type"], nullable=True)


def downgrade() -> None:
    columns = {c["name"]: c for c in sa.inspect(op.get_bind()).get_columns("video_schedules")}
    # Only rows inserted by the current ORM need legacy values for rollback.
    # Leave every existing non-null legacy value untouched.
    if "schedule_type" in columns:
        op.execute("UPDATE video_schedules SET schedule_type = 'date_range' WHERE schedule_type IS NULL")
    if "is_active" in columns:
        op.execute("UPDATE video_schedules SET is_active = (status = 'active') WHERE is_active IS NULL")
    with op.batch_alter_table("video_schedules") as batch:
        for name in ("schedule_type", "is_active"):
            if name in columns:
                batch.alter_column(name, existing_type=columns[name]["type"], nullable=False)
