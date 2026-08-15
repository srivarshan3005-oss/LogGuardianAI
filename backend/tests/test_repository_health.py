from app.models import CodeFile, Repository, Symbol
from app.services import repository_health
from app.services.call_graph_builder import build_call_graph
from app.services.dependency_graph_builder import build_dependency_graph
from app.services.symbol_extractor import extract_symbols


def _make_repo(db_session, name):
    repo = Repository(organization_id=None, owner="octocat", name=name)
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


def _build_and_finalize(db_session, repo):
    build_dependency_graph(db_session, repo.id)
    build_call_graph(db_session, repo.id)
    db_session.commit()


# --- code_metrics -------------------------------------------------------------

def test_code_metrics_computes_totals_and_language_breakdown(db_session):
    repo = _make_repo(db_session, f"health-metrics-{id(db_session)}")
    _index_file(db_session, repo.id, "app/a.py", "Python", "def a():\n    return 1\n")
    _index_file(db_session, repo.id, "app/b.js", "JavaScript", "function b() {\n  return 1;\n}\n")
    _build_and_finalize(db_session, repo)

    metrics = repository_health.code_metrics(db_session, repo.id)
    assert metrics["file_count"] == 2
    assert metrics["symbol_count"] == 2
    assert metrics["language_breakdown"] == {"Python": 1, "JavaScript": 1}
    assert metrics["large_file_count"] == 0


def test_code_metrics_flags_large_files(db_session):
    repo = _make_repo(db_session, f"health-large-{id(db_session)}")
    big_content = "\n".join(f"x{i} = {i}" for i in range(repository_health.LARGE_FILE_THRESHOLD + 10))
    _index_file(db_session, repo.id, "app/big.py", "Python", big_content)
    _build_and_finalize(db_session, repo)

    metrics = repository_health.code_metrics(db_session, repo.id)
    assert metrics["large_file_count"] == 1


def test_code_metrics_empty_repository_returns_zeros(db_session):
    repo = _make_repo(db_session, f"health-empty-{id(db_session)}")
    metrics = repository_health.code_metrics(db_session, repo.id)
    assert metrics["file_count"] == 0
    assert metrics["average_lines_per_file"] == 0.0


# --- largest_files / most_complex_files ---------------------------------------

def test_largest_files_orders_by_lines_of_code(db_session):
    repo = _make_repo(db_session, f"health-largest-{id(db_session)}")
    _index_file(db_session, repo.id, "small.py", "Python", "x = 1\n")
    _index_file(db_session, repo.id, "big.py", "Python", "\n".join(f"x{i} = {i}" for i in range(50)))
    _build_and_finalize(db_session, repo)

    largest = repository_health.largest_files(db_session, repo.id)
    assert largest[0]["path"] == "big.py"


def test_most_complex_files_ranks_branching_code_higher(db_session):
    repo = _make_repo(db_session, f"health-complex-{id(db_session)}")
    _index_file(db_session, repo.id, "simple.py", "Python", "x = 1\ny = 2\n")
    branchy = "\n".join([
        "def f(items):",
        "    for i in items:",
        "        if i > 0:",
        "            try:",
        "                pass",
        "            except ValueError:",
        "                pass",
        "        elif i < 0:",
        "            while i:",
        "                i += 1",
    ])
    _index_file(db_session, repo.id, "branchy.py", "Python", branchy)
    _build_and_finalize(db_session, repo)

    ranked = repository_health.most_complex_files(db_session, repo.id)
    assert ranked[0]["path"] == "branchy.py"
    assert ranked[0]["complexity_score"] > ranked[-1]["complexity_score"]


# --- dependency_density --------------------------------------------------------

def test_dependency_density_counts_resolved_and_unresolved(db_session):
    repo = _make_repo(db_session, f"health-density-{id(db_session)}")
    _index_file(db_session, repo.id, "app/core.py", "Python", "def base():\n    pass\n")
    _index_file(db_session, repo.id, "app/service.py", "Python",
                "import app.core\nimport numpy\n\ndef run():\n    pass\n")
    _build_and_finalize(db_session, repo)

    density = repository_health.dependency_density(db_session, repo.id)
    assert density["resolved_edge_count"] == 1
    assert density["unresolved_edge_count"] == 1
    assert density["most_connected_files"][0]["path"] in ("app/core.py", "app/service.py")


def test_dependency_density_empty_repository(db_session):
    repo = _make_repo(db_session, f"health-density-empty-{id(db_session)}")
    density = repository_health.dependency_density(db_session, repo.id)
    assert density["file_count"] == 0
    assert density["density_ratio"] == 0.0


# --- circular_dependencies ------------------------------------------------------

def test_circular_dependencies_detects_a_cycle(db_session):
    repo = _make_repo(db_session, f"health-cycle-{id(db_session)}")
    _index_file(db_session, repo.id, "app/a.py", "Python", "import app.b\n")
    _index_file(db_session, repo.id, "app/b.py", "Python", "import app.a\n")
    _build_and_finalize(db_session, repo)

    cycles = repository_health.circular_dependencies(db_session, repo.id)
    assert len(cycles) == 1
    assert set(cycles[0]["files"]) == {"app/a.py", "app/b.py"}


def test_circular_dependencies_none_for_acyclic_chain(db_session):
    repo = _make_repo(db_session, f"health-nocycle-{id(db_session)}")
    _index_file(db_session, repo.id, "app/core.py", "Python", "def base():\n    pass\n")
    _index_file(db_session, repo.id, "app/service.py", "Python", "import app.core\n")
    _build_and_finalize(db_session, repo)

    cycles = repository_health.circular_dependencies(db_session, repo.id)
    assert cycles == []


# --- duplicate_symbols -----------------------------------------------------------

def test_duplicate_symbols_finds_same_name_across_files(db_session):
    repo = _make_repo(db_session, f"health-dup-{id(db_session)}")
    _index_file(db_session, repo.id, "a.py", "Python", "def process():\n    pass\n")
    _index_file(db_session, repo.id, "b.py", "Python", "def process():\n    pass\n")
    _build_and_finalize(db_session, repo)

    dup = repository_health.duplicate_symbols(db_session, repo.id)
    assert len(dup) == 1
    assert dup[0]["name"] == "process"
    assert dup[0]["occurrence_count"] == 2


def test_duplicate_symbols_excludes_dunder_methods(db_session):
    repo = _make_repo(db_session, f"health-dup-dunder-{id(db_session)}")
    _index_file(db_session, repo.id, "a.py", "Python", "class A:\n    def __init__(self):\n        pass\n")
    _index_file(db_session, repo.id, "b.py", "Python", "class B:\n    def __init__(self):\n        pass\n")
    _build_and_finalize(db_session, repo)

    dup = repository_health.duplicate_symbols(db_session, repo.id)
    assert dup == []


# --- unused_symbols / dead_symbols -----------------------------------------------

def test_unused_symbols_flags_symbol_never_referenced_elsewhere(db_session):
    repo = _make_repo(db_session, f"health-unused-{id(db_session)}")
    _index_file(db_session, repo.id, "app/utils.py", "Python",
                "def used_helper():\n    pass\n\n\ndef orphan_helper():\n    pass\n")
    _index_file(db_session, repo.id, "app/main.py", "Python",
                "import app.utils\n\ndef main():\n    return used_helper()\n")
    _build_and_finalize(db_session, repo)

    unused = repository_health.unused_symbols(db_session, repo.id)
    names = {u["name"] for u in unused}
    assert "orphan_helper" in names
    assert "used_helper" not in names


def test_dead_symbols_excludes_entrypoint_names(db_session):
    repo = _make_repo(db_session, f"health-dead-{id(db_session)}")
    _index_file(db_session, repo.id, "app/main.py", "Python",
                "def main():\n    pass\n\n\ndef orphan():\n    pass\n")
    _build_and_finalize(db_session, repo)

    dead = repository_health.dead_symbols(db_session, repo.id)
    names = {d["name"] for d in dead}
    assert "orphan" in names
    assert "main" not in names


# --- risk_hotspots -----------------------------------------------------------------

def test_risk_hotspots_ranks_complex_and_depended_on_files_higher(db_session):
    repo = _make_repo(db_session, f"health-hotspot-{id(db_session)}")
    _index_file(db_session, repo.id, "app/simple.py", "Python", "x = 1\n")
    branchy = "\n".join([
        "def f(items):", "    for i in items:", "        if i:", "            pass",
    ])
    _index_file(db_session, repo.id, "app/core.py", "Python", branchy)
    _index_file(db_session, repo.id, "app/dependent_a.py", "Python", "import app.core\n")
    _index_file(db_session, repo.id, "app/dependent_b.py", "Python", "import app.core\n")
    _build_and_finalize(db_session, repo)

    result = repository_health.risk_hotspots(db_session, repo.id)
    assert result["commit_data_available"] is False
    paths = [h["path"] for h in result["hotspots"]]
    assert paths[0] == "app/core.py"


def test_risk_hotspots_empty_repository(db_session):
    repo = _make_repo(db_session, f"health-hotspot-empty-{id(db_session)}")
    result = repository_health.risk_hotspots(db_session, repo.id)
    assert result == {"hotspots": [], "commit_data_available": False}


# --- quality_score -------------------------------------------------------------

def test_quality_score_penalizes_circular_dependencies(db_session):
    repo = _make_repo(db_session, f"health-score-{id(db_session)}")
    _index_file(db_session, repo.id, "app/a.py", "Python", "import app.b\n")
    _index_file(db_session, repo.id, "app/b.py", "Python", "import app.a\n")
    _build_and_finalize(db_session, repo)

    score = repository_health.quality_score(db_session, repo.id)
    assert score["score"] < 100.0
    factor_names = {f["factor"] for f in score["factors"]}
    assert "circular_dependencies" in factor_names
    circular_factor = next(f for f in score["factors"] if f["factor"] == "circular_dependencies")
    assert circular_factor["points"] > 0


def test_quality_score_empty_repository_returns_zero_with_note(db_session):
    repo = _make_repo(db_session, f"health-score-empty-{id(db_session)}")
    score = repository_health.quality_score(db_session, repo.id)
    assert score["score"] == 0.0
    assert score["grade"] == "N/A"
    assert score["note"]


def test_quality_score_clean_small_repo_scores_highly(db_session):
    repo = _make_repo(db_session, f"health-score-clean-{id(db_session)}")
    _index_file(db_session, repo.id, "app/main.py", "Python",
                "def helper():\n    return 1\n\n\ndef main():\n    return helper()\n")
    _build_and_finalize(db_session, repo)

    score = repository_health.quality_score(db_session, repo.id)
    assert score["score"] >= 90.0
    assert score["grade"] == "A"


# --- recommendations -----------------------------------------------------------

def test_recommendations_flag_circular_dependencies(db_session):
    repo = _make_repo(db_session, f"health-recs-cycle-{id(db_session)}")
    _index_file(db_session, repo.id, "app/a.py", "Python", "import app.b\n")
    _index_file(db_session, repo.id, "app/b.py", "Python", "import app.a\n")
    _build_and_finalize(db_session, repo)

    recs = repository_health.recommendations(db_session, repo.id)
    titles = " ".join(r["title"] for r in recs)
    assert "circular dependency" in titles.lower()


def test_recommendations_empty_repository(db_session):
    repo = _make_repo(db_session, f"health-recs-empty-{id(db_session)}")
    recs = repository_health.recommendations(db_session, repo.id)
    assert len(recs) == 1
    assert recs[0]["severity"] == "info"


def test_recommendations_default_to_no_significant_issues(db_session):
    repo = _make_repo(db_session, f"health-recs-clean-{id(db_session)}")
    _index_file(db_session, repo.id, "app/main.py", "Python",
                "def helper():\n    return 1\n\n\ndef main():\n    return helper()\n")
    _build_and_finalize(db_session, repo)

    recs = repository_health.recommendations(db_session, repo.id)
    assert any(r["severity"] == "info" for r in recs)


# --- build_health_dashboard (orchestrator) --------------------------------------

def test_build_health_dashboard_returns_full_payload(db_session):
    repo = _make_repo(db_session, f"health-dashboard-{id(db_session)}")
    _index_file(db_session, repo.id, "app/utils.py", "Python",
                "def used_helper():\n    pass\n\n\ndef orphan_helper():\n    pass\n")
    _index_file(db_session, repo.id, "app/main.py", "Python",
                "import app.utils\n\ndef main():\n    return used_helper()\n")
    _build_and_finalize(db_session, repo)

    dashboard = repository_health.build_health_dashboard(db_session, repo.id)
    assert dashboard["repository_id"] == repo.id
    assert dashboard["metrics"]["file_count"] == 2
    assert isinstance(dashboard["quality_score"]["score"], float)
    assert isinstance(dashboard["recommendations"], list)
    assert any(u["name"] == "orphan_helper" for u in dashboard["unused_symbols"])
    assert any(d["name"] == "orphan_helper" for d in dashboard["dead_symbols"])
