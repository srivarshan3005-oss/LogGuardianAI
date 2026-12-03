"""Bind agent tool registrations/approvals to plugin version, package hash and tool-definition hash."""
from alembic import op
import sqlalchemy as sa

revision = "s4agentbind02"
down_revision = "s4agentgw01"
branch_labels = None
depends_on = None


def upgrade():
    # Nullable on purpose: pre-existing rows stay "unbound" and fail closed.
    op.add_column("agent_tool_registrations", sa.Column("plugin_version", sa.String(), nullable=True))
    op.add_column("agent_tool_registrations", sa.Column("package_sha256", sa.String(), nullable=True))
    op.add_column("agent_tool_registrations", sa.Column("tool_definition_sha256", sa.String(), nullable=True))
    op.add_column("agent_action_approvals", sa.Column("initiated_by", sa.String(), nullable=True))
    op.add_column("agent_action_approvals", sa.Column("package_sha256", sa.String(), nullable=True))
    op.add_column("agent_action_approvals", sa.Column("tool_definition_sha256", sa.String(), nullable=True))


def downgrade():
    op.drop_column("agent_action_approvals", "initiated_by")
    op.drop_column("agent_action_approvals", "tool_definition_sha256")
    op.drop_column("agent_action_approvals", "package_sha256")
    op.drop_column("agent_tool_registrations", "tool_definition_sha256")
    op.drop_column("agent_tool_registrations", "package_sha256")
    op.drop_column("agent_tool_registrations", "plugin_version")
