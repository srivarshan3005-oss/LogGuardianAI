"""Plugin metadata storage. Plugin packages are never executed by this module."""
from datetime import datetime
from sqlalchemy import Column, String, Text, DateTime, UniqueConstraint, ForeignKey, Index, text
from app.database import Base

class PluginInstall(Base):
    __tablename__ = "plugin_installs"
    id = Column(String, primary_key=True)
    organization_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    plugin_id = Column(String, nullable=False)
    version = Column(String, nullable=False)
    config_json = Column(Text, nullable=False, default="{}")
    permissions_json = Column(Text, nullable=False, default="[]")
    status = Column(String, nullable=False, default="disabled")
    installed_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow)
    __table_args__ = (UniqueConstraint("organization_id", "plugin_id", name="uq_plugin_install_org_plugin"),)

class PluginAuditEvent(Base):
    __tablename__ = "plugin_audit_events"
    id = Column(String, primary_key=True)
    organization_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    plugin_id = Column(String, nullable=False)
    actor = Column(String, nullable=False)
    action = Column(String, nullable=False)
    detail_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime, default=datetime.utcnow)


class AgentToolRegistration(Base):
    """Organisation-scoped opt-in allow-list for installed plugin tools."""
    __tablename__ = "agent_tool_registrations"
    id = Column(String, primary_key=True)
    organization_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    plugin_id = Column(String, nullable=False)
    tool_name = Column(String, nullable=False)
    enabled = Column(String, nullable=False, default="true")
    registered_by = Column(String, nullable=False)
    # Binding captured at registration. NULL (legacy rows) means "unbound" and
    # fails closed: the tool is neither discoverable nor executable until an
    # administrator re-registers it against the currently verified package.
    plugin_version = Column(String, nullable=True)
    package_sha256 = Column(String, nullable=True)
    tool_definition_sha256 = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow)
    __table_args__ = (UniqueConstraint("organization_id", "plugin_id", "tool_name", name="uq_agent_tool_org_plugin_tool"),)

class AgentPrincipalRecord(Base):
    """Only token hashes are persisted; raw principal credentials are returned once."""
    __tablename__ = "agent_principals"
    id = Column(String, primary_key=True)
    organization_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String, nullable=False)
    token_hash = Column(String, nullable=False, unique=True)
    status = Column(String, nullable=False, default="active")
    created_by = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_agent_principal_org_name"),)

class AgentActionApproval(Base):
    """One-shot, exact-input human approval. input_json is purged at decision/expiry."""
    __tablename__ = "agent_action_approvals"
    id = Column(String, primary_key=True)
    organization_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    principal_id = Column(String, nullable=False, index=True)
    requested_by = Column(String, nullable=False)
    # Human administrator who caused an internal-agent/workflow request (server-set).
    # That user can never decide the approval (no self-approval, D4).
    initiated_by = Column(String, nullable=True)
    plugin_id = Column(String, nullable=False)
    tool_name = Column(String, nullable=False)
    input_json = Column(Text, nullable=True)
    input_sha256 = Column(String, nullable=False)
    # Package/tool-definition hashes in force when the action was requested.
    # Execution is refused if the live verified package no longer matches.
    package_sha256 = Column(String, nullable=True)
    tool_definition_sha256 = Column(String, nullable=True)
    status = Column(String, nullable=False, default="pending", index=True)
    expires_at = Column(DateTime, nullable=False, index=True)
    decided_by = Column(String, nullable=True)
    decided_at = Column(DateTime, nullable=True)
    consumed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    __table_args__ = (Index("uq_agent_action_pending_dedupe",
        "organization_id", "principal_id", "plugin_id", "tool_name", "input_sha256",
        unique=True, postgresql_where=text("status = 'pending'"), sqlite_where=text("status = 'pending'")),)

class AgentGatewayAudit(Base):
    """Write-ahead audit records; no secrets or canonical tool inputs are stored."""
    __tablename__ = "agent_gateway_audit"
    id = Column(String, primary_key=True)
    organization_id = Column(String, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    principal_id = Column(String, nullable=True)
    actor_id = Column(String, nullable=False)
    action = Column(String, nullable=False)
    plugin_id = Column(String, nullable=True)
    tool_name = Column(String, nullable=True)
    approval_id = Column(String, nullable=True)
    detail_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime, default=datetime.utcnow)
