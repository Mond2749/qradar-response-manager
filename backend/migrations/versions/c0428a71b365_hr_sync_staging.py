"""Add staged HR synchronization and history."""
from alembic import op
import sqlalchemy as sa


revision = "c0428a71b365"
down_revision = "b17f8d4a0c6e"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "hr_connection_settings",
        sa.Column("field_mapping", sa.JSON(), server_default="{}", nullable=False),
    )
    op.create_table(
        "hr_sync_run",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("driver_id", sa.String(), nullable=False),
        sa.Column("query_sha256", sa.String(), nullable=False),
        sa.Column("field_mapping", sa.JSON(), nullable=False),
        sa.Column("row_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("staged_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("invalid_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("invalid_row_numbers", sa.JSON(), server_default="[]", nullable=False),
        sa.Column("trace_id", sa.String(), server_default="", nullable=False),
        sa.Column("failure_reason", sa.String(), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('staged', 'completed', 'cancelled', 'failed')",
            name="ck_hr_sync_run_status",
        ),
        sa.CheckConstraint(
            "row_count >= 0 AND staged_count >= 0 AND invalid_count >= 0",
            name="ck_hr_sync_run_counts",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "hr_staged_employee",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.String(), nullable=False),
        sa.Column("user_name", sa.String(), nullable=False),
        sa.Column("email", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["hr_sync_run.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "row_number", name="uq_hr_staged_employee_row"),
    )
    op.create_index("ix_hr_staged_employee_run_id", "hr_staged_employee", ["run_id"])


def downgrade():
    op.drop_index("ix_hr_staged_employee_run_id", table_name="hr_staged_employee")
    op.drop_table("hr_staged_employee")
    op.drop_table("hr_sync_run")
    op.drop_column("hr_connection_settings", "field_mapping")
