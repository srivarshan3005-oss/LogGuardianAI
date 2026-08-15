import pytest

from app.integrations import github as gh
from tests.test_repository_intelligence_endpoints import _mock_github_with_files


def _mock_compare(monkeypatch, files, status="ahead", ahead_by=1, behind_by=0, total_commits=1):
    async def fake_fetch_compare(owner, name, base, head):
        return {
            "status": status, "ahead_by": ahead_by, "behind_by": behind_by, "total_commits": total_commits,
            "base_commit_sha": base, "merge_base_commit_sha": base,
            "files": files, "truncated": False,
        }
    monkeypatch.setattr(gh, "fetch_compare", fake_fetch_compare)


def _mock_content_at_ref(monkeypatch, contents_by_ref_path):
    async def fake(owner, name, path, ref):
        return contents_by_ref_path.get((ref, path))
    monkeypatch.setattr(gh, "fetch_file_content_at_ref", fake)


def _file_entry(path, status="modified", additions=1, deletions=1, previous_path=None):
    return {"path": path, "previous_path": previous_path, "status": status,
            "additions": additions, "deletions": deletions, "changes": additions + deletions,
            "patch": "@@ -1 +1 @@"}


@pytest.fixture()
def connected_repo(client, auth_headers, monkeypatch):
    _mock_github_with_files(monkeypatch)
    headers, username = auth_headers
    resp = client.post("/api/repositories", headers=headers,
                        json={"owner": "octocat", "name": f"diff-repo-{username}"})
    return resp.json()["id"], headers


def test_diff_endpoint_returns_full_payload(client, connected_repo, monkeypatch):
    repo_id, headers = connected_repo
    files = [_file_entry("app/main.py", status="modified")]
    _mock_compare(monkeypatch, files)
    _mock_content_at_ref(monkeypatch, {
        ("main", "app/main.py"): "def main():\n    return old_helper()\n",
        ("feature", "app/main.py"): "def main():\n    return new_helper()\n\n\ndef extra():\n    pass\n",
    })

    resp = client.get(f"/api/repositories/{repo_id}/diff", headers=headers,
                       params={"base": "main", "head": "feature"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["repository_id"] == repo_id
    assert body["base"] == "main" and body["head"] == "feature"
    assert body["metrics"]["files_changed"] == 1
    assert len(body["file_diffs"]) == 1
    assert body["file_diffs"][0]["path"] == "app/main.py"
    assert any(s["change"] == "added" for s in body["file_diffs"][0]["symbol_diff"])
    assert "ai_summary" in body
    assert body["ai_summary"]["risk_level"] in ("none", "low", "medium", "high")


def test_diff_endpoint_404_unknown_repo(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/repositories/REPO-doesnotexist/diff", headers=headers,
                       params={"base": "main", "head": "feature"})
    assert resp.status_code == 404


def test_diff_endpoint_requires_auth(client, connected_repo):
    repo_id, _ = connected_repo
    resp = client.get(f"/api/repositories/{repo_id}/diff", params={"base": "main", "head": "feature"})
    assert resp.status_code == 401


def test_diff_endpoint_requires_base_and_head_params(client, connected_repo):
    repo_id, headers = connected_repo
    resp = client.get(f"/api/repositories/{repo_id}/diff", headers=headers)
    assert resp.status_code == 422


def test_diff_endpoint_surfaces_github_error_as_422(client, connected_repo, monkeypatch):
    repo_id, headers = connected_repo

    async def fake_fetch_compare_error(owner, name, base, head):
        raise gh.GitHubError(f"Could not compare {base}...{head} — one of the refs was not found.")
    monkeypatch.setattr(gh, "fetch_compare", fake_fetch_compare_error)

    resp = client.get(f"/api/repositories/{repo_id}/diff", headers=headers,
                       params={"base": "main", "head": "does-not-exist"})
    assert resp.status_code == 422
    assert "not found" in resp.json()["detail"]


def test_diff_endpoint_handles_no_changes(client, connected_repo, monkeypatch):
    repo_id, headers = connected_repo
    _mock_compare(monkeypatch, [], status="identical", ahead_by=0, total_commits=0)

    resp = client.get(f"/api/repositories/{repo_id}/diff", headers=headers,
                       params={"base": "main", "head": "main"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["metrics"]["files_changed"] == 0
    assert body["ai_summary"]["risk_level"] == "none"


def test_diff_endpoint_respects_deep_limit_param(client, connected_repo, monkeypatch):
    repo_id, headers = connected_repo
    files = [_file_entry(f"app/f{i}.py") for i in range(4)]
    _mock_compare(monkeypatch, files)
    contents = {}
    for i in range(4):
        contents[("main", f"app/f{i}.py")] = f"def f{i}():\n    pass\n"
        contents[("feature", f"app/f{i}.py")] = f"def f{i}():\n    return {i}\n"
    _mock_content_at_ref(monkeypatch, contents)

    resp = client.get(f"/api/repositories/{repo_id}/diff", headers=headers,
                       params={"base": "main", "head": "feature", "deep_limit": 2})
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["file_diffs"]) == 2
    assert body["truncated"] is True


# --- branch/commit selectors -----------------------------------------------------

def test_diff_branches_endpoint_lists_branches(client, connected_repo, monkeypatch):
    repo_id, headers = connected_repo

    async def fake_fetch_branches(owner, name, per_page=50):
        return [{"name": "main", "sha": "sha-main"}, {"name": "feature", "sha": "sha-feature"}]
    monkeypatch.setattr(gh, "fetch_branches", fake_fetch_branches)

    resp = client.get(f"/api/repositories/{repo_id}/diff/branches", headers=headers)
    assert resp.status_code == 200
    names = {b["name"] for b in resp.json()}
    assert names == {"main", "feature"}


def test_diff_commits_endpoint_lists_recent_commits(client, connected_repo, monkeypatch):
    repo_id, headers = connected_repo

    async def fake_fetch_recent_commits(owner, name, branch, per_page=20):
        assert branch == "main"
        return [{"sha": "sha1", "message": "Fix bug", "author_name": "Ada", "committed_at": "2026-07-01T10:00:00Z"}]
    monkeypatch.setattr(gh, "fetch_recent_commits", fake_fetch_recent_commits)

    resp = client.get(f"/api/repositories/{repo_id}/diff/commits", headers=headers, params={"branch": "main"})
    assert resp.status_code == 200
    body = resp.json()
    assert body[0]["sha"] == "sha1"
    assert body[0]["message"] == "Fix bug"


def test_diff_commits_endpoint_404_unknown_repo(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/repositories/REPO-doesnotexist/diff/commits", headers=headers)
    assert resp.status_code == 404


def test_diff_branches_endpoint_surfaces_github_error(client, connected_repo, monkeypatch):
    repo_id, headers = connected_repo

    async def fake_error(owner, name, per_page=50):
        raise gh.GitHubError("GitHub API returned 403 listing branches.")
    monkeypatch.setattr(gh, "fetch_branches", fake_error)

    resp = client.get(f"/api/repositories/{repo_id}/diff/branches", headers=headers)
    assert resp.status_code == 422
