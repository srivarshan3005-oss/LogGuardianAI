"""Step 4 Agent Tool Gateway and human action approvals."""
from alembic import op
import sqlalchemy as sa
revision = "s4agentgw01"
down_revision = "m12drift01"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("agent_tool_registrations",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("organization_id", sa.String(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("plugin_id", sa.String(), nullable=False), sa.Column("tool_name", sa.String(), nullable=False),
        sa.Column("enabled", sa.String(), nullable=False, server_default="true"),
        sa.Column("registered_by", sa.String(), nullable=False), sa.Column("created_at", sa.DateTime()), sa.Column("updated_at", sa.DateTime()),
        sa.UniqueConstraint("organization_id", "plugin_id", "tool_name", name="uq_agent_tool_org_plugin_tool"))
    op.create_index("ix_agent_tool_registrations_organization_id", "agent_tool_registrations", ["organization_id"])
    op.create_table("agent_principals",
        sa.Column("id", sa.String(), primary_key=True), sa.Column("organization_id", sa.String(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(), nullable=False), sa.Column("token_hash", sa.String(), nullable=False, unique=True),
        sa.Column("status", sa.String(), nullable=False, server_default="active"), sa.Column("created_by", sa.String(), nullable=False), sa.Column("created_at", sa.DateTime()),
        sa.UniqueConstraint("organization_id", "name", name="uq_agent_principal_org_name"))
    op.create_index("ix_agent_principals_organization_id", "agent_principals", ["organization_id"])
    op.create_table("agent_action_approvals",
        sa.Column("id", sa.String(), primary_key=True), sa.Column("organization_id", sa.String(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("principal_id", sa.String(), nullable=False), sa.Column("requested_by", sa.String(), nullable=False),
        sa.Column("plugin_id", sa.String(), nullable=False), sa.Column("tool_name", sa.String(), nullable=False),
        sa.Column("input_json", sa.Text()), sa.Column("input_sha256", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"), sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("decided_by", sa.String()), sa.Column("decided_at", sa.DateTime()), sa.Column("consumed_at", sa.DateTime()), sa.Column("created_at", sa.DateTime()))
    for col in ["organization_id", "principal_id", "status", "expires_at"]:
        op.create_index("ix_agent_action_approvals_"+col, "agent_action_approvals", [col])
    op.create_index("uq_agent_action_pending_dedupe", "agent_action_approvals",
        ["organization_id", "principal_id", "plugin_id", "tool_name", "input_sha256"],
        unique=True, postgresql_where=sa.text("status = 'pending'"), sqlite_where=sa.text("status = 'pending'"))
    op.create_table("agent_gateway_audit",
        sa.Column("id", sa.String(), primary_key=True), sa.Column("organization_id", sa.String(), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("principal_id", sa.String()), sa.Column("actor_id", sa.String(), nullable=False), sa.Column("action", sa.String(), nullable=False),
        sa.Column("plugin_id", sa.String()), sa.Column("tool_name", sa.String()), sa.Column("approval_id", sa.String()),
        sa.Column("detail_json", sa.Text(), nullable=False, server_default="{}"), sa.Column("created_at", sa.DateTime()))
    op.create_index("ix_agent_gateway_audit_organization_id", "agent_gateway_audit", ["organization_id"])

def downgrade():
    op.drop_index("ix_agent_gateway_audit_organization_id", table_name="agent_gateway_audit")
    op.drop_table("agent_gateway_audit")
    op.drop_index("uq_agent_action_pending_dedupe", table_name="agent_action_approvals")
    for col in ["organization_id", "principal_id", "status", "expires_at"]:
        op.drop_index("ix_agent_action_approvals_"+col, table_name="agent_action_approvals")
    op.drop_table("agent_action_approvals")
    op.drop_index("ix_agent_principals_organization_id", table_name="agent_principals")
    op.drop_table("agent_principals")
    op.drop_index("ix_agent_tool_registrations_organization_id", table_name="agent_tool_registrations")
    op.drop_table("agent_tool_registrations")
