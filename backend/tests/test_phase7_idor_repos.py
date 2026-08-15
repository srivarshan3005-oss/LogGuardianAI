"""
Phase 7 — cross-tenant repository access (IDOR) regression tests.

Before this fix, `_get_repo_or_404()` (the shared repository-lookup helper
used across repositories.py, incident_prediction.py, multi_agent.py,
repository_assistant.py, repository_diff.py, workflows.py, and
workspaces.py — 48 call sites total) fetched a repository purely by ID with
no organization check. Any authenticated user from any tenant could read
another tenant's repository health, dependency/call graphs, commit history,
incident predictions, repository-assistant answers, and diffs simply by
knowing (or guessing/enumerating) a repository ID.

These tests build a second, independent organization + user directly
against the database (the public /api/auth/register endpoint always lands
new accounts in the single default org, so it can't exercise cross-tenant
behavior on its own) and confirm that a repository belonging to org A is
invisible — a real 404, not a 403 that would confirm existence — to a user
authenticated as org B.
"""
import uuid

from app.models import Organization, User, Repository
from app.security import create_access_token, hash_password


def _make_org_and_user(db_session, org_slug_prefix):
    suffix = uuid.uuid4().hex[:8]
    org = Organization(slug=f"{org_slug_prefix}-{suffix}", name=f"{org_slug_prefix} {suffix}")
    db_session.add(org)
    db_session.commit()
    db_session.refresh(org)

    user = User(
        organization_id=org.id,
        username=f"{org_slug_prefix}user{suffix}",
        email=f"{org_slug_prefix}user{suffix}@example.com",
        password_hash=hash_password("TestPass123"),
        display_name=f"{org_slug_prefix}user{suffix}",
        role="user",
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    token = create_access_token(subject=user.username, role=user.role)
    headers = {"Authorization": f"Bearer {token}"}
    return org, user, headers


def _make_repo(db_session, org_id, suffix):
    repo = Repository(organization_id=org_id, provider="github", owner="octocat", name=f"repo-{suffix}")
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)
    return repo


def test_cross_tenant_repo_health_dashboard_404s(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "orga")
    _, _, headers_b = _make_org_and_user(db_session, "orgb")
    repo = _make_repo(db_session, org_a.id, "health")

    resp = client.get(f"/api/repositories/{repo.id}/health", headers=headers_b)
    assert resp.status_code == 404


def test_cross_tenant_repo_health_dashboard_ok_for_owning_org(client, db_session):
    org_a, _, headers_a = _make_org_and_user(db_session, "orga2")
    repo = _make_repo(db_session, org_a.id, "health2")

    resp = client.get(f"/api/repositories/{repo.id}/health", headers=headers_a)
    assert resp.status_code == 200


def test_cross_tenant_dependency_graph_404s(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "orga3")
    _, _, headers_b = _make_org_and_user(db_session, "orgb3")
    repo = _make_repo(db_session, org_a.id, "depgraph")

    resp = client.get(f"/api/repositories/{repo.id}/dependency-graph", headers=headers_b)
    assert resp.status_code == 404


def test_cross_tenant_files_list_404s(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "orga4")
    _, _, headers_b = _make_org_and_user(db_session, "orgb4")
    repo = _make_repo(db_session, org_a.id, "files")

    resp = client.get(f"/api/repositories/{repo.id}/files", headers=headers_b)
    assert resp.status_code == 404


def test_cross_tenant_incident_prediction_404s(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "orga5")
    _, _, headers_b = _make_org_and_user(db_session, "orgb5")
    repo = _make_repo(db_session, org_a.id, "predict")

    resp = client.get(f"/api/repositories/{repo.id}/incident-predictions", headers=headers_b)
    assert resp.status_code == 404


def test_cross_tenant_repository_diff_404s(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "orga6")
    _, _, headers_b = _make_org_and_user(db_session, "orgb6")
    repo = _make_repo(db_session, org_a.id, "diff")

    resp = client.get(
        f"/api/repositories/{repo.id}/diff", params={"base": "main", "head": "feature"},
        headers=headers_b,
    )
    assert resp.status_code == 404


def test_cross_tenant_workflow_create_with_foreign_repo_404s(client, db_session):
    """A workflow tied to a repository must not be creatable by referencing
    another tenant's repository_id."""
    org_a, _, _ = _make_org_and_user(db_session, "orga7")
    _, _, headers_b = _make_org_and_user(db_session, "orgb7")
    repo = _make_repo(db_session, org_a.id, "wf")

    resp = client.post(
        "/api/workflows",
        json={
            "name": "cross-tenant workflow",
            "repository_id": repo.id,
            "trigger_type": "manual",
            "trigger_config": {},
            "steps": [{"id": "step1", "type": "noop", "name": "noop", "config": {}}],
        },
        headers=headers_b,
    )
    assert resp.status_code == 404


def test_cross_tenant_workspace_create_with_foreign_repo_404s(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "orga8")
    _, _, headers_b = _make_org_and_user(db_session, "orgb8")
    repo = _make_repo(db_session, org_a.id, "ws")

    resp = client.post(
        "/api/workspaces",
        json={"name": "cross-tenant workspace", "repository_id": repo.id},
        headers=headers_b,
    )
    assert resp.status_code == 404


def _make_indexed_file(db_session, repo_id, path="app/main.py"):
    from app.models import CodeFile
    f = CodeFile(repository_id=repo_id, path=path, language="python", size_bytes=10, lines_of_code=1)
    db_session.add(f)
    db_session.commit()
    db_session.refresh(f)
    return f


def _make_symbol(db_session, repo_id, file_id, name="handle_request"):
    from app.models import Symbol
    s = Symbol(repository_id=repo_id, file_id=file_id, name=name, kind="function", line_number=1)
    db_session.add(s)
    db_session.commit()
    db_session.refresh(s)
    return s


def test_cross_tenant_file_content_404s(client, db_session):
    """This one leaked actual source code across tenants before the fix —
    get_file_content() looked up CodeFile by repo_id+path with no
    organization check at all."""
    org_a, _, _ = _make_org_and_user(db_session, "orga9")
    _, _, headers_b = _make_org_and_user(db_session, "orgb9")
    repo = _make_repo(db_session, org_a.id, "filecontent")
    _make_indexed_file(db_session, repo.id, "secrets/config.py")

    resp = client.get(
        f"/api/repositories/{repo.id}/files/content", params={"path": "secrets/config.py"},
        headers=headers_b,
    )
    assert resp.status_code == 404


def test_cross_tenant_file_content_ok_for_owning_org(client, db_session):
    org_a, _, headers_a = _make_org_and_user(db_session, "orga10")
    repo = _make_repo(db_session, org_a.id, "filecontent2")
    _make_indexed_file(db_session, repo.id, "app/main.py")

    resp = client.get(
        f"/api/repositories/{repo.id}/files/content", params={"path": "app/main.py"},
        headers=headers_a,
    )
    assert resp.status_code == 200


def test_cross_tenant_symbol_summary_404s(client, db_session):
    """symbol_summary() and symbol_references() fetched a Symbol purely by
    ID with no join back to Repository/organization at all — fixed to join
    through Repository.organization_id."""
    org_a, _, _ = _make_org_and_user(db_session, "orga11")
    _, _, headers_b = _make_org_and_user(db_session, "orgb11")
    repo = _make_repo(db_session, org_a.id, "symsummary")
    f = _make_indexed_file(db_session, repo.id)
    symbol = _make_symbol(db_session, repo.id, f.id)

    resp = client.get(f"/api/repositories/symbols/{symbol.id}/summary", headers=headers_b)
    assert resp.status_code == 404


def test_cross_tenant_symbol_references_404s(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "orga12")
    _, _, headers_b = _make_org_and_user(db_session, "orgb12")
    repo = _make_repo(db_session, org_a.id, "symrefs")
    f = _make_indexed_file(db_session, repo.id)
    symbol = _make_symbol(db_session, repo.id, f.id)

    resp = client.get(f"/api/repositories/symbols/{symbol.id}/references", headers=headers_b)
    assert resp.status_code == 404


def test_cross_tenant_symbol_call_neighborhood_404s(client, db_session):
    org_a, _, _ = _make_org_and_user(db_session, "orga13")
    _, _, headers_b = _make_org_and_user(db_session, "orgb13")
    repo = _make_repo(db_session, org_a.id, "symcalls")
    f = _make_indexed_file(db_session, repo.id)
    symbol = _make_symbol(db_session, repo.id, f.id)

    resp = client.get(f"/api/repositories/symbols/{symbol.id}/calls", headers=headers_b)
    assert resp.status_code == 404
