"""Persist non-secret HR JDBC settings."""
from alembic import op
import sqlalchemy as sa


revision = "b17f8d4a0c6e"
down_revision = "47b8c2f0e5a1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "hr_connection_settings",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), server_default="", nullable=False),
        sa.Column("database_type", sa.String(length=64), server_default="Other", nullable=False),
        sa.Column("driver_id", sa.String(length=64), server_default="", nullable=False),
        sa.Column("jdbc_url", sa.String(length=2048), server_default="", nullable=False),
        sa.Column("username", sa.String(length=256), server_default="", nullable=False),
        sa.Column("timeout_seconds", sa.Integer(), server_default="10", nullable=False),
        sa.Column("max_rows", sa.Integer(), server_default="1000", nullable=False),
        sa.Column("sql", sa.Text(), server_default="", nullable=False),
        sa.CheckConstraint("id = 1", name="ck_hr_connection_settings_singleton"),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade():
    op.drop_table("hr_connection_settings")
