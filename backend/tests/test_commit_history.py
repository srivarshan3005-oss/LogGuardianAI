from datetime import datetime, timedelta

import pytest

from app.integrations import github as gh
from app.models import FileCommit, Repository
from app.services import commit_history


def _make_repo(db_session, name):
    repo = Repository(organization_id=None, owner="octocat", name=name, default_branch="main")
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)
    return repo


def _mock_fetch_file_commits(monkeypatch, commits_by_path):
    async def fake(owner, name, path, branch, per_page=30):
        return commits_by_path.get(path, [])
    monkeypatch.setattr(gh, "fetch_file_commits", fake)


@pytest.mark.asyncio
async def test_sync_file_history_caches_commits(db_session, monkeypatch):
    repo = _make_repo(db_session, f"hist-repo-{id(db_session)}")
    _mock_fetch_file_commits(monkeypatch, {
        "app/main.py": [
            {"sha": "sha1", "author_name": "Ada", "author_email": "ada@example.com",
             "message": "Fix bug", "committed_at": "2026-07-01T10:00:00Z"},
            {"sha": "sha2", "author_name": "Grace", "author_email": "grace@example.com",
             "message": "Add feature", "committed_at": "2026-06-15T10:00:00Z"},
        ],
    })

    rows = await commit_history.sync_file_history(db_session, repo, "app/main.py")
    assert len(rows) == 2
    cached = commit_history.get_cached_history(db_session, repo.id, "app/main.py")
    assert len(cached) == 2
    assert cached[0].committed_at >= cached[1].committed_at  # most recent first


@pytest.mark.asyncio
async def test_sync_file_history_replaces_stale_cache(db_session, monkeypatch):
    repo = _make_repo(db_session, f"hist-repo-replace-{id(db_session)}")
    _mock_fetch_file_commits(monkeypatch, {
        "a.py": [{"sha": "old", "author_name": "Ada", "author_email": "a@x.com",
                  "message": "old commit", "committed_at": "2026-01-01T00:00:00Z"}],
    })
    await commit_history.sync_file_history(db_session, repo, "a.py")
    assert len(commit_history.get_cached_history(db_session, repo.id, "a.py")) == 1

    _mock_fetch_file_commits(monkeypatch, {
        "a.py": [
            {"sha": "new1", "author_name": "Ada", "author_email": "a@x.com",
             "message": "new commit 1", "committed_at": "2026-07-01T00:00:00Z"},
            {"sha": "new2", "author_name": "Ada", "author_email": "a@x.com",
             "message": "new commit 2", "committed_at": "2026-07-02T00:00:00Z"},
        ],
    })
    await commit_history.sync_file_history(db_session, repo, "a.py")
    cached = commit_history.get_cached_history(db_session, repo.id, "a.py")
    assert len(cached) == 2
    assert {c.sha for c in cached} == {"new1", "new2"}


def test_commit_hotspots_ranks_by_frequency(db_session):
    repo = _make_repo(db_session, f"hist-repo-hotspot-{id(db_session)}")
    now = datetime.utcnow()
    rows = [
        FileCommit(repository_id=repo.id, path="hot.py", sha=f"h{i}", author_name="Ada",
                    author_email="a@x.com", message="m", committed_at=now - timedelta(days=i))
        for i in range(5)
    ] + [
        FileCommit(repository_id=repo.id, path="cold.py", sha="c1", author_name="Ada",
                    author_email="a@x.com", message="m", committed_at=now),
    ]
    db_session.add_all(rows)
    db_session.commit()

    hotspots = commit_history.commit_hotspots(db_session, repo.id)
    assert hotspots[0]["path"] == "hot.py"
    assert hotspots[0]["commit_count"] == 5
    assert hotspots[1]["path"] == "cold.py"
    assert hotspots[1]["commit_count"] == 1


def test_recently_changed_orders_by_committed_at_desc(db_session):
    repo = _make_repo(db_session, f"hist-repo-recent-{id(db_session)}")
    now = datetime.utcnow()
    db_session.add_all([
        FileCommit(repository_id=repo.id, path="old.py", sha="s1", author_name="Ada",
                    author_email="a@x.com", message="old", committed_at=now - timedelta(days=10)),
        FileCommit(repository_id=repo.id, path="new.py", sha="s2", author_name="Ada",
                    author_email="a@x.com", message="new", committed_at=now),
    ])
    db_session.commit()

    recent = commit_history.recently_changed(db_session, repo.id)
    assert recent[0]["path"] == "new.py"


def test_contributor_stats_aggregates_by_email(db_session):
    repo = _make_repo(db_session, f"hist-repo-contrib-{id(db_session)}")
    now = datetime.utcnow()
    db_session.add_all([
        FileCommit(repository_id=repo.id, path="a.py", sha="s1", author_name="Ada Lovelace",
                    author_email="ada@example.com", message="m", committed_at=now),
        FileCommit(repository_id=repo.id, path="b.py", sha="s2", author_name="Ada Lovelace",
                    author_email="ada@example.com", message="m", committed_at=now),
        FileCommit(repository_id=repo.id, path="a.py", sha="s3", author_name="Grace Hopper",
                    author_email="grace@example.com", message="m", committed_at=now),
    ])
    db_session.commit()

    stats = commit_history.contributor_stats(db_session, repo.id)
    ada = next(s for s in stats if s["author_email"] == "ada@example.com")
    assert ada["commit_count"] == 2
    assert ada["files_touched"] == 2
    assert stats[0]["commit_count"] >= stats[-1]["commit_count"]


@pytest.mark.asyncio
async def test_bulk_sync_commit_history_skips_files_that_error(db_session, monkeypatch):
    from app.models import CodeFile
    repo = _make_repo(db_session, f"hist-repo-bulk-{id(db_session)}")
    f1 = CodeFile(repository_id=repo.id, path="ok.py", language="Python", content="x=1", lines_of_code=1)
    f2 = CodeFile(repository_id=repo.id, path="bad.py", language="Python", content="y=2", lines_of_code=1)
    db_session.add_all([f1, f2])
    db_session.commit()

    async def fake(owner, name, path, branch, per_page=30):
        if path == "bad.py":
            raise gh.GitHubError("simulated failure")
        return [{"sha": "s1", "author_name": "Ada", "author_email": "a@x.com",
                  "message": "m", "committed_at": "2026-01-01T00:00:00Z"}]
    monkeypatch.setattr(gh, "fetch_file_commits", fake)

    synced = await commit_history.bulk_sync_commit_history(db_session, repo, limit=10)
    assert synced == 1
    assert len(commit_history.get_cached_history(db_session, repo.id, "ok.py")) == 1
    assert len(commit_history.get_cached_history(db_session, repo.id, "bad.py")) == 0
