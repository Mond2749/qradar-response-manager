"""STEP 8 template output settings."""
import sqlalchemy as sa
from alembic import op

revision = "e801ace81a01"
down_revision = "e701ace71a01"
branch_labels = depends_on = None


def upgrade():
    op.add_column("document_template", sa.Column("options", sa.JSON(), nullable=False, server_default="{}"))


def downgrade():
    op.drop_column("document_template", "options")
