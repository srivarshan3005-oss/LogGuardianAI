"""
Tests for Phase 2's read-only GitHub repository indexing. Primary coverage
is mocked (deterministic, no external dependency, matches the pattern
already used for AI providers in test_ai_providers.py) — live network tests
against a real API are inherently flaky in a shared/rate-limited sandbox
environment, which this test suite discovered firsthand (GitHub's
unauthenticated rate limit was already exhausted by other traffic sharing
this environment's egress IP). One live smoke test is kept, but skips itself
gracefully on a rate-limit response instead of failing the suite.
"""
import pytest

from app.integrations import github


def test_is_text_file_recognizes_common_extensions():
    assert github.is_text_file("app/main.py") is True
    assert github.is_text_file("README.md") is True
    assert github.is_text_file("photo.png") is False
    assert github.is_text_file("binary.exe") is False


def test_detect_language():
    assert github.detect_language("app/main.py") == "Python"
    assert github.detect_language("src/index.tsx") == "TypeScript"
    assert github.detect_language("unknown.xyz") == ""


class _FakeResponse:
    def __init__(self, status_code, json_data):
        self.status_code = status_code
        self._json = json_data

    def json(self):
        return self._json


class _FakeClient:
    def __init__(self, response):
        self._response = response

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, *a, **kw):
        return self._response


@pytest.mark.asyncio
async def test_fetch_repo_metadata_parses_success(monkeypatch):
    import httpx
    fake = _FakeResponse(200, {"full_name": "octocat/Hello-World", "default_branch": "master",
                                "description": "test repo", "language": "C"})
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _FakeClient(fake))

    meta = await github.fetch_repo_metadata("octocat", "Hello-World")
    assert meta["full_name"] == "octocat/Hello-World"
    assert meta["default_branch"] == "master"


@pytest.mark.asyncio
async def test_fetch_repo_metadata_404_raises(monkeypatch):
    import httpx
    fake = _FakeResponse(404, {})
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _FakeClient(fake))

    with pytest.raises(github.GitHubError, match="not found"):
        await github.fetch_repo_metadata("nonexistent-owner", "nonexistent-repo")


@pytest.mark.asyncio
async def test_fetch_repo_metadata_403_raises_rate_limit_error(monkeypatch):
    import httpx
    fake = _FakeResponse(403, {})
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _FakeClient(fake))

    with pytest.raises(github.GitHubError, match="rate limit"):
        await github.fetch_repo_metadata("any", "repo")


@pytest.mark.asyncio
async def test_fetch_file_tree_parses_success(monkeypatch):
    import httpx
    fake = _FakeResponse(200, {"tree": [
        {"path": "README", "sha": "abc123", "size": 10, "type": "blob"},
        {"path": "src", "sha": "def456", "type": "tree"},  # directories are filtered out
    ]})
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _FakeClient(fake))

    tree = await github.fetch_file_tree("octocat", "Hello-World", "master")
    assert len(tree) == 1
    assert tree[0]["path"] == "README"


@pytest.mark.asyncio
async def test_fetch_file_content_decodes_base64(monkeypatch):
    import base64
    import httpx
    encoded = base64.b64encode(b"print('hello')").decode()
    fake = _FakeResponse(200, {"encoding": "base64", "content": encoded})
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: _FakeClient(fake))

    content = await github.fetch_file_content("octocat", "Hello-World", "somesha")
    assert content == "print('hello')"


@pytest.mark.asyncio
async def test_live_github_smoke_test_skips_gracefully_on_rate_limit():
    """Real network call to a real public repo — skips (not fails) if this
    sandbox's shared egress IP is currently rate-limited, since that's an
    environmental condition, not a code defect."""
    try:
        meta = await github.fetch_repo_metadata("octocat", "Hello-World")
    except github.GitHubError as exc:
        if "rate limit" in str(exc).lower():
            pytest.skip(f"GitHub API rate-limited in this environment: {exc}")
        raise
    assert meta["full_name"] == "octocat/Hello-World"


def _mock_github_for_connect(monkeypatch, repo_meta=None, tree=None, content="file content"):
    """Patches the github module functions the router/sync-service call,
    so endpoint tests don't depend on live network access at all."""
    from app.integrations import github as gh

    async def fake_fetch_repo_metadata(owner, name):
        if owner == "this-owner-does-not-exist-xyz123":
            raise gh.GitHubError(f"Repository {owner}/{name} not found.")
        return repo_meta or {"full_name": f"{owner}/{name}", "default_branch": "main",
                              "description": "a test repo", "language": "Python"}

    async def fake_fetch_file_tree(owner, name, branch):
        return tree if tree is not None else [
            {"path": "README.md", "sha": "sha1", "size": 20},
            {"path": "app/main.py", "sha": "sha2", "size": 100},
        ]

    async def fake_fetch_file_content(owner, name, sha):
        return content

    monkeypatch.setattr(gh, "fetch_repo_metadata", fake_fetch_repo_metadata)
    monkeypatch.setattr(gh, "fetch_file_tree", fake_fetch_file_tree)
    monkeypatch.setattr(gh, "fetch_file_content", fake_fetch_file_content)


def test_connect_repository_endpoint(client, auth_headers, monkeypatch):
    _mock_github_for_connect(monkeypatch)
    headers, _ = auth_headers
    resp = client.post("/api/repositories", headers=headers, json={"owner": "octocat", "name": "Hello-World"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["owner"] == "octocat"
    assert body["name"] == "Hello-World"
    assert body["last_sync_status"] == "never_synced"


def test_connect_duplicate_repository_rejected(client, auth_headers, monkeypatch):
    _mock_github_for_connect(monkeypatch)
    headers, _ = auth_headers
    client.post("/api/repositories", headers=headers, json={"owner": "octocat", "name": "dup-test-repo"})
    resp = client.post("/api/repositories", headers=headers, json={"owner": "octocat", "name": "dup-test-repo"})
    assert resp.status_code == 409


def test_connect_nonexistent_repository_rejected(client, auth_headers, monkeypatch):
    _mock_github_for_connect(monkeypatch)
    headers, _ = auth_headers
    resp = client.post("/api/repositories", headers=headers,
                        json={"owner": "this-owner-does-not-exist-xyz123", "name": "nope"})
    assert resp.status_code == 422


def test_list_repositories(client, auth_headers, monkeypatch):
    _mock_github_for_connect(monkeypatch)
    headers, _ = auth_headers
    client.post("/api/repositories", headers=headers, json={"owner": "octocat", "name": "list-test-repo"})
    resp = client.get("/api/repositories", headers=headers)
    assert resp.status_code == 200
    assert any(r["name"] == "list-test-repo" for r in resp.json())


def test_sync_repository_indexes_files(client, auth_headers, monkeypatch):
    _mock_github_for_connect(monkeypatch)
    headers, _ = auth_headers
    connect_resp = client.post("/api/repositories", headers=headers, json={"owner": "octocat", "name": "sync-test-repo"})
    repo_id = connect_resp.json()["id"]

    sync_resp = client.post(f"/api/repositories/{repo_id}/sync", headers=headers)
    assert sync_resp.status_code == 200
    body = sync_resp.json()
    assert body["last_sync_status"] == "ok"
    assert body["file_count"] == 2

    files_resp = client.get(f"/api/repositories/{repo_id}/files", headers=headers)
    assert files_resp.status_code == 200
    assert len(files_resp.json()) == 2


def test_sync_repository_handles_github_error(client, auth_headers, monkeypatch):
    _mock_github_for_connect(monkeypatch)
    headers, _ = auth_headers
    connect_resp = client.post("/api/repositories", headers=headers, json={"owner": "octocat", "name": "error-test-repo"})
    repo_id = connect_resp.json()["id"]

    from app.integrations import github as gh

    async def failing_fetch_tree(owner, name, branch):
        raise gh.GitHubError("simulated failure")
    monkeypatch.setattr(gh, "fetch_file_tree", failing_fetch_tree)

    sync_resp = client.post(f"/api/repositories/{repo_id}/sync", headers=headers)
    assert sync_resp.status_code == 200  # sync failure is reported in the body, not a 5xx
    body = sync_resp.json()
    assert body["last_sync_status"] == "error"
    assert "simulated failure" in body["last_sync_error"]


def test_get_file_content_after_sync(client, auth_headers, monkeypatch):
    _mock_github_for_connect(monkeypatch, content="print('hello world')")
    headers, _ = auth_headers
    connect_resp = client.post("/api/repositories", headers=headers, json={"owner": "octocat", "name": "content-test-repo"})
    repo_id = connect_resp.json()["id"]
    client.post(f"/api/repositories/{repo_id}/sync", headers=headers)

    content_resp = client.get(f"/api/repositories/{repo_id}/files/content",
                               headers=headers, params={"path": "app/main.py"})
    assert content_resp.status_code == 200
    assert content_resp.json()["content"] == "print('hello world')"


def test_disconnect_repository_cascades_files(client, auth_headers, monkeypatch, db_session):
    _mock_github_for_connect(monkeypatch)
    headers, _ = auth_headers
    connect_resp = client.post("/api/repositories", headers=headers, json={"owner": "octocat", "name": "cascade-test-repo"})
    repo_id = connect_resp.json()["id"]
    client.post(f"/api/repositories/{repo_id}/sync", headers=headers)

    from app.models import CodeFile
    assert db_session.query(CodeFile).filter(CodeFile.repository_id == repo_id).count() == 2

    del_resp = client.delete(f"/api/repositories/{repo_id}", headers=headers)
    assert del_resp.status_code == 204
    assert db_session.query(CodeFile).filter(CodeFile.repository_id == repo_id).count() == 0


def test_repositories_endpoint_requires_auth(client):
    resp = client.get("/api/repositories")
    assert resp.status_code == 401


def test_resync_skips_unchanged_files(client, auth_headers, monkeypatch, db_session):
    """Verifies the sha-comparison optimization actually works — an
    unchanged file's content isn't re-fetched on a second sync."""
    _mock_github_for_connect(monkeypatch)
    headers, _ = auth_headers
    connect_resp = client.post("/api/repositories", headers=headers, json={"owner": "octocat", "name": "resync-test-repo"})
    repo_id = connect_resp.json()["id"]
    client.post(f"/api/repositories/{repo_id}/sync", headers=headers)

    from app.integrations import github as gh
    call_count = {"n": 0}

    async def counting_fetch_content(owner, name, sha):
        call_count["n"] += 1
        return "should not be called for unchanged files"
    monkeypatch.setattr(gh, "fetch_file_content", counting_fetch_content)

    client.post(f"/api/repositories/{repo_id}/sync", headers=headers)
    assert call_count["n"] == 0, "unchanged files (same sha) should not be re-fetched"


def _connect_and_sync_python_repo(client, headers, monkeypatch, name="pysearch-test-repo"):
    tree = [
        {"path": "app/service.py", "sha": "sha_a", "size": 200},
        {"path": "app/utils.py", "sha": "sha_b", "size": 100},
    ]
    file_contents = {
        "sha_a": "class PaymentService:\n    def charge_card(self, amount):\n        return process(amount)\n\n    def refund(self, amount):\n        return reverse(amount)\n",
        "sha_b": "def helper_function():\n    return 42\n\n\nclass UtilityHelper:\n    pass\n",
    }

    async def fake_fetch_repo_metadata(owner, repo_name):
        return {"full_name": f"{owner}/{repo_name}", "default_branch": "main", "description": "", "language": "Python"}

    async def fake_fetch_file_tree(owner, repo_name, branch):
        return tree

    async def fake_fetch_file_content(owner, repo_name, sha):
        return file_contents.get(sha, "")

    from app.integrations import github as gh
    monkeypatch.setattr(gh, "fetch_repo_metadata", fake_fetch_repo_metadata)
    monkeypatch.setattr(gh, "fetch_file_tree", fake_fetch_file_tree)
    monkeypatch.setattr(gh, "fetch_file_content", fake_fetch_file_content)

    connect_resp = client.post("/api/repositories", headers=headers, json={"owner": "octocat", "name": name})
    assert connect_resp.status_code == 201
    repo_id = connect_resp.json()["id"]
    sync_resp = client.post(f"/api/repositories/{repo_id}/sync", headers=headers)
    assert sync_resp.json()["last_sync_status"] == "ok"
    return repo_id


def test_source_code_search_finds_matching_line(client, auth_headers, monkeypatch):
    headers, _ = auth_headers
    repo_id = _connect_and_sync_python_repo(client, headers, monkeypatch)

    resp = client.get("/api/repositories/search", headers=headers,
                       params={"q": "charge_card", "repository_id": repo_id})
    assert resp.status_code == 200
    results = resp.json()
    assert len(results) == 1
    assert results[0]["path"] == "app/service.py"
    assert "charge_card" in results[0]["line_text"]
    assert len(results[0]["match_context"]) >= 1


def test_source_code_search_scoped_to_one_repository(client, auth_headers, monkeypatch):
    headers, _ = auth_headers
    repo_id_1 = _connect_and_sync_python_repo(client, headers, monkeypatch, name="scope-repo-1")

    async def fake_fetch_file_tree_2(owner, repo_name, branch):
        return [{"path": "other.py", "sha": "sha_c", "size": 50}]

    async def fake_fetch_file_content_2(owner, repo_name, sha):
        return "def charge_card_elsewhere():\n    pass\n"

    from app.integrations import github as gh
    monkeypatch.setattr(gh, "fetch_file_tree", fake_fetch_file_tree_2)
    monkeypatch.setattr(gh, "fetch_file_content", fake_fetch_file_content_2)
    connect_resp = client.post("/api/repositories", headers=headers, json={"owner": "octocat", "name": "scope-repo-2"})
    repo_id_2 = connect_resp.json()["id"]
    client.post(f"/api/repositories/{repo_id_2}/sync", headers=headers)

    # Unscoped search finds matches in both of this test's repos (and
    # possibly others from earlier tests sharing the same org — the search
    # itself isn't scoped by test, only the assertions need to be robust to that).
    resp_all = client.get("/api/repositories/search", headers=headers, params={"q": "charge_card_elsewhere"})
    assert len(resp_all.json()) == 1
    assert resp_all.json()[0]["path"] == "other.py"

    # Scoped search only finds the match in repo 1, never repo 2's, regardless
    # of what else exists in the shared org.
    resp_scoped = client.get("/api/repositories/search", headers=headers,
                              params={"q": "charge_card", "repository_id": repo_id_1})
    assert len(resp_scoped.json()) == 1
    assert resp_scoped.json()[0]["path"] == "app/service.py"


def test_source_code_search_requires_min_length(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/repositories/search", headers=headers, params={"q": "a"})
    assert resp.status_code == 422


def test_symbol_search_finds_class_and_function(client, auth_headers, monkeypatch):
    headers, _ = auth_headers
    repo_id = _connect_and_sync_python_repo(client, headers, monkeypatch, name="symbol-repo")

    resp = client.get("/api/repositories/symbols/search", headers=headers,
                       params={"q": "Payment", "repository_id": repo_id})
    assert resp.status_code == 200
    results = resp.json()
    assert len(results) == 1
    assert results[0]["name"] == "PaymentService"
    assert results[0]["kind"] == "class"
    assert results[0]["file_path"] == "app/service.py"


def test_symbol_search_filters_by_kind(client, auth_headers, monkeypatch):
    headers, _ = auth_headers
    repo_id = _connect_and_sync_python_repo(client, headers, monkeypatch, name="kind-filter-repo")

    resp = client.get("/api/repositories/symbols/search", headers=headers,
                       params={"q": "helper", "kind": "function", "repository_id": repo_id})
    results = resp.json()
    assert len(results) == 1
    assert results[0]["kind"] == "function"
    assert results[0]["name"] == "helper_function"


def test_list_symbols_for_repository(client, auth_headers, monkeypatch):
    headers, _ = auth_headers
    repo_id = _connect_and_sync_python_repo(client, headers, monkeypatch, name="list-symbols-repo")

    resp = client.get(f"/api/repositories/{repo_id}/symbols", headers=headers)
    assert resp.status_code == 200
    names = {s["name"] for s in resp.json()}
    assert names == {"PaymentService", "charge_card", "refund", "helper_function", "UtilityHelper"}


def test_symbols_removed_on_file_resync_with_changed_content(client, auth_headers, monkeypatch):
    """A symbol extracted from an old version of a file shouldn't linger
    after the file changes and no longer contains that symbol."""
    headers, _ = auth_headers
    repo_id = _connect_and_sync_python_repo(client, headers, monkeypatch, name="resync-symbols-repo")

    before = client.get(f"/api/repositories/{repo_id}/symbols", headers=headers).json()
    assert any(s["name"] == "PaymentService" for s in before)

    async def fake_fetch_file_tree_changed(owner, repo_name, branch):
        return [{"path": "app/service.py", "sha": "sha_a_v2", "size": 50}]  # different sha = changed

    async def fake_fetch_file_content_changed(owner, repo_name, sha):
        return "def totally_different():\n    pass\n"

    from app.integrations import github as gh
    monkeypatch.setattr(gh, "fetch_file_tree", fake_fetch_file_tree_changed)
    monkeypatch.setattr(gh, "fetch_file_content", fake_fetch_file_content_changed)
    client.post(f"/api/repositories/{repo_id}/sync", headers=headers)

    after = client.get(f"/api/repositories/{repo_id}/symbols", headers=headers).json()
    names_after = {s["name"] for s in after}
    assert "PaymentService" not in names_after
    assert "totally_different" in names_after


def test_repository_stats(client, auth_headers, monkeypatch):
    headers, _ = auth_headers
    repo_id = _connect_and_sync_python_repo(client, headers, monkeypatch, name="stats-repo")

    resp = client.get(f"/api/repositories/{repo_id}/stats", headers=headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["file_count"] == 2
    assert body["total_lines"] > 0
    assert body["language_breakdown"] == {"Python": 2}
    assert body["symbol_count"] == 5
    assert len(body["largest_files"]) == 2


def test_stats_for_nonexistent_repository_404s(client, auth_headers):
    headers, _ = auth_headers
    resp = client.get("/api/repositories/REPO-doesnotexist/stats", headers=headers)
    assert resp.status_code == 404


def test_search_endpoints_reject_repository_id_from_another_organization(
    client, auth_headers, monkeypatch, db_session,
):
    """A repository_id belonging to a different tenant must never be usable
    to scope /search, /symbols/search, /references, or /search/semantic —
    passing it must 404, exactly like it doesn't exist, instead of silently
    searching/leaking that other org's indexed code."""
    import uuid

    headers, _ = auth_headers
    repo_id = _connect_and_sync_python_repo(client, headers, monkeypatch, name="victim-repo")

    from app.models import Organization, User
    from app.security import create_access_token, hash_password

    other_org = Organization(slug=f"repo-outsider-{uuid.uuid4().hex[:8]}", name="Outsider Org")
    db_session.add(other_org)
    db_session.commit()
    db_session.refresh(other_org)

    outsider = User(
        organization_id=other_org.id, username=f"repooutsider{uuid.uuid4().hex[:8]}",
        email=f"repooutsider{uuid.uuid4().hex[:8]}@example.com", password_hash=hash_password("TestPass123"),
        role="user",
    )
    db_session.add(outsider)
    db_session.commit()
    db_session.refresh(outsider)
    outsider_headers = {"Authorization": f"Bearer {create_access_token(outsider.username, outsider.role)}"}

    resp = client.get("/api/repositories/search", headers=outsider_headers,
                       params={"q": "charge_card", "repository_id": repo_id})
    assert resp.status_code == 404

    resp = client.get("/api/repositories/symbols/search", headers=outsider_headers,
                       params={"q": "Payment", "repository_id": repo_id})
    assert resp.status_code == 404

    resp = client.get("/api/repositories/references", headers=outsider_headers,
                       params={"symbol": "charge_card", "repository_id": repo_id})
    assert resp.status_code == 404

    resp = client.get("/api/repositories/search/semantic", headers=outsider_headers,
                       params={"q": "charge a card", "repository_id": repo_id})
    assert resp.status_code == 404
