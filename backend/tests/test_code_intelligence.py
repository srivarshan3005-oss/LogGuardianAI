from app.models import CodeFile, Repository, Symbol
from app.services import code_intelligence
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
                 lines_of_code=len(content.splitlines()))
    db_session.add(f)
    db_session.commit()
    db_session.refresh(f)
    for sym in extract_symbols(language, content):
        db_session.add(Symbol(file_id=f.id, repository_id=repo_id, name=sym["name"], kind=sym["kind"],
                               line_number=sym["line_number"], signature=sym["signature"]))
    db_session.commit()
    return f


def test_summarize_file_reports_symbol_and_import_counts(db_session):
    repo = _make_repo(db_session, f"ci-repo-file-{id(db_session)}")
    content = (
        "import os\n"
        "import sys\n"
        "\n"
        "class Widget:\n"
        "    pass\n"
        "\n"
        "def build():\n"
        "    pass\n"
    )
    f = _index_file(db_session, repo.id, "widget.py", "Python", content)

    summary = code_intelligence.summarize_file(db_session, f)
    assert summary["symbol_count"] == 2
    assert summary["import_count"] == 2
    assert summary["symbol_breakdown"]["class"] == 1
    assert summary["symbol_breakdown"]["function"] == 1
    assert "widget.py" in summary["summary"]


def test_summarize_file_extracts_python_docstring(db_session):
    repo = _make_repo(db_session, f"ci-repo-doc-{id(db_session)}")
    content = '"""Handles payment processing for the checkout flow."""\nimport os\n'
    f = _index_file(db_session, repo.id, "payments.py", "Python", content)

    summary = code_intelligence.summarize_file(db_session, f)
    assert "payment processing" in summary["documentation"]


def test_summarize_file_no_symbols_notes_it(db_session):
    repo = _make_repo(db_session, f"ci-repo-nosym-{id(db_session)}")
    f = _index_file(db_session, repo.id, "config.yml", "YAML", "key: value\n")
    summary = code_intelligence.summarize_file(db_session, f)
    assert summary["symbol_count"] == 0
    assert "No function/class declarations" in summary["summary"]


def test_summarize_symbol_includes_caller_and_callee_counts(db_session):
    repo = _make_repo(db_session, f"ci-repo-sym-{id(db_session)}")
    content = "def helper():\n    return 1\n\ndef main():\n    return helper()\n"
    _index_file(db_session, repo.id, "app.py", "Python", content)
    build_call_graph(db_session, repo.id)
    db_session.commit()

    helper_symbol = db_session.query(Symbol).filter(Symbol.repository_id == repo.id, Symbol.name == "helper").first()
    summary = code_intelligence.summarize_symbol(db_session, helper_symbol)
    assert summary["caller_count"] == 1
    assert summary["callee_count"] == 0
    assert "helper" in summary["summary"]


def test_explain_code_detects_constructs():
    snippet = "for item in items:\n    if item.valid:\n        try:\n            process(item)\n        except ValueError:\n            pass\n"
    result = code_intelligence.explain_code(snippet, "Python")
    constructs = {c["construct"] for c in result["constructs_detected"]}
    assert "loop" in constructs
    assert "conditional" in constructs
    assert "error handling" in constructs
    assert result["line_count"] == 6


def test_explain_code_no_constructs_detected():
    result = code_intelligence.explain_code("x = 1\ny = 2\n", "Python")
    assert result["constructs_detected"] == []
    assert "no recognizable control-flow" in result["explanation"]


def test_related_files_uses_dependency_graph(db_session):
    repo = _make_repo(db_session, f"ci-repo-related-{id(db_session)}")
    f1 = _index_file(db_session, repo.id, "app/main.py", "Python", "import app.utils\n")
    f2 = _index_file(db_session, repo.id, "app/utils.py", "Python", "def helper():\n    pass\n")
    build_dependency_graph(db_session, repo.id)
    db_session.commit()

    related = code_intelligence.related_files(db_session, repo.id, f1)
    assert any(r["path"] == "app/utils.py" and r["relationship"] == "imports" for r in related)

    related_reverse = code_intelligence.related_files(db_session, repo.id, f2)
    assert any(r["path"] == "app/main.py" and r["relationship"] == "imported_by" for r in related_reverse)


def test_impacted_files_reverse_dependency_bfs(db_session):
    repo = _make_repo(db_session, f"ci-repo-impact-{id(db_session)}")
    core = _index_file(db_session, repo.id, "app/core.py", "Python", "def base():\n    pass\n")
    _index_file(db_session, repo.id, "app/service.py", "Python", "import app.core\n")
    _index_file(db_session, repo.id, "app/api.py", "Python", "import app.service\n")
    build_dependency_graph(db_session, repo.id)
    db_session.commit()

    impacted = code_intelligence.impacted_files(db_session, repo.id, core, max_depth=2)
    paths = {r["path"] for r in impacted}
    assert "app/service.py" in paths
    assert "app/api.py" in paths


def test_impacted_files_no_dependents_returns_empty(db_session):
    repo = _make_repo(db_session, f"ci-repo-impact-empty-{id(db_session)}")
    f = _index_file(db_session, repo.id, "app/lonely.py", "Python", "def x():\n    pass\n")
    build_dependency_graph(db_session, repo.id)
    db_session.commit()
    assert code_intelligence.impacted_files(db_session, repo.id, f) == []


def test_navigate_find_definition(db_session):
    repo = _make_repo(db_session, f"ci-repo-nav-def-{id(db_session)}")
    _index_file(db_session, repo.id, "app.py", "Python", "def process_payment():\n    pass\n")
    result = code_intelligence.navigate(db_session, repo.id, "where is process_payment defined")
    assert result["intent"] == "find_definition"
    assert result["results"][0]["name"] == "process_payment"


def test_navigate_find_callers(db_session):
    repo = _make_repo(db_session, f"ci-repo-nav-callers-{id(db_session)}")
    _index_file(db_session, repo.id, "app.py", "Python", "def helper():\n    pass\n\ndef main():\n    helper()\n")
    build_call_graph(db_session, repo.id)
    db_session.commit()

    result = code_intelligence.navigate(db_session, repo.id, "what calls helper")
    assert result["intent"] == "find_callers"
    assert result["results"][0]["caller"] == "main"


def test_navigate_unknown_symbol_returns_note(db_session):
    repo = _make_repo(db_session, f"ci-repo-nav-unknown-{id(db_session)}")
    result = code_intelligence.navigate(db_session, repo.id, "where is nonexistent_symbol defined")
    assert result["results"] == []
    assert result["note"]


def test_navigate_falls_back_to_general_search(db_session):
    repo = _make_repo(db_session, f"ci-repo-nav-general-{id(db_session)}")
    _index_file(db_session, repo.id, "app.py", "Python", "def compute_totals():\n    pass\n")
    result = code_intelligence.navigate(db_session, repo.id, "compute_totals")
    assert result["intent"] in ("general_search", "find_definition")
    assert any(r.get("name") == "compute_totals" for r in result["results"])
