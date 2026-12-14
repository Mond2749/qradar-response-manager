"""STEP 7 manual directory and review grouping."""
import sqlalchemy as sa
from alembic import op

revision = "e701ace71a01"
down_revision = "d630fb5182aa"
branch_labels = depends_on = None


def upgrade():
    for key in ("department", "position"):
        op.add_column("employee", sa.Column(key, sa.String(), nullable=False, server_default=""))
    op.add_column("subject_case", sa.Column("review_parent", sa.Integer(), sa.ForeignKey("subject_case.id")))
    op.create_index("ix_subject_case_review_parent", "subject_case", ["review_parent"])
    op.add_column("subject_case", sa.Column("review", sa.JSON(), nullable=False, server_default="{}"))


def downgrade():
    op.drop_column("subject_case", "review")
    op.drop_column("subject_case", "review_parent")
    for key in ("department", "position"):
        op.drop_column("employee", key)
