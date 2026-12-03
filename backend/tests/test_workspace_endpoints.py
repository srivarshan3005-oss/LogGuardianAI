"""Endpoint-level tests for the Collaboration Workspace
(app/routers/workspaces.py): workspace CRUD, member management + role
permissions, discussions, code review (reusing the Repository Diff Engine),
activity/notifications (reusing AuditLog), shared AI analysis (reusing the
existing engines), the dashboard, and cross-organization isolation."""
import uuid

import pytest

from tests.test_repository_intelligence_endpoints import _mock_github_with_files

_FILES = {
    "app/main.py": "import app.service\n\ndef main():\n    return app.service.run()\n",
    "app/service.py": "def run():\n    return validate('x')\n\ndef validate(pw):\n    return len(pw) > 8\n",
}


@pytest.fixture()
def repo(client, auth_headers, monkeypatch):
    _mock_github_with_files(monkeypatch, _FILES)
    headers, username = auth_headers
    resp = client.post("/api/repositories", headers=headers,
                        json={"owner": "octocat", "name": f"ws-repo-{username}"})
    repo_id = resp.json()["id"]
    sync_resp = client.post(f"/api/repositories/{repo_id}/sync", headers=headers)
    assert sync_resp.json()["last_sync_status"] == "ok"
    return repo_id, headers, username


@pytest.fixture()
def workspace(client, repo):
    repo_id, headers, username = repo
    resp = client.post("/api/workspaces", headers=headers,
                        json={"name": f"ws-{username}", "description": "test workspace", "repository_id": repo_id})
    assert resp.status_code == 201, resp.text
    return resp.json()["id"], repo_id, headers, username


def _second_member(client):
    """A second user in the same (default) organization, used to test
    member add/role/permission flows."""
    from app.rate_limit import limiter
    limiter.reset()
    username = f"member{uuid.uuid4().hex[:8]}"
    resp = client.post("/api/auth/register", json={
        "username": username, "email": f"{username}@example.com", "password": "TestPass123",
    })
    assert resp.status_code == 201, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, username


# --- Workspace CRUD ---------------------------------------------------------------

def test_create_workspace_makes_creator_owner(client, workspace):
    ws_id, repo_id, headers, username = workspace
    resp = client.get(f"/api/workspaces/{ws_id}", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["my_role"] == "owner"
    assert body["member_count"] == 1
    assert body["members"][0]["role"] == "owner"


def test_list_workspaces_only_shows_my_workspaces(client, workspace):
    ws_id, repo_id, headers, username = workspace
    other_headers, _ = _second_member(client)
    resp = client.get("/api/workspaces", headers=other_headers)
    assert resp.status_code == 200
    assert ws_id not in [w["id"] for w in resp.json()]

    resp = client.get("/api/workspaces", headers=headers)
    assert ws_id in [w["id"] for w in resp.json()]


def test_update_workspace_requires_admin(client, workspace):
    ws_id, repo_id, headers, username = workspace
    member_headers, member_username = _second_member(client)
    client.post(f"/api/workspaces/{ws_id}/members", headers=headers,
                json={"username": member_username, "role": "member"})

    resp = client.patch(f"/api/workspaces/{ws_id}", headers=member_headers, json={"name": "hacked"})
    assert resp.status_code == 403

    resp = client.patch(f"/api/workspaces/{ws_id}", headers=headers, json={"name": "renamed"})
    assert resp.status_code == 200
    assert resp.json()["name"] == "renamed"


def test_non_member_cannot_read_workspace(client, workspace):
    ws_id, repo_id, headers, username = workspace
    other_headers, _ = _second_member(client)
    resp = client.get(f"/api/workspaces/{ws_id}", headers=other_headers)
    assert resp.status_code == 403


def test_only_owner_can_delete_workspace(client, workspace):
    ws_id, repo_id, headers, username = workspace
    admin_headers, admin_username = _second_member(client)
    client.post(f"/api/workspaces/{ws_id}/members", headers=headers,
                json={"username": admin_username, "role": "admin"})

    resp = client.delete(f"/api/workspaces/{ws_id}", headers=admin_headers)
    assert resp.status_code == 403

    resp = client.delete(f"/api/workspaces/{ws_id}", headers=headers)
    assert resp.status_code == 204

    resp = client.get(f"/api/workspaces/{ws_id}", headers=headers)
    assert resp.status_code == 404


# --- Member management -------------------------------------------------------------

def test_add_member_and_role_change(client, workspace):
    ws_id, repo_id, headers, username = workspace
    member_headers, member_username = _second_member(client)

    resp = client.post(f"/api/workspaces/{ws_id}/members", headers=headers,
                        json={"username": member_username, "role": "viewer"})
    assert resp.status_code == 201, resp.text
    assert resp.json()["role"] == "viewer"

    # Viewer cannot post a discussion (needs "member"+).
    resp = client.post(f"/api/workspaces/{ws_id}/discussions", headers=member_headers,
                        json={"title": "hello"})
    assert resp.status_code == 403

    # Promote to member.
    resp = client.get(f"/api/workspaces/{ws_id}/members", headers=headers)
    member_id = next(m["user_id"] for m in resp.json() if m["username"] == member_username)
    resp = client.patch(f"/api/workspaces/{ws_id}/members/{member_id}", headers=headers, json={"role": "member"})
    assert resp.status_code == 200
    assert resp.json()["role"] == "member"

    resp = client.post(f"/api/workspaces/{ws_id}/discussions", headers=member_headers, json={"title": "hello"})
    assert resp.status_code == 201


def test_member_cannot_grant_owner(client, workspace):
    ws_id, repo_id, headers, username = workspace
    admin_headers, admin_username = _second_member(client)
    client.post(f"/api/workspaces/{ws_id}/members", headers=headers,
                json={"username": admin_username, "role": "admin"})

    other_headers, other_username = _second_member(client)
    client.post(f"/api/workspaces/{ws_id}/members", headers=headers,
                json={"username": other_username, "role": "member"})
    other_id = client.get(f"/api/workspaces/{ws_id}/members", headers=headers).json()
    other_user_id = next(m["user_id"] for m in other_id if m["username"] == other_username)

    # Admin (not owner) cannot promote someone to owner.
    resp = client.patch(f"/api/workspaces/{ws_id}/members/{other_user_id}", headers=admin_headers,
                         json={"role": "owner"})
    assert resp.status_code == 403


def test_cannot_remove_last_owner(client, workspace):
    ws_id, repo_id, headers, username = workspace
    resp = client.get(f"/api/workspaces/{ws_id}/members", headers=headers)
    owner_id = resp.json()[0]["user_id"]
    resp = client.delete(f"/api/workspaces/{ws_id}/members/{owner_id}", headers=headers)
    assert resp.status_code == 409


def test_remove_member(client, workspace):
    ws_id, repo_id, headers, username = workspace
    member_headers, member_username = _second_member(client)
    client.post(f"/api/workspaces/{ws_id}/members", headers=headers,
                json={"username": member_username, "role": "member"})
    resp = client.get(f"/api/workspaces/{ws_id}/members", headers=headers)
    member_id = next(m["user_id"] for m in resp.json() if m["username"] == member_username)

    resp = client.delete(f"/api/workspaces/{ws_id}/members/{member_id}", headers=headers)
    assert resp.status_code == 204

    resp = client.get(f"/api/workspaces/{ws_id}", headers=member_headers)
    assert resp.status_code == 403


# --- Discussions --------------------------------------------------------------------

def test_discussion_lifecycle(client, workspace):
    ws_id, repo_id, headers, username = workspace
    resp = client.post(f"/api/workspaces/{ws_id}/discussions", headers=headers,
                        json={"title": "Why does this fail?", "body": "See app/service.py", "file_path": "app/service.py"})
    assert resp.status_code == 201, resp.text
    disc = resp.json()
    assert disc["status"] == "open"

    resp = client.post(f"/api/workspaces/{ws_id}/discussions/{disc['id']}/replies", headers=headers,
                        json={"body": "Looks like a validation bug."})
    assert resp.status_code == 201, resp.text
    reply = resp.json()

    resp = client.get(f"/api/workspaces/{ws_id}/discussions/{disc['id']}", headers=headers)
    assert resp.status_code == 200
    assert len(resp.json()["replies"]) == 1

    resp = client.patch(f"/api/workspaces/{ws_id}/discussions/{disc['id']}/replies/{reply['id']}",
                         headers=headers, json={"body": "Edited: confirmed validation bug."})
    assert resp.status_code == 200
    assert resp.json()["edited_at"] is not None

    resp = client.post(f"/api/workspaces/{ws_id}/discussions/{disc['id']}/resolve", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "resolved"

    resp = client.post(f"/api/workspaces/{ws_id}/discussions/{disc['id']}/reopen", headers=headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "open"

    resp = client.delete(f"/api/workspaces/{ws_id}/discussions/{disc['id']}/replies/{reply['id']}", headers=headers)
    assert resp.status_code == 204


def test_cannot_edit_others_reply(client, workspace):
    ws_id, repo_id, headers, username = workspace
    member_headers, member_username = _second_member(client)
    client.post(f"/api/workspaces/{ws_id}/members", headers=headers,
                json={"username": member_username, "role": "member"})

    disc = client.post(f"/api/workspaces/{ws_id}/discussions", headers=headers, json={"title": "t"}).json()
    reply = client.post(f"/api/workspaces/{ws_id}/discussions/{disc['id']}/replies", headers=headers,
                         json={"body": "original"}).json()

    resp = client.patch(f"/api/workspaces/{ws_id}/discussions/{disc['id']}/replies/{reply['id']}",
                         headers=member_headers, json={"body": "not mine to edit"})
    assert resp.status_code == 403

    # But an admin/owner CAN delete someone else's message.
    resp = client.delete(f"/api/workspaces/{ws_id}/discussions/{disc['id']}/replies/{reply['id']}",
                          headers=headers)
    assert resp.status_code == 204


# --- Code review (reuses the Repository Diff Engine) -------------------------------

def test_review_uses_existing_diff_engine(client, repo, monkeypatch):
    from app.integrations import github as gh

    repo_id, headers, username = repo
    ws_resp = client.post("/api/workspaces", headers=headers,
                           json={"name": f"rev-ws-{username}", "repository_id": repo_id})
    ws_id = ws_resp.json()["id"]

    async def fake_compare(owner, name, base, head):
        return {
            "status": "ahead", "ahead_by": 1, "behind_by": 0, "total_commits": 1,
            "base_commit_sha": base, "merge_base_commit_sha": base, "truncated": False,
            "files": [{"path": "app/service.py", "previous_path": None, "status": "modified",
                       "additions": 2, "deletions": 1, "changes": 3, "patch": "@@ -1,2 +1,3 @@"}],
        }
    monkeypatch.setattr(gh, "fetch_compare", fake_compare)

    resp = client.post(f"/api/workspaces/{ws_id}/reviews", headers=headers,
                        json={"title": "Fix validation", "base_ref": "main", "head_ref": "feature-x"})
    assert resp.status_code == 201, resp.text
    review = resp.json()
    assert review["status"] == "open"

    resp = client.get(f"/api/workspaces/{ws_id}/reviews/{review['id']}/diff", headers=headers)
    assert resp.status_code == 200, resp.text
    diff = resp.json()
    # This payload comes straight from repository_diff.compare() —
    # asserting on it proves the review endpoint delegates, not reimplements.
    assert diff["ahead_by"] == 1
    assert any(f["path"] == "app/service.py" for f in diff["files"])

    resp = client.post(f"/api/workspaces/{ws_id}/reviews/{review['id']}/comments", headers=headers,
                        json={"body": "please add a test", "file_path": "app/service.py", "line_number": 4})
    assert resp.status_code == 201, resp.text
    comment = resp.json()

    resp = client.post(
        f"/api/workspaces/{ws_id}/reviews/{review['id']}/comments/{comment['id']}/resolve", headers=headers,
    )
    assert resp.status_code == 200
    assert resp.json()["resolved"] is True

    resp = client.patch(f"/api/workspaces/{ws_id}/reviews/{review['id']}", headers=headers, json={"status": "approved"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "approved"


# --- Activity + notifications (reuse AuditLog) --------------------------------------

def test_activity_and_notifications_feed(client, workspace):
    ws_id, repo_id, headers, username = workspace
    client.post(f"/api/workspaces/{ws_id}/discussions", headers=headers, json={"title": "t1"})

    resp = client.get(f"/api/workspaces/{ws_id}/activity", headers=headers)
    assert resp.status_code == 200
    actions = [a["action"] for a in resp.json()]
    assert "workspace.workspace_created" in actions
    assert "workspace.discussion_created" in actions

    resp = client.get(f"/api/workspaces/{ws_id}/notifications", headers=headers)
    assert resp.status_code == 200
    notif_actions = [a["action"] for a in resp.json()]
    assert "workspace.discussion_created" in notif_actions
    # workspace_created is activity but not a "notification" action.
    assert "workspace.workspace_created" not in notif_actions


# --- Shared AI analysis (delegates to existing engines) -----------------------------

def test_shared_ai_analysis_health(client, workspace):
    ws_id, repo_id, headers, username = workspace
    resp = client.post(f"/api/workspaces/{ws_id}/ai-analysis", headers=headers, json={"kind": "health"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["kind"] == "health"
    assert body["repository_id"] == repo_id
    assert "result" in body and isinstance(body["result"], dict)

    # It's also recorded on the activity feed.
    resp = client.get(f"/api/workspaces/{ws_id}/activity", headers=headers)
    assert any(a["action"] == "workspace.ai_analysis_completed" for a in resp.json())


def test_shared_ai_analysis_assistant(client, workspace):
    ws_id, repo_id, headers, username = workspace
    resp = client.post(f"/api/workspaces/{ws_id}/ai-analysis", headers=headers,
                        json={"kind": "assistant", "question": "how is the password validated"})
    assert resp.status_code == 200, resp.text
    assert "result" in resp.json()


def test_shared_ai_analysis_invalid_kind(client, workspace):
    ws_id, repo_id, headers, username = workspace
    resp = client.post(f"/api/workspaces/{ws_id}/ai-analysis", headers=headers, json={"kind": "not_a_real_kind"})
    assert resp.status_code == 422


def test_shared_ai_analysis_requires_repository(client, repo):
    repo_id, headers, username = repo
    resp = client.post("/api/workspaces", headers=headers, json={"name": f"norepo-{username}"})
    ws_id = resp.json()["id"]
    resp = client.post(f"/api/workspaces/{ws_id}/ai-analysis", headers=headers, json={"kind": "health"})
    assert resp.status_code == 422


# --- Dashboard -----------------------------------------------------------------------

def test_workspace_dashboard(client, workspace):
    ws_id, repo_id, headers, username = workspace
    client.post(f"/api/workspaces/{ws_id}/discussions", headers=headers, json={"title": "open one"})
    client.post(f"/api/workspaces/{ws_id}/ai-analysis", headers=headers, json={"kind": "health"})

    resp = client.get(f"/api/workspaces/{ws_id}/dashboard", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["workspace"]["id"] == ws_id
    assert len(body["members"]) == 1
    assert len(body["open_discussions"]) == 1
    assert body["repository_health"] is not None
    assert len(body["recent_ai_activity"]) == 1


# --- Cross-organization isolation -----------------------------------------------------

def test_cross_organization_isolation(client, workspace, db_session):
    """A user in a *different* organization must not be able to see or act
    on this workspace at all, even by guessing its id."""
    ws_id, repo_id, headers, username = workspace

    from app.models import Organization, User
    from app.security import create_access_token, hash_password

    other_org = Organization(slug=f"other-org-{uuid.uuid4().hex[:8]}", name="Other Org")
    db_session.add(other_org)
    db_session.commit()
    db_session.refresh(other_org)

    other_user = User(
        organization_id=other_org.id, username=f"outsider{uuid.uuid4().hex[:8]}",
        email=f"outsider{uuid.uuid4().hex[:8]}@example.com", password_hash=hash_password("TestPass123"),
    )
    db_session.add(other_user)
    db_session.commit()
    db_session.refresh(other_user)

    outsider_headers = {"Authorization": f"Bearer {create_access_token(other_user.username, other_user.role)}"}

    resp = client.get(f"/api/workspaces/{ws_id}", headers=outsider_headers)
    assert resp.status_code == 404  # not 403 — existence isn't leaked across orgs

    resp = client.get(f"/api/workspaces/{ws_id}/dashboard", headers=outsider_headers)
    assert resp.status_code == 404

    resp = client.post(f"/api/workspaces/{ws_id}/discussions", headers=outsider_headers, json={"title": "sneaky"})
    assert resp.status_code == 404

    # And it never shows up in their own workspace list.
    resp = client.get("/api/workspaces", headers=outsider_headers)
    assert ws_id not in [w["id"] for w in resp.json()]
