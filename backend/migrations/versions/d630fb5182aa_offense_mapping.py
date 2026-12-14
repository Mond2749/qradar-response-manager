"""Preserve QRadar responses and add policy matching options."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = "d630fb5182aa"
down_revision = "c0428a71b365"
branch_labels = depends_on = None

TEXT = ("description", "offense_type", "offense_source", "qradar_status", "origin")
TIMES = ("first_persisted_time", "last_updated_time", "last_persisted_time", "close_time")
CONFIG = (
    ("policy", "description_keywords", sa.JSON(), "[]"),
    ("policy", "exclude_keywords", sa.JSON(), "[]"),
    ("policy", "keyword_mode", sa.String(), "contains"),
    ("policy", "keyword_logic", sa.String(), "OR"),
    ("log_source", "source_type", sa.String(), ""),
    ("extraction", "summary_aql", sa.String(), ""),
    ("extraction", "summary_fields", sa.JSON(), "[]"),
)


def upgrade():
    for table, name, kind, default in CONFIG:
        op.add_column(table, sa.Column(name, kind, nullable=False, server_default=default))
    for name in TEXT:
        op.add_column("offense", sa.Column(name, sa.String()))
    for name in TIMES:
        op.add_column("offense", sa.Column(name, sa.DateTime(timezone=True)))
    for name in ("raw_json", "logsource_ids"):
        op.add_column("offense", sa.Column(name, JSONB()))
    op.add_column("offense", sa.Column("manual_policy_id", sa.Integer(), sa.ForeignKey("policy.id")))
    # Previous events were normalized. Never present them as a full QRadar response.
    op.execute("""
        UPDATE offense SET description = event->>'description',
            offense_type = event->>'offense_type', offense_source = event->>'offense_source',
            logsource_ids = (event->'source_ids')::jsonb
    """)


def downgrade():
    for name in (*TEXT, *TIMES, "raw_json", "logsource_ids", "manual_policy_id"):
        op.drop_column("offense", name)
    for table, name, _, _ in CONFIG:
        op.drop_column(table, name)
