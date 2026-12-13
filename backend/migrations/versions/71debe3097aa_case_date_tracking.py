"""Store an explicit, nullable subject request timestamp."""
from alembic import op
import sqlalchemy as sa


revision = "71debe3097aa"
down_revision = "4f52c9a381d0"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("subject_case", sa.Column("requested_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("subject_case", "requested_at")
