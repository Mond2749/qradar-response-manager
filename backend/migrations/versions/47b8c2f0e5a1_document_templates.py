"""Add scoped, versioned document templates."""
from alembic import op
import sqlalchemy as sa


revision = "47b8c2f0e5a1"
down_revision = "71debe3097aa"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "document_template",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("service_id", sa.Integer(), nullable=True),
        sa.Column("policy_id", sa.Integer(), nullable=True),
        sa.Column("subject_template", sa.String(), server_default="", nullable=False),
        sa.Column("body_template", sa.String(), server_default="", nullable=False),
        sa.Column("columns", sa.JSON(), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("kind IN ('mail', 'summary', 'excel')", name="ck_document_template_kind"),
        sa.CheckConstraint("policy_id IS NULL OR service_id IS NOT NULL", name="ck_document_template_policy_scope"),
        sa.ForeignKeyConstraint(["policy_id"], ["policy.id"]),
        sa.ForeignKeyConstraint(["service_id"], ["service.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_document_template_kind", "document_template", ["kind"])
    op.create_index("ix_document_template_active", "document_template", ["active"])
    op.create_table(
        "document_template_revision",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("template_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["template_id"], ["document_template.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("template_id", "version", name="uq_template_revision_version"),
    )
    op.create_index("ix_document_template_revision_template_id", "document_template_revision", ["template_id"])


def downgrade():
    op.drop_index("ix_document_template_revision_template_id", table_name="document_template_revision")
    op.drop_table("document_template_revision")
    op.drop_index("ix_document_template_active", table_name="document_template")
    op.drop_index("ix_document_template_kind", table_name="document_template")
    op.drop_table("document_template")
