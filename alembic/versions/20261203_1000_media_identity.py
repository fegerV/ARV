"""Add nullable content hashes; existing media is backfilled explicitly."""
import sqlalchemy as sa
from alembic import op

revision = "20261203_1000_media_identity"
down_revision = "20261201_1000_nullable_vs_legacy"
branch_labels = None
depends_on = None


def upgrade():
    for table, columns in (
        ("ar_content", (sa.Column("marker_checksum", sa.String(64)), sa.Column("marker_size_bytes", sa.BigInteger()))),
        ("videos", (sa.Column("checksum", sa.String(64)), sa.Column("upload_key", sa.String(64)))),
    ):
        existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}
        for column in columns:
            if column.name not in existing:
                op.add_column(table, column)
    constraints = {c["name"] for c in sa.inspect(op.get_bind()).get_unique_constraints("videos")}
    if "uq_video_upload_key" not in constraints:
        with op.batch_alter_table("videos") as batch:
            batch.create_unique_constraint("uq_video_upload_key", ["ar_content_id", "upload_key"])


def downgrade():
    with op.batch_alter_table("videos") as batch:
        batch.drop_constraint("uq_video_upload_key", type_="unique")
    for table, columns in (("ar_content", ("marker_checksum", "marker_size_bytes")), ("videos", ("checksum", "upload_key"))):
        with op.batch_alter_table(table) as batch:
            for column in columns:
                batch.drop_column(column)
