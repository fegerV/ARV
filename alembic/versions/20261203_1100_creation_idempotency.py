"""Add an optional creation key so a retried create cannot duplicate content."""
import sqlalchemy as sa
from alembic import op

revision = "20261203_1100_creation_idempotency"
down_revision = "20261203_1000_media_identity"
branch_labels = None
depends_on = None

CONSTRAINT = "uq_ar_content_company_creation_key"


def upgrade():
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("ar_content")}
    if "creation_key" not in existing:
        op.add_column("ar_content", sa.Column("creation_key", sa.String(64), nullable=True))
    constraints = {c["name"] for c in sa.inspect(op.get_bind()).get_unique_constraints("ar_content")}
    if CONSTRAINT not in constraints:
        with op.batch_alter_table("ar_content") as batch:
            batch.create_unique_constraint(CONSTRAINT, ["company_id", "creation_key"])


def downgrade():
    with op.batch_alter_table("ar_content") as batch:
        batch.drop_constraint(CONSTRAINT, type_="unique")
        batch.drop_column("creation_key")
