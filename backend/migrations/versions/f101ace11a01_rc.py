"""RC policy, job and audit state."""
import sqlalchemy as sa
from alembic import op

revision = "f101ace11a01"
down_revision = "e901ace91a01"
branch_labels = depends_on = None


def upgrade():
    op.add_column("collection_run_item",sa.Column("stages",sa.JSON(),nullable=False,server_default="{}"))
    op.add_column("employee",sa.Column("manual",sa.Boolean(),nullable=False,server_default="false"))
    for name in ("department","position"):
        op.add_column("hr_staged_employee",sa.Column(name,sa.String(),nullable=False,server_default=""))
    op.add_column("policy", sa.Column("deadline_days",sa.Integer(),nullable=False,server_default="0"))
    for name, key, kind in [("rc_control","key",sa.String()),("rc_audit","id",sa.Integer())]:
        op.create_table(name, sa.Column(key,kind,primary_key=True), sa.Column("data",sa.JSON(),nullable=False))
    if op.get_bind().dialect.name == "postgresql":
        op.execute("""CREATE FUNCTION block_audit_change() RETURNS trigger LANGUAGE plpgsql AS $$
                     BEGIN RAISE EXCEPTION 'append only'; END; $$""")
        op.execute("""CREATE TRIGGER immutable_log BEFORE UPDATE OR DELETE OR TRUNCATE ON rc_audit
                     FOR EACH STATEMENT EXECUTE FUNCTION block_audit_change()""")


def downgrade():
    op.drop_column("collection_run_item","stages")
    op.drop_column("employee","manual")
    for name in ("department","position"):
        op.drop_column("hr_staged_employee",name)
    op.drop_table("rc_audit")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION block_audit_change()")
    op.drop_table("rc_control")
    op.drop_column("policy","deadline_days")
