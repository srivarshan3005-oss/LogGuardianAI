import pytest
from app.services.agent_tool_gateway import canonical_input, MAX_AGENT_INPUT_BYTES, list_tools
from app.plugins.agent_sdk import AgentToolClient, canonical_json
from app.models_plugin import AgentToolRegistration, AgentPrincipalRecord, AgentActionApproval
from types import SimpleNamespace
from datetime import datetime, timedelta
from app.plugins.runtime.errors import ServiceError
from app.services.agent_tool_gateway import decide_approval


@pytest.fixture(autouse=True)
def _clean_agent_gateway_rows(db_session):
    """These tests commit to a shared PostgreSQL database. Remove every agent
    gateway row (and the throwaway second org) before and after each test so
    results never depend on test order or on rows left by a previous test."""
    from app.models import Organization

    def purge():
        db_session.rollback()
        db_session.query(AgentActionApproval).delete(synchronize_session=False)
        db_session.query(AgentToolRegistration).delete(synchronize_session=False)
        db_session.query(AgentPrincipalRecord).delete(synchronize_session=False)
        db_session.query(Organization).filter(
            Organization.slug == "agent-other-org").delete(synchronize_session=False)
        db_session.commit()

    purge()
    yield
    purge()


def test_gateway_canonical_input_is_order_independent():
    a, ah = canonical_input({"z": 2, "a": "value"})
    b, bh = canonical_input({"a": "value", "z": 2})
    assert a == b
    assert ah == bh


def test_gateway_rejects_input_over_8kb():
    with pytest.raises(Exception, match="8 KB"):
        canonical_input({"payload": "x" * MAX_AGENT_INPUT_BYTES})


def test_gateway_rejects_non_finite_numbers():
    with pytest.raises(Exception):
        canonical_input({"value": float("nan")})


def test_sdk_canonicalization_and_size_limit():
    assert canonical_json({"b": 1, "a": 2}) == '{"a":2,"b":1}'
    with pytest.raises(ValueError, match="8 KB"):
        canonical_json({"payload": "x" * 8192})


def test_sdk_requires_secure_remote_transport():
    with pytest.raises(ValueError, match="HTTPS"):
        AgentToolClient("http://example.com", "a" * 40)


def test_registrations_are_scoped_to_organization(db_session, test_org):
    other = type(test_org)(slug="agent-other-org", name="Agent Other Org")
    db_session.add(other)
    db_session.flush()
    db_session.add(AgentToolRegistration(id="agt-org-a", organization_id=test_org.id,
        plugin_id="example-plugin", tool_name="tool_a", enabled="true", registered_by="admin-a"))
    db_session.add(AgentToolRegistration(id="agt-org-b", organization_id=other.id,
        plugin_id="example-plugin", tool_name="tool_b", enabled="true", registered_by="admin-b"))
    db_session.commit()
    assert [x["tool_name"] for x in list_tools(db_session, test_org.id)] == ["tool_a"]


def test_sdk_rejects_lookalike_loopback_hostname():
    with pytest.raises(ValueError, match="HTTPS"):
        AgentToolClient("http://localhost.attacker.invalid", "a" * 40)


def test_agent_principal_owner_cannot_approve_and_input_is_purged(db_session, test_org):
    principal = AgentPrincipalRecord(id="agp-owner-check", organization_id=test_org.id,
        name="owner-check", token_hash="owner-check-token-hash", status="active", created_by="admin-owner")
    approval = AgentActionApproval(id="aap-owner-check", organization_id=test_org.id,
        principal_id=principal.id, requested_by="agent:" + principal.id, plugin_id="example-plugin",
        tool_name="tool_a", input_json='{"x":1}', input_sha256="a" * 64, status="pending",
        expires_at=datetime.utcnow() + timedelta(minutes=5))
    db_session.add_all([principal, approval]); db_session.commit()
    owner = SimpleNamespace(id="admin-owner", role="admin", organization_id=test_org.id)
    with pytest.raises(ServiceError):
        decide_approval(db_session, owner, approval.id, "approved")
    other_admin = SimpleNamespace(id="admin-other", role="admin", organization_id=test_org.id)
    result = decide_approval(db_session, other_admin, approval.id, "approved")
    db_session.refresh(approval)
    assert result["status"] == "approved"
    assert approval.input_json is None
    assert approval.input_sha256 == "a" * 64


def test_approval_list_is_organization_scoped(db_session, test_org):
    other = type(test_org)(slug="approval-other-org", name="Approval Other Org")
    db_session.add(other); db_session.flush()
    common = dict(principal_id="agp-scope", requested_by="agent:agp-scope", plugin_id="example-plugin",
        tool_name="tool_a", input_json='{"x":1}', input_sha256="b" * 64,
        status="pending", expires_at=datetime.utcnow() + timedelta(minutes=5))
    db_session.add_all([
        AgentActionApproval(id="aap-scope-a", organization_id=test_org.id, **common),
        AgentActionApproval(id="aap-scope-b", organization_id=other.id, **common),
    ])
    db_session.commit()
    admin = SimpleNamespace(id="admin-scope", role="admin", organization_id=test_org.id)
    from app.services.agent_tool_gateway import list_approvals
    rows = list_approvals(db_session, admin, "pending")
    assert [r["id"] for r in rows] == ["aap-scope-a"]


class FakePluginService:
    """Controllable stand-in for the plugin runtime service (verification, hashes, execute)."""
    def __init__(self, version="1.0.0", package="p" * 64, tool=None, status="enabled", verified="verified"):
        self.version, self.package, self.status, self.verified = version, package, status, verified
        self.tool = tool or {"name": "tool_a", "description": "d", "permissions": [], "requires_approval": False}
        self.calls = []
    def detail(self, actor, plugin_id):
        return {"status": self.status, "active_version": self.version, "package_sha256": self.package,
                "verification": {"status": self.verified}, "manifest": {"tools": [dict(self.tool)]}}
    def execute(self, actor, plugin_id, tool_name, tool_input, approval_id):
        self.calls.append((plugin_id, tool_name, tool_input, approval_id))
        return {"status": "executed"}


def _bound_setup(db_session, test_org, svc, *, bound=True, approval_status="approved"):
    from app.services import agent_tool_gateway as gateway
    import hashlib
    principal = AgentPrincipalRecord(id="agp-bind", organization_id=test_org.id, name="bind",
        token_hash="bind-token-hash", status="active", created_by="system")
    live = gateway.live_binding(svc.detail(None, "example-plugin"), "tool_a")
    reg = AgentToolRegistration(id="agt-bind", organization_id=test_org.id, plugin_id="example-plugin",
        tool_name="tool_a", enabled="true", registered_by="admin",
        plugin_version=live["version"] if bound else None,
        package_sha256=live["package_sha256"] if bound else None,
        tool_definition_sha256=live["tool_definition_sha256"] if bound else None)
    approval = AgentActionApproval(id="aap-bind", organization_id=test_org.id, principal_id=principal.id,
        requested_by="agent:" + principal.id, plugin_id="example-plugin", tool_name="tool_a", input_json=None,
        input_sha256=hashlib.sha256(b'{"x":1}').hexdigest(), package_sha256=live["package_sha256"],
        tool_definition_sha256=live["tool_definition_sha256"], status=approval_status,
        expires_at=datetime.utcnow() + timedelta(minutes=5), decided_by="admin")
    db_session.add_all([principal, reg, approval]); db_session.commit()
    return principal, reg, approval


def test_approved_action_is_single_use_and_input_bound(db_session, test_org, monkeypatch):
    from app.services import agent_tool_gateway as gateway
    svc = FakePluginService()
    monkeypatch.setattr(gateway, "get_service", lambda: svc)
    principal, _, approval = _bound_setup(db_session, test_org, svc)
    assert gateway.execute_approved(db_session, principal, approval.id, "example-plugin", "tool_a", {"x": 1}) == {"status": "executed"}
    assert len(svc.calls) == 1
    with pytest.raises(ServiceError):
        gateway.execute_approved(db_session, principal, approval.id, "example-plugin", "tool_a", {"x": 1})
    assert len(svc.calls) == 1


@pytest.mark.parametrize("mutate", [
    lambda s: setattr(s, "package", "q" * 64),                       # package swapped, same version
    lambda s: setattr(s, "version", "2.0.0"),                        # version upgraded
    lambda s: s.tool.update(permissions=["network:fetch"]),          # tool definition widened
    lambda s: s.tool.update(requires_approval=True),                 # definition changed
    lambda s: setattr(s, "verified", "failed"),                      # verification no longer holds
    lambda s: setattr(s, "status", "disabled"),                      # plugin disabled
])
def test_execution_blocked_when_live_package_or_tool_drifts(db_session, test_org, monkeypatch, mutate):
    from app.services import agent_tool_gateway as gateway
    svc = FakePluginService()
    monkeypatch.setattr(gateway, "get_service", lambda: svc)
    principal, _, approval = _bound_setup(db_session, test_org, svc)
    mutate(svc)
    with pytest.raises(ServiceError):
        gateway.execute_approved(db_session, principal, approval.id, "example-plugin", "tool_a", {"x": 1})
    assert svc.calls == []
    db_session.refresh(approval)
    assert approval.status == "approved" and approval.consumed_at is None  # blocked before consumption


def test_unbound_legacy_registration_fails_closed(db_session, test_org, monkeypatch):
    from app.services import agent_tool_gateway as gateway
    svc = FakePluginService()
    monkeypatch.setattr(gateway, "get_service", lambda: svc)
    principal, _, approval = _bound_setup(db_session, test_org, svc, bound=False)
    assert gateway.discover_tools(db_session, principal) == []
    with pytest.raises(ServiceError) as e:
        gateway.request_action(db_session, principal, "example-plugin", "tool_a", {"x": 1})
    assert e.value.status == 409
    with pytest.raises(ServiceError):
        gateway.execute_approved(db_session, principal, approval.id, "example-plugin", "tool_a", {"x": 1})
    assert svc.calls == []


def test_discovery_hides_tool_after_package_change(db_session, test_org, monkeypatch):
    from app.services import agent_tool_gateway as gateway
    svc = FakePluginService()
    monkeypatch.setattr(gateway, "get_service", lambda: svc)
    principal, _, _ = _bound_setup(db_session, test_org, svc)
    assert [t["tool_name"] for t in gateway.discover_tools(db_session, principal)] == ["tool_a"]
    svc.package = "z" * 64
    assert gateway.discover_tools(db_session, principal) == []


def test_reregistration_does_not_revive_an_approval_from_the_old_package(db_session, test_org, monkeypatch):
    """Admin re-registers after an upgrade; an approval requested against the OLD package must not run."""
    from app.services import agent_tool_gateway as gateway
    svc = FakePluginService()
    monkeypatch.setattr(gateway, "get_service", lambda: svc)
    principal, reg, approval = _bound_setup(db_session, test_org, svc)
    svc.package = "n" * 64
    new = gateway.live_binding(svc.detail(None, "example-plugin"), "tool_a")
    reg.package_sha256, reg.tool_definition_sha256, reg.plugin_version = (
        new["package_sha256"], new["tool_definition_sha256"], new["version"])
    db_session.commit()
    with pytest.raises(ServiceError):
        gateway.execute_approved(db_session, principal, approval.id, "example-plugin", "tool_a", {"x": 1})
    assert svc.calls == []


def test_binding_mismatch_is_audited(db_session, test_org, monkeypatch):
    from app.services import agent_tool_gateway as gateway
    from app.models_plugin import AgentGatewayAudit
    svc = FakePluginService()
    monkeypatch.setattr(gateway, "get_service", lambda: svc)
    principal, _, approval = _bound_setup(db_session, test_org, svc)
    def count():
        return db_session.query(AgentGatewayAudit).filter_by(
            organization_id=test_org.id, action="execution_blocked_binding_mismatch").count()
    before = count()  # the audit log is append-only, so compare deltas
    svc.package = "m" * 64
    with pytest.raises(ServiceError):
        gateway.execute_approved(db_session, principal, approval.id, "example-plugin", "tool_a", {"x": 1})
    assert count() == before + 1


def test_tool_definition_hash_is_canonical_and_sensitive():
    from app.services.agent_tool_gateway import tool_definition_hash
    a = {"name": "t", "permissions": ["x"], "requires_approval": False}
    assert tool_definition_hash(a) == tool_definition_hash(dict(reversed(list(a.items()))))
    assert tool_definition_hash(a) != tool_definition_hash({**a, "permissions": ["x", "y"]})


def test_expiry_sweep_purges_canonical_input(db_session, test_org):
    principal = AgentPrincipalRecord(id="agp-expiry-check", organization_id=test_org.id,
        name="expiry-check", token_hash="expiry-check-token-hash", status="active", created_by="system")
    approval = AgentActionApproval(id="aap-expiry-check", organization_id=test_org.id,
        principal_id=principal.id, requested_by="agent:" + principal.id, plugin_id="example-plugin",
        tool_name="tool_a", input_json='{"secret_like":"value"}', input_sha256="c" * 64,
        status="pending", expires_at=datetime.utcnow() - timedelta(seconds=1))
    db_session.add_all([principal, approval]); db_session.commit()
    from app.services.agent_tool_gateway import expire_pending_approvals
    assert expire_pending_approvals(db_session) == 1
    db_session.refresh(approval)
    assert approval.status == "expired"
    assert approval.input_json is None


# ---------------------------------------------------------------- initiator / self-approval (D4)

def test_initiating_admin_cannot_approve_own_internal_agent_request(db_session, test_org, monkeypatch):
    from app.services import agent_tool_gateway as gateway
    svc = FakePluginService()
    monkeypatch.setattr(gateway, "get_service", lambda: svc)
    principal, _, approval = _bound_setup(db_session, test_org, svc, approval_status="pending")
    approval.initiated_by = "admin-initiator"; approval.input_json = '{"x":1}'
    db_session.commit()
    initiator = SimpleNamespace(id="admin-initiator", role="admin", organization_id=test_org.id)
    with pytest.raises(ServiceError) as e:
        decide_approval(db_session, initiator, approval.id, "approved")
    assert e.value.status == 403
    other = SimpleNamespace(id="admin-other", role="admin", organization_id=test_org.id)
    assert decide_approval(db_session, other, approval.id, "approved")["status"] == "approved"


def test_second_user_cannot_piggyback_on_pending_request(db_session, test_org, monkeypatch):
    from app.services import agent_tool_gateway as gateway
    svc = FakePluginService()
    monkeypatch.setattr(gateway, "get_service", lambda: svc)
    principal, _, approval = _bound_setup(db_session, test_org, svc, approval_status="pending")
    approval.initiated_by = "admin-a"; approval.input_json = '{"x":1}'
    db_session.commit()
    with pytest.raises(ServiceError) as e:
        gateway.request_action(db_session, principal, "example-plugin", "tool_a", {"x": 1}, initiated_by="admin-b")
    assert e.value.status == 409
    # the original initiator may re-request and is deduplicated onto the same approval
    again = gateway.request_action(db_session, principal, "example-plugin", "tool_a", {"x": 1}, initiated_by="admin-a")
    assert again["approval_id"] == approval.id and again["deduplicated"] is True


def test_request_records_initiator_and_package_binding(db_session, test_org, monkeypatch):
    from app.services import agent_tool_gateway as gateway
    svc = FakePluginService()
    monkeypatch.setattr(gateway, "get_service", lambda: svc)
    principal, _, approval = _bound_setup(db_session, test_org, svc)
    db_session.delete(approval); db_session.commit()
    out = gateway.request_action(db_session, principal, "example-plugin", "tool_a", {"y": 2}, initiated_by="admin-a")
    row = db_session.query(AgentActionApproval).filter_by(id=out["approval_id"]).one()
    live = gateway.live_binding(svc.detail(None, "example-plugin"), "tool_a")
    assert row.initiated_by == "admin-a"
    assert row.package_sha256 == live["package_sha256"]
    assert row.tool_definition_sha256 == live["tool_definition_sha256"]


# ---------------------------------------------------------------- workflow save-time validation

def _step(**cfg):
    return {"id": "s1", "type": "agent_tool", "config": cfg}


@pytest.mark.parametrize("cfg,fragment", [
    ({}, "plugin_id"),
    ({"plugin_id": "Bad_ID", "tool_name": "t"}, "plugin_id"),
    ({"plugin_id": "example-plugin", "tool_name": "Bad-Name"}, "tool_name"),
    ({"plugin_id": "example-plugin", "tool_name": "t", "input": "x"}, "input must be an object"),
    ({"plugin_id": "example-plugin", "tool_name": "t", "input": {"p": "x" * 9000}}, "8 KB"),
    ({"plugin_id": "example-plugin", "tool_name": "t", "role": "admin"}, "unsupported"),
    ({"plugin_id": "example-plugin", "tool_name": "t", "approval_id": 5}, "approval_id"),
])
def test_workflow_rejects_invalid_agent_tool_step_at_save_time(cfg, fragment):
    from app.services.workflow_engine import validate_workflow_definition
    errs = validate_workflow_definition([_step(**cfg)], "manual", {})
    assert any(fragment in e for e in errs), errs


def test_workflow_accepts_valid_agent_tool_step():
    from app.services.workflow_engine import validate_workflow_definition
    ok = _step(plugin_id="example-plugin", tool_name="tool_a", input={"x": 1}, approval_id="aap_" + "a" * 32)
    assert validate_workflow_definition([ok], "manual", {}) == []


def test_workflow_agent_tool_without_config_object_is_rejected():
    from app.services.workflow_engine import validate_workflow_definition
    errs = validate_workflow_definition([{"id": "s1", "type": "agent_tool"}], "manual", {})
    assert any("config object" in e for e in errs)


# ---------------------------------------------------------------- internal agent endpoint

def test_internal_agent_endpoint_requires_admin(client, auth_headers):
    headers = auth_headers[0] if isinstance(auth_headers, tuple) else auth_headers
    r = client.post("/api/v1/agent-tools/internal/security/actions",
                    params={"plugin_id": "example-plugin", "tool_name": "tool_a"},
                    json={"input": {}}, headers=headers)
    assert r.status_code == 403


def test_internal_agent_endpoint_rejects_unknown_agent_and_anonymous(client, admin_headers):
    headers, _ = admin_headers
    r = client.post("/api/v1/agent-tools/internal/root/actions",
                    params={"plugin_id": "example-plugin", "tool_name": "tool_a"},
                    json={"input": {}}, headers=headers)
    assert r.status_code == 422
    r = client.post("/api/v1/agent-tools/internal/security/actions",
                    params={"plugin_id": "example-plugin", "tool_name": "tool_a"}, json={"input": {}})
    assert r.status_code in (401, 403)


def test_internal_agent_endpoint_blocks_unregistered_tool(client, admin_headers):
    headers, _ = admin_headers
    r = client.post("/api/v1/agent-tools/internal/security/actions",
                    params={"plugin_id": "example-plugin", "tool_name": "tool_a"},
                    json={"input": {}}, headers=headers)
    assert r.status_code == 403  # not registered/enabled for this org
