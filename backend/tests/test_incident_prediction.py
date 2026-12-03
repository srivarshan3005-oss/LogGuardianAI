from datetime import datetime, timedelta

import pytest

from app.models import CodeFile, FileCommit, Repository, Symbol
from app.services import incident_prediction
from app.services.call_graph_builder import build_call_graph
from app.services.dependency_graph_builder import build_dependency_graph
from app.services.symbol_extractor import extract_symbols

NOW = datetime(2026, 8, 1, 12, 0, 0)


@pytest.fixture(autouse=True)
def _freeze_clock(monkeypatch):
    """These tests build commits relative to the fixed NOW above, so the
    service's clock must be frozen to the same instant — otherwise they pass
    or fail depending on the real date the suite happens to run on."""
    monkeypatch.setattr(incident_prediction, "_utcnow", lambda: NOW)


def _make_repo(db_session, name):
    repo = Repository(organization_id=None, owner="octocat", name=name, default_branch="main")
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)
    return repo


def _index_file(db_session, repo_id, path, language, content):
    f = CodeFile(repository_id=repo_id, path=path, language=language, content=content,
                 size_bytes=len(content), lines_of_code=len(content.splitlines()))
    db_session.add(f)
    db_session.commit()
    db_session.refresh(f)
    for sym in extract_symbols(language, content):
        db_session.add(Symbol(file_id=f.id, repository_id=repo_id, name=sym["name"], kind=sym["kind"],
                               line_number=sym["line_number"], signature=sym["signature"]))
    db_session.commit()
    return f


def _add_commit(db_session, repo_id, path, message, days_ago, sha):
    c = FileCommit(
        repository_id=repo_id, path=path, sha=sha, author_name="Ada", author_email="ada@example.com",
        message=message, committed_at=NOW - timedelta(days=days_ago),
    )
    db_session.add(c)
    db_session.commit()
    return c


def _build_and_finalize(db_session, repo):
    build_dependency_graph(db_session, repo.id)
    build_call_graph(db_session, repo.id)
    db_session.commit()


# --- commit_risk_triage / classify_severity ----------------------------------

def test_commit_risk_triage_detects_bugfix_revert_urgent():
    assert incident_prediction.commit_risk_triage("Fix null pointer bug")["is_bugfix"] is True
    assert incident_prediction.commit_risk_triage("Revert previous change")["is_revert"] is True
    assert incident_prediction.commit_risk_triage("URGENT: production outage")["is_urgent"] is True
    assert incident_prediction.commit_risk_triage("Add new feature")["points"] == 0


def test_commit_risk_triage_caps_points_at_40():
    triage = incident_prediction.commit_risk_triage("URGENT revert: fix critical crash")
    assert triage["points"] <= 40


def test_classify_severity_thresholds():
    assert incident_prediction.classify_severity(80) == "critical"
    assert incident_prediction.classify_severity(60) == "high"
    assert incident_prediction.classify_severity(35) == "medium"
    assert incident_prediction.classify_severity(5) == "low"


# --- file_risk_scores ---------------------------------------------------------

def test_file_risk_scores_empty_repository_returns_empty_list(db_session):
    repo = _make_repo(db_session, f"pred-empty-{id(db_session)}")
    assert incident_prediction.file_risk_scores(db_session, repo.id) == []


def test_file_risk_scores_ranks_bugfix_heavy_file_higher(db_session):
    repo = _make_repo(db_session, f"pred-bugfix-{id(db_session)}")
    content = "def a():\n    if True:\n        for i in range(10):\n            try:\n                pass\n            except Exception:\n                pass\n"
    _index_file(db_session, repo.id, "app/risky.py", "Python", content)
    _index_file(db_session, repo.id, "app/calm.py", "Python", content)
    _build_and_finalize(db_session, repo)

    for i in range(5):
        _add_commit(db_session, repo.id, "app/risky.py", "Fix crash bug", days_ago=i, sha=f"r{i}")
    _add_commit(db_session, repo.id, "app/calm.py", "Add docs", days_ago=1, sha="c1")

    scores = incident_prediction.file_risk_scores(db_session, repo.id)
    by_path = {s["path"]: s for s in scores}
    assert by_path["app/risky.py"]["failure_probability"] > by_path["app/calm.py"]["failure_probability"]
    assert by_path["app/risky.py"]["bugfix_commit_ratio"] == 1.0
    assert by_path["app/risky.py"]["severity"] in ("low", "medium", "high", "critical")
    assert all(f["points"] >= 0 or f["factor"] == "churn_trend" for f in by_path["app/risky.py"]["factors"])


def test_file_risk_scores_flags_accelerating_churn_trend(db_session):
    repo = _make_repo(db_session, f"pred-trend-{id(db_session)}")
    _index_file(db_session, repo.id, "app/hot.py", "Python", "def a():\n    return 1\n")
    _build_and_finalize(db_session, repo)

    # 1 commit 45 days ago (prior window), 5 commits in the last 10 days (recent window)
    _add_commit(db_session, repo.id, "app/hot.py", "Old change", days_ago=45, sha="old1")
    for i in range(5):
        _add_commit(db_session, repo.id, "app/hot.py", "Recent change", days_ago=i, sha=f"new{i}")

    scores = incident_prediction.file_risk_scores(db_session, repo.id)
    assert scores[0]["churn_trend"] == "accelerating"


# --- module_risk_scores --------------------------------------------------------

def test_module_risk_scores_aggregates_by_directory(db_session):
    repo = _make_repo(db_session, f"pred-module-{id(db_session)}")
    _index_file(db_session, repo.id, "app/services/a.py", "Python", "def a():\n    return 1\n")
    _index_file(db_session, repo.id, "app/services/b.py", "Python", "def b():\n    return 1\n")
    _index_file(db_session, repo.id, "app/routers/c.py", "Python", "def c():\n    return 1\n")
    _build_and_finalize(db_session, repo)
    for path in ("app/services/a.py", "app/services/b.py", "app/routers/c.py"):
        _add_commit(db_session, repo.id, path, "Fix bug", days_ago=1, sha=f"sha-{path}")

    modules = incident_prediction.module_risk_scores(db_session, repo.id)
    module_names = {m["module"] for m in modules}
    assert "app/services" in module_names
    assert "app/routers" in module_names
    services_module = next(m for m in modules if m["module"] == "app/services")
    assert services_module["file_count"] == 2


# --- repository_risk_score -----------------------------------------------------

def test_repository_risk_score_empty_repository(db_session):
    repo = _make_repo(db_session, f"pred-repo-empty-{id(db_session)}")
    result = incident_prediction.repository_risk_score(db_session, repo.id)
    assert result["score"] == 0.0
    assert result["severity"] == "low"
    assert result["note"] is not None


def test_repository_risk_score_returns_disclaimer_and_factors(db_session):
    repo = _make_repo(db_session, f"pred-repo-{id(db_session)}")
    _index_file(db_session, repo.id, "app/a.py", "Python", "def a():\n    return 1\n")
    _build_and_finalize(db_session, repo)

    result = incident_prediction.repository_risk_score(db_session, repo.id)
    assert 0.0 <= result["score"] <= 100.0
    assert result["severity"] in ("low", "medium", "high", "critical")
    assert len(result["factors"]) == 3
    assert "heuristic estimate" in result["disclaimer"].lower()


# --- predicted_incidents --------------------------------------------------------

def test_predicted_incidents_include_ranked_root_cause_factors(db_session):
    repo = _make_repo(db_session, f"pred-inc-{id(db_session)}")
    content = "def a():\n    if True:\n        for i in range(10):\n            try:\n                pass\n            except Exception:\n                pass\n"
    _index_file(db_session, repo.id, "app/risky.py", "Python", content)
    _build_and_finalize(db_session, repo)
    for i in range(5):
        _add_commit(db_session, repo.id, "app/risky.py", "Fix urgent crash", days_ago=i, sha=f"r{i}")

    incidents = incident_prediction.predicted_incidents(db_session, repo.id)
    assert len(incidents) >= 1
    top = incidents[0]
    assert top["path"] == "app/risky.py"
    assert len(top["root_cause_factors"]) >= 1
    points = [f["points"] for f in top["root_cause_factors"]]
    assert points == sorted(points, reverse=True)
    assert len(top["recommended_actions"]) >= 1
    assert "risk" in top["predicted_window"] or "Risk" in top["predicted_window"]


# --- hotspot_predictions / accelerating_files -----------------------------------

def test_hotspot_predictions_label_trend(db_session):
    repo = _make_repo(db_session, f"pred-hotspot-{id(db_session)}")
    _index_file(db_session, repo.id, "app/a.py", "Python", "def a():\n    return 1\n")
    _build_and_finalize(db_session, repo)
    for i in range(5):
        _add_commit(db_session, repo.id, "app/a.py", "change", days_ago=i, sha=f"a{i}")

    result = incident_prediction.hotspot_predictions(db_session, repo.id)
    assert result["commit_data_available"] is True
    assert all("trend" in h for h in result["hotspots"])


def test_accelerating_files_only_returns_accelerating_trend(db_session):
    repo = _make_repo(db_session, f"pred-accel-{id(db_session)}")
    _index_file(db_session, repo.id, "app/hot.py", "Python", "def a():\n    return 1\n")
    _index_file(db_session, repo.id, "app/cold.py", "Python", "def b():\n    return 1\n")
    _build_and_finalize(db_session, repo)

    for i in range(5):
        _add_commit(db_session, repo.id, "app/hot.py", "change", days_ago=i, sha=f"hot{i}")
    _add_commit(db_session, repo.id, "app/cold.py", "old change", days_ago=90, sha="cold1")

    accelerating = incident_prediction.accelerating_files(db_session, repo.id)
    paths = {a["path"] for a in accelerating}
    assert "app/hot.py" in paths
    assert "app/cold.py" not in paths


# --- dependency_risk_analysis ---------------------------------------------------

def test_dependency_risk_analysis_ranks_by_dependents(db_session):
    repo = _make_repo(db_session, f"pred-dep-{id(db_session)}")
    _index_file(db_session, repo.id, "app/util.py", "Python", "def helper():\n    return 1\n")
    _index_file(db_session, repo.id, "app/main.py", "Python", "import app.util\n\ndef main():\n    return app.util.helper()\n")
    _index_file(db_session, repo.id, "app/other.py", "Python", "import app.util\n\ndef other():\n    return app.util.helper()\n")
    _build_and_finalize(db_session, repo)
    for path in ("app/util.py", "app/main.py", "app/other.py"):
        _add_commit(db_session, repo.id, path, "change", days_ago=1, sha=f"sha-{path}")

    ranked = incident_prediction.dependency_risk_analysis(db_session, repo.id)
    if ranked:
        assert ranked[0]["dependents"] >= 1


# --- commit_activity_trend -------------------------------------------------------

def test_commit_activity_trend_returns_empty_when_no_commits(db_session):
    repo = _make_repo(db_session, f"pred-trend-empty-{id(db_session)}")
    result = incident_prediction.commit_activity_trend(db_session, repo.id)
    assert result["commit_data_available"] is False
    assert result["points"] == []


def test_commit_activity_trend_buckets_by_week(db_session):
    repo = _make_repo(db_session, f"pred-trend-buckets-{id(db_session)}")
    _index_file(db_session, repo.id, "app/a.py", "Python", "def a():\n    return 1\n")
    for i in range(3):
        _add_commit(db_session, repo.id, "app/a.py", "Fix bug", days_ago=i, sha=f"tw{i}")

    result = incident_prediction.commit_activity_trend(db_session, repo.id, weeks=4)
    assert result["commit_data_available"] is True
    assert len(result["points"]) == 4
    total_commits = sum(p["commit_count"] for p in result["points"])
    assert total_commits == 3
    total_bugfix = sum(p["bugfix_commit_count"] for p in result["points"])
    assert total_bugfix == 3


# --- security_findings -----------------------------------------------------------

def test_security_findings_detects_risky_patterns(db_session):
    repo = _make_repo(db_session, f"pred-sec-{id(db_session)}")
    content = (
        "password = \"hunter2super\"\n"
        "def run(cmd):\n"
        "    os.system(cmd)\n"
        "    eval(cmd)\n"
    )
    _index_file(db_session, repo.id, "app/insecure.py", "Python", content)
    _build_and_finalize(db_session, repo)

    findings = incident_prediction.security_findings(db_session, repo.id)
    patterns_found = {f["pattern"] for f in findings}
    assert "dangerous_eval" in patterns_found
    assert "shell_injection" in patterns_found
    assert "hardcoded_secret" in patterns_found


def test_security_findings_empty_for_clean_file(db_session):
    repo = _make_repo(db_session, f"pred-sec-clean-{id(db_session)}")
    _index_file(db_session, repo.id, "app/clean.py", "Python", "def add(a, b):\n    return a + b\n")
    _build_and_finalize(db_session, repo)
    assert incident_prediction.security_findings(db_session, repo.id) == []


# --- prediction_recommendations ---------------------------------------------------

def test_prediction_recommendations_no_files_returns_info(db_session):
    repo = _make_repo(db_session, f"pred-rec-empty-{id(db_session)}")
    recs = incident_prediction.prediction_recommendations(db_session, repo.id)
    assert len(recs) == 1
    assert recs[0]["category"] == "preventive"


def test_prediction_recommendations_flags_security_category(db_session):
    repo = _make_repo(db_session, f"pred-rec-sec-{id(db_session)}")
    _index_file(db_session, repo.id, "app/insecure.py", "Python", "eval(user_input)\n")
    _build_and_finalize(db_session, repo)
    _add_commit(db_session, repo.id, "app/insecure.py", "add feature", days_ago=1, sha="s1")

    recs = incident_prediction.prediction_recommendations(db_session, repo.id)
    categories = {r["category"] for r in recs}
    assert "security" in categories


# --- build_prediction_dashboard ----------------------------------------------------

def test_build_prediction_dashboard_returns_full_payload(db_session):
    repo = _make_repo(db_session, f"pred-dash-{id(db_session)}")
    _index_file(db_session, repo.id, "app/a.py", "Python", "def a():\n    return 1\n")
    _build_and_finalize(db_session, repo)
    _add_commit(db_session, repo.id, "app/a.py", "Fix bug", days_ago=1, sha="d1")

    dash = incident_prediction.build_prediction_dashboard(db_session, repo.id)
    assert dash["repository_id"] == repo.id
    for key in (
        "repository_risk", "file_risks", "module_risks", "predicted_incidents",
        "hotspot_predictions", "dependency_risks", "trends", "security_findings",
        "recommendations", "disclaimer",
    ):
        assert key in dash
