"""승인한 메일과 첨부 원본 및 SMTP 처리 결과."""
import sqlalchemy as sa
from alembic import op

revision = "e901ace91a01"
down_revision = "e801ace81a01"
branch_labels = depends_on = None


def upgrade():
    op.create_table("mail_dispatch",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("subject_id", sa.Integer(), sa.ForeignKey("subject_case.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("attachment", sa.LargeBinary(), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.UniqueConstraint("subject_id", "version", name="uq_mail_version"))


def downgrade():
    op.drop_table("mail_dispatch")
