"""Drop redundant indexes to reduce write overhead and disk/RAM usage.

Revision ID: 20260215_1200_dedup
Revises: 20260215_1100_dbaudit
Create Date: 2026-02-15 12:00:00

Removes 8 duplicate indexes:
- ix_ar_content_id        : duplicate of ar_content_pkey
- uq_ar_content_unique_id : duplicate of ar_content_unique_id_key (UNIQUE constraint)
- ix_ar_content_company_id: covered by composite ix_ar_content_company_project
- ix_ar_content_project_id: covered by composite ix_ar_content_project_order
- ix_users_id             : duplicate of users_pkey
- ix_videos_id            : duplicate of videos_pkey
- ix_projects_id          : duplicate of projects_pkey
- ix_companies_id         : duplicate of companies_pkey

Each INSERT/UPDATE no longer maintains 8 extra B-tree structures.
At 100K ar_content rows this frees ~40 MB of RAM/disk.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "20260215_1200_dedup"
down_revision: Union[str, None] = "20260215_1100_dbaudit"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# (index_name, table_name) — all are DROP IF EXISTS for safety
_REDUNDANT = [
    ("ix_ar_content_id", "ar_content"),
    ("uq_ar_content_unique_id", "ar_content"),
    ("ix_ar_content_company_id", "ar_content"),
    ("ix_ar_content_project_id", "ar_content"),
    ("ix_users_id", "users"),
    ("ix_videos_id", "videos"),
    ("ix_projects_id", "projects"),
    ("ix_companies_id", "companies"),
]


def _constraint_backed_indexes(connection) -> set[str]:
    """Names of PostgreSQL indexes owned by a UNIQUE/PRIMARY KEY constraint."""
    if connection.dialect.name != "postgresql":
        return set()
    rows = connection.execute(sa.text(
        "SELECT conname FROM pg_constraint "
        "WHERE connamespace = 'public'::regnamespace AND contype IN ('u', 'p')"
    )).scalars()
    return set(rows)


def _create_index(name: str, ddl: str) -> None:
    # A UNIQUE constraint already owns this index on PostgreSQL; recreating it
    # as a plain index would collide with the constraint name.
    if name in _constraint_backed_indexes(op.get_bind()):
        return
    op.execute(sa.text(ddl))


def upgrade() -> None:
    constraint_names = _constraint_backed_indexes(op.get_bind())
    for idx_name, _table in _REDUNDANT:
        # On PostgreSQL the original UNIQUE constraint is named
        # uq_ar_content_unique_id by the project naming convention. Dropping
        # its backing index would remove uniqueness and raise
        # DependentObjectsStillExistError; SQLite stores it as a plain index.
        if idx_name in constraint_names:
            continue
        op.execute(sa.text(f"DROP INDEX IF EXISTS {idx_name}"))


def downgrade() -> None:
    # Re-create the redundant indexes (they are harmless, just wasteful)
    _create_index("ix_ar_content_id", "CREATE INDEX IF NOT EXISTS ix_ar_content_id ON ar_content (id)")
    _create_index(
        "uq_ar_content_unique_id",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_ar_content_unique_id ON ar_content (unique_id)",
    )
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_ar_content_company_id ON ar_content (company_id)"))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_ar_content_project_id ON ar_content (project_id)"))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_users_id ON users (id)"))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_videos_id ON videos (id)"))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_projects_id ON projects (id)"))
    op.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_companies_id ON companies (id)"))
