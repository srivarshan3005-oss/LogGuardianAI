import pytest

from app.integrations import github as gh
from app.models import Repository
from app.services import repository_diff


def _make_repo(name):
    repo = Repository(organization_id=None, owner="octocat", name=name, default_branch="main")
    repo.id = f"REPO-{name}"
    return repo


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


def _file_entry(path, status="modified", additions=1, deletions=1, previous_path=None, patch="@@ -1 +1 @@"):
    return {"path": path, "previous_path": previous_path, "status": status,
            "additions": additions, "deletions": deletions, "changes": additions + deletions, "patch": patch}


# --- pure helpers --------------------------------------------------------------

def test_symbol_diff_detects_added_removed_modified():
    base = "def kept(a):\n    pass\n\n\ndef removed_fn():\n    pass\n"
    head = "def kept(a, b):\n    pass\n\n\ndef added_fn():\n    pass\n"
    entries = repository_diff._symbol_diff(base, head, "Python")
    changes = {(e["name"], e["change"]) for e in entries}
    assert ("removed_fn", "removed") in changes
    assert ("added_fn", "added") in changes
    assert ("kept", "modified") in changes


def test_dependency_diff_detects_added_and_removed_imports():
    base = "import os\nimport requests\n"
    head = "import os\nimport httpx\n"
    diff = repository_diff._dependency_diff(base, head, "Python")
    assert "httpx" in diff["added"]
    assert "requests" in diff["removed"]
    assert "os" not in diff["added"] and "os" not in diff["removed"]


def test_call_diff_detects_added_and_removed_calls():
    base = "def f():\n    old_helper()\n"
    head = "def f():\n    new_helper()\n"
    diff = repository_diff._call_diff(base, head, "Python")
    assert "new_helper" in diff["added"]
    assert "old_helper" in diff["removed"]


def test_semantic_similarity_none_when_side_missing():
    assert repository_diff._semantic_similarity(None, "x = 1\n") is None
    assert repository_diff._semantic_similarity("x = 1\n", None) is None


def test_semantic_similarity_high_for_identical_content():
    content = "def helper():\n    return compute_value(1, 2, 3)\n"
    similarity = repository_diff._semantic_similarity(content, content)
    assert similarity == 1.0


def test_semantic_similarity_low_for_unrelated_content():
    base = "def helper():\n    return compute_value(1, 2, 3)\n"
    head = "class UnrelatedThing:\n    def render_page(self, request):\n        return request.template\n"
    similarity = repository_diff._semantic_similarity(base, head)
    assert similarity is not None and similarity < 0.5


def test_api_impact_flags_removed_and_modified_public_symbols():
    symbol_diff = [
        {"name": "public_fn", "kind": "function", "change": "removed",
         "before_signature": "def public_fn()", "after_signature": None, "before_line": 1, "after_line": None},
        {"name": "_private_fn", "kind": "function", "change": "removed",
         "before_signature": "def _private_fn()", "after_signature": None, "before_line": 5, "after_line": None},
        {"name": "public_method", "kind": "method", "change": "modified",
         "before_signature": "def public_method(self, a)", "after_signature": "def public_method(self, a, b)",
         "before_line": 9, "after_line": 9},
    ]
    impact = repository_diff._api_impact("app/api.py", symbol_diff)
    names = {i["name"] for i in impact}
    assert "public_fn" in names
    assert "public_method" in names
    assert "_private_fn" not in names


# --- compare() orchestration ------------------------------------------------------

@pytest.mark.asyncio
async def test_compare_computes_metrics_and_status_breakdown(monkeypatch):
    repo = _make_repo("diff-metrics")
    files = [
        _file_entry("app/added.py", status="added", additions=5, deletions=0),
        _file_entry("app/removed.py", status="removed", additions=0, deletions=3),
        _file_entry("app/modified.py", status="modified", additions=2, deletions=1),
    ]
    _mock_compare(monkeypatch, files)
    _mock_content_at_ref(monkeypatch, {
        ("main", "app/added.py"): "def new_fn():\n    pass\n",
        ("feature", "app/removed.py"): "def old_fn():\n    pass\n",
        ("main", "app/modified.py"): "def f():\n    pass\n",
        ("feature", "app/modified.py"): "def f():\n    return 1\n",
    })

    result = await repository_diff.compare(repo, "main", "feature")
    assert result["repository_id"] == repo.id
    assert result["metrics"]["files_changed"] == 3
    assert result["metrics"]["files_added"] == 1
    assert result["metrics"]["files_removed"] == 1
    assert result["metrics"]["files_modified"] == 1
    assert result["metrics"]["total_additions"] == 7
    assert result["metrics"]["total_deletions"] == 4
    assert result["metrics"]["net_line_change"] == 3
    assert result["status_breakdown"] == {"added": 1, "removed": 1, "modified": 1}


@pytest.mark.asyncio
async def test_compare_produces_symbol_and_dependency_diffs_per_file(monkeypatch):
    repo = _make_repo("diff-symbols")
    files = [_file_entry("app/service.py", status="modified")]
    _mock_compare(monkeypatch, files)
    _mock_content_at_ref(monkeypatch, {
        ("main", "app/service.py"): "import requests\n\n\ndef run():\n    return requests.get('/')\n",
        ("feature", "app/service.py"): "import httpx\n\n\ndef run():\n    return httpx.get('/')\n\n\ndef extra():\n    pass\n",
    })

    result = await repository_diff.compare(repo, "main", "feature")
    fd = result["file_diffs"][0]
    assert fd["path"] == "app/service.py"
    assert any(s["name"] == "extra" and s["change"] == "added" for s in fd["symbol_diff"])
    assert "httpx" in fd["dependency_diff"]["added"]
    assert "requests" in fd["dependency_diff"]["removed"]
    assert fd["semantic_similarity"] is not None


@pytest.mark.asyncio
async def test_compare_flags_api_impact_for_removed_public_function(monkeypatch):
    repo = _make_repo("diff-api-impact")
    files = [_file_entry("app/api.py", status="modified")]
    _mock_compare(monkeypatch, files)
    _mock_content_at_ref(monkeypatch, {
        ("main", "app/api.py"): "def public_endpoint():\n    pass\n",
        ("feature", "app/api.py"): "def _internal_only():\n    pass\n",
    })

    result = await repository_diff.compare(repo, "main", "feature")
    assert any(i["name"] == "public_endpoint" and i["change"] == "removed" for i in result["api_impact"])


@pytest.mark.asyncio
async def test_compare_handles_no_changes(monkeypatch):
    repo = _make_repo("diff-empty")
    _mock_compare(monkeypatch, [], status="identical", ahead_by=0, total_commits=0)
    result = await repository_diff.compare(repo, "main", "main")
    assert result["metrics"]["files_changed"] == 0
    assert result["ai_summary"]["risk_level"] == "none"
    assert "No differences" in result["ai_summary"]["summary"]


@pytest.mark.asyncio
async def test_compare_respects_deep_limit(monkeypatch):
    repo = _make_repo("diff-deep-limit")
    files = [_file_entry(f"app/file{i}.py", status="modified") for i in range(5)]
    _mock_compare(monkeypatch, files)
    contents = {}
    for i in range(5):
        contents[("main", f"app/file{i}.py")] = f"def f{i}():\n    pass\n"
        contents[("feature", f"app/file{i}.py")] = f"def f{i}():\n    return {i}\n"
    _mock_content_at_ref(monkeypatch, contents)

    result = await repository_diff.compare(repo, "main", "feature", deep_limit=2)
    assert len(result["file_diffs"]) == 2
    assert result["truncated"] is True


@pytest.mark.asyncio
async def test_compare_skips_binary_files_for_deep_dive(monkeypatch):
    repo = _make_repo("diff-binary")
    files = [_file_entry("assets/logo.png", status="modified", additions=0, deletions=0)]
    _mock_compare(monkeypatch, files)
    _mock_content_at_ref(monkeypatch, {})

    result = await repository_diff.compare(repo, "main", "feature")
    assert result["metrics"]["files_changed"] == 1
    assert result["file_diffs"] == []


# --- summarize() (AI change summary) -------------------------------------------

def test_summarize_reports_high_risk_for_api_impact():
    diff = {
        "base": "main", "head": "feature",
        "metrics": {"files_changed": 1, "files_added": 0, "files_removed": 0, "files_modified": 1,
                    "files_renamed": 0, "total_additions": 2, "total_deletions": 1, "net_line_change": 1},
        "files": [_file_entry("app/api.py")],
        "file_diffs": [{
            "dependency_diff": {"added": [], "removed": []}, "symbol_diff": [
                {"name": "public_fn", "kind": "function", "change": "removed"},
            ], "significant_semantic_change": False,
        }],
        "api_impact": [{"path": "app/api.py", "name": "public_fn", "kind": "function",
                        "change": "removed", "note": "Public symbol removed."}],
    }
    summary = repository_diff.summarize(diff)
    assert summary["risk_level"] == "high"
    assert "public_fn" in summary["highlights"][0]


def test_summarize_reports_low_risk_for_small_clean_diff():
    diff = {
        "base": "main", "head": "feature",
        "metrics": {"files_changed": 1, "files_added": 0, "files_removed": 0, "files_modified": 1,
                    "files_renamed": 0, "total_additions": 1, "total_deletions": 1, "net_line_change": 0},
        "files": [_file_entry("app/util.py")],
        "file_diffs": [{
            "dependency_diff": {"added": [], "removed": []}, "symbol_diff": [],
            "significant_semantic_change": False,
        }],
        "api_impact": [],
    }
    summary = repository_diff.summarize(diff)
    assert summary["risk_level"] == "low"
    assert summary["highlights"] == []
