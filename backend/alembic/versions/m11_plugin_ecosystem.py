"""Milestone 11 plugin metadata and audit tables."""
from alembic import op
import sqlalchemy as sa
revision = "m11plugins01"
down_revision = "m9merge01"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("plugin_installs",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("organization_id", sa.String(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plugin_id", sa.String(), nullable=False),
        sa.Column("version", sa.String(), nullable=False),
        sa.Column("config_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("permissions_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("status", sa.String(), nullable=False, server_default="disabled"),
        sa.Column("installed_by", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("organization_id", "plugin_id", name="uq_plugin_install_org_plugin"))
    op.create_index("ix_plugin_installs_organization_id", "plugin_installs", ["organization_id"])
    op.create_table("plugin_audit_events",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("organization_id", sa.String(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plugin_id", sa.String(), nullable=False),
        sa.Column("actor", sa.String(), nullable=False),
        sa.Column("action", sa.String(), nullable=False),
        sa.Column("detail_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(), nullable=True))
    op.create_index("ix_plugin_audit_events_organization_id", "plugin_audit_events", ["organization_id"])
def downgrade():
    op.drop_index("ix_plugin_audit_events_organization_id", table_name="plugin_audit_events")
    op.drop_table("plugin_audit_events")
    op.drop_index("ix_plugin_installs_organization_id", table_name="plugin_installs")
    op.drop_table("plugin_installs")
