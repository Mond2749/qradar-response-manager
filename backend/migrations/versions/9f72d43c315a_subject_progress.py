"""소명 진행 상태와 담당자 변경 이력."""
from alembic import op
import sqlalchemy as sa

revision = "9f72d43c315a"
down_revision = "c25f4463ebdc"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("subject_case", sa.Column("progress", sa.String(), nullable=False, server_default="소명 대기"))
    op.add_column("subject_case", sa.Column("progress_version", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("subject_case", sa.Column("completed_at", sa.DateTime(timezone=True)))
    for column in ("review_comment", "response_text", "exclusion_reason"):
        op.add_column("subject_case", sa.Column(column, sa.String(), nullable=False, server_default=""))
    op.create_index("ix_subject_case_progress", "subject_case", ["progress"])
    op.create_check_constraint("ck_case_progress", "subject_case",
        "progress IN ('소명 대기', '소명 진행 중', '회신 완료', '검토 중', '소명 완료', '재소명 요청', '소명 제외')")
    op.create_check_constraint("ck_case_completed", "subject_case",
        "(progress = '소명 완료') = (completed_at IS NOT NULL)")
    op.create_check_constraint("ck_case_exclusion", "subject_case",
        "progress <> '소명 제외' OR trim(exclusion_reason) <> ''")
    op.create_table(
        "subject_progress_history",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("subject_id", sa.Integer(), sa.ForeignKey("subject_case.id"), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("previous", sa.String(), nullable=False),
        sa.Column("current", sa.String(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("reason", sa.String(), nullable=False),
        sa.Column("review_comment", sa.String(), nullable=False),
        sa.Column("response_text", sa.String(), nullable=False),
        sa.Column("exclusion_reason", sa.String(), nullable=False),
        sa.UniqueConstraint("subject_id", "version", name="uq_progress_version"),
    )


def downgrade():
    op.drop_table("subject_progress_history")
    for name in ("ck_case_exclusion", "ck_case_completed", "ck_case_progress"):
        op.drop_constraint(name, "subject_case", type_="check")
    op.drop_index("ix_subject_case_progress", table_name="subject_case")
    for column in ("exclusion_reason", "response_text", "review_comment", "completed_at", "progress_version", "progress"):
        op.drop_column("subject_case", column)
