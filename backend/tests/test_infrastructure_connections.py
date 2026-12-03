"""Service-layer tests for app.services.infrastructure.connections:
encrypted secret storage, API-safe masking, organization isolation, and
connection-config validation."""
import uuid

import pytest

from app.services.infrastructure import connections as conn_service


@pytest.fixture()
def org_a(db_session):
    from app.models import Organization
    org = Organization(slug=f"infra-org-a-{uuid.uuid4().hex[:8]}", name="Infra Org A")
    db_session.add(org)
    db_session.commit()
    db_session.refresh(org)
    return org


@pytest.fixture()
def org_b(db_session):
    from app.models import Organization
    org = Organization(slug=f"infra-org-b-{uuid.uuid4().hex[:8]}", name="Infra Org B")
    db_session.add(org)
    db_session.commit()
    db_session.refresh(org)
    return org


def test_create_connection_encrypts_secret_at_rest(db_session, org_a):
    conn = conn_service.create_connection(
        db_session, organization_id=org_a.id, created_by_user_id=None,
        name="prod docker", connection_type="docker",
        config={"base_url": "unix:///var/run/docker.sock"}, secret="super-secret-token",
    )
    assert conn.encrypted_secret is not None
    assert "super-secret-token" not in conn.encrypted_secret
    assert conn_service.get_secret(conn) == "super-secret-token"


def test_create_connection_without_secret_stores_none(db_session, org_a):
    conn = conn_service.create_connection(
        db_session, organization_id=org_a.id, created_by_user_id=None,
        name="local docker", connection_type="docker", config={}, secret=None,
    )
    assert conn.encrypted_secret is None
    assert conn_service.get_secret(conn) is None


def test_invalid_connection_type_raises(db_session, org_a):
    with pytest.raises(conn_service.InvalidConnectionConfig):
        conn_service.create_connection(
            db_session, organization_id=org_a.id, created_by_user_id=None,
            name="bad", connection_type="ftp", config={},
        )


def test_mask_connection_never_includes_encrypted_secret(db_session, org_a):
    conn = conn_service.create_connection(
        db_session, organization_id=org_a.id, created_by_user_id=None,
        name="k8s prod", connection_type="kubernetes",
        config={"api_server": "https://k8s.example.com"}, secret="bearer-token-xyz",
    )
    masked = conn_service.mask_connection(conn)
    assert "encrypted_secret" not in masked
    assert "bearer-token-xyz" not in str(masked)
    assert masked["secret_configured"] is True


def test_mask_connection_secret_configured_false_when_no_secret(db_session, org_a):
    conn = conn_service.create_connection(
        db_session, organization_id=org_a.id, created_by_user_id=None,
        name="no secret", connection_type="docker", config={},
    )
    masked = conn_service.mask_connection(conn)
    assert masked["secret_configured"] is False


def test_update_connection_can_replace_or_clear_secret(db_session, org_a):
    conn = conn_service.create_connection(
        db_session, organization_id=org_a.id, created_by_user_id=None,
        name="jenkins", connection_type="jenkins", config={"base_url": "https://jenkins.local"},
        secret="user:token1",
    )
    conn = conn_service.update_connection(db_session, conn, secret="user:token2")
    assert conn_service.get_secret(conn) == "user:token2"

    conn = conn_service.update_connection(db_session, conn, secret="")
    assert conn.encrypted_secret is None


def test_update_connection_disabling_sets_status_disabled(db_session, org_a):
    conn = conn_service.create_connection(
        db_session, organization_id=org_a.id, created_by_user_id=None,
        name="gitlab", connection_type="gitlab_ci", config={"project_id": "123"},
    )
    conn = conn_service.update_connection(db_session, conn, enabled=False)
    assert conn.enabled is False
    assert conn.status == conn_service.STATUS_DISABLED


def test_get_connection_or_none_enforces_organization_scope(db_session, org_a, org_b):
    """A connection created in org_a must be invisible when looked up under org_b's id —
    this is the core cross-tenant isolation guarantee for infrastructure connections."""
    conn = conn_service.create_connection(
        db_session, organization_id=org_a.id, created_by_user_id=None,
        name="org-a-only", connection_type="docker", config={},
    )
    assert conn_service.get_connection_or_none(db_session, conn.id, org_a.id) is not None
    assert conn_service.get_connection_or_none(db_session, conn.id, org_b.id) is None


def test_list_connections_only_returns_own_organization(db_session, org_a, org_b):
    conn_service.create_connection(
        db_session, organization_id=org_a.id, created_by_user_id=None,
        name="a-conn", connection_type="docker", config={},
    )
    conn_service.create_connection(
        db_session, organization_id=org_b.id, created_by_user_id=None,
        name="b-conn", connection_type="docker", config={},
    )
    org_a_conns = conn_service.list_connections(db_session, org_a.id)
    assert {c.name for c in org_a_conns} == {"a-conn"}


def test_delete_connection_removes_row(db_session, org_a):
    conn = conn_service.create_connection(
        db_session, organization_id=org_a.id, created_by_user_id=None,
        name="to-delete", connection_type="docker", config={},
    )
    conn_id = conn.id
    conn_service.delete_connection(db_session, conn)
    assert conn_service.get_connection_or_none(db_session, conn_id, org_a.id) is None
