from app.models import CallEdge, CodeFile, Repository, Symbol
from app.services.call_graph_builder import build_call_graph
from app.services.symbol_extractor import extract_symbols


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


def _make_repo(db_session, name):
    repo = Repository(organization_id=None, owner="octocat", name=name)
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)
    return repo


def test_call_graph_detects_call_to_known_symbol(db_session):
    repo = _make_repo(db_session, f"call-repo-{id(db_session)}")
    content = (
        "def helper():\n"
        "    return 1\n"
        "\n"
        "def main():\n"
        "    x = helper()\n"
        "    return x\n"
    )
    f = _index_file(db_session, repo.id, "app.py", "Python", content)

    created = build_call_graph(db_session, repo.id)
    db_session.commit()

    edges = db_session.query(CallEdge).filter(CallEdge.repository_id == repo.id).all()
    assert created == len(edges) == 1
    assert edges[0].callee_name == "helper"
    caller = db_session.query(Symbol).filter(Symbol.id == edges[0].caller_symbol_id).first()
    callee = db_session.query(Symbol).filter(Symbol.id == edges[0].callee_symbol_id).first()
    assert caller.name == "main"
    assert callee.name == "helper"
    assert edges[0].file_id == f.id


def test_call_graph_never_fabricates_edge_for_unknown_call(db_session):
    repo = _make_repo(db_session, f"call-repo-unknown-{id(db_session)}")
    content = (
        "def main():\n"
        "    print(len(some_list))\n"  # print/len are not indexed symbols -> no edges
    )
    _index_file(db_session, repo.id, "app.py", "Python", content)

    created = build_call_graph(db_session, repo.id)
    assert created == 0


def test_call_graph_detects_direct_recursion(db_session):
    repo = _make_repo(db_session, f"call-repo-recursive-{id(db_session)}")
    content = "def factorial(n):\n    return n * factorial(n - 1)\n"
    _index_file(db_session, repo.id, "app.py", "Python", content)

    build_call_graph(db_session, repo.id)
    db_session.commit()
    edges = db_session.query(CallEdge).filter(CallEdge.repository_id == repo.id).all()
    # factorial calling itself IS a legitimate, resolvable edge (calls a known symbol)
    assert len(edges) == 1
    assert edges[0].callee_name == "factorial"


def test_call_graph_unsupported_language_produces_no_edges(db_session):
    repo = _make_repo(db_session, f"call-repo-unsupported-{id(db_session)}")
    f = CodeFile(repository_id=repo.id, path="data.yml", language="YAML", content="key: value\n")
    db_session.add(f)
    db_session.commit()

    created = build_call_graph(db_session, repo.id)
    assert created == 0


def test_call_graph_prefers_same_file_symbol_when_names_collide(db_session):
    repo = _make_repo(db_session, f"call-repo-collide-{id(db_session)}")
    f1 = _index_file(db_session, repo.id, "a.py", "Python",
                      "def run():\n    return 1\n\ndef caller():\n    return run()\n")
    _index_file(db_session, repo.id, "b.py", "Python", "def run():\n    return 2\n")

    build_call_graph(db_session, repo.id)
    db_session.commit()

    edges = db_session.query(CallEdge).filter(CallEdge.repository_id == repo.id, CallEdge.callee_name == "run").all()
    assert len(edges) == 1
    callee = db_session.query(Symbol).filter(Symbol.id == edges[0].callee_symbol_id).first()
    assert callee.file_id == f1.id  # same-file "run" preferred over b.py's "run"


def test_call_graph_rebuild_clears_previous_edges(db_session):
    repo = _make_repo(db_session, f"call-repo-rebuild-{id(db_session)}")
    _index_file(db_session, repo.id, "app.py", "Python", "def helper():\n    pass\n\ndef main():\n    helper()\n")
    build_call_graph(db_session, repo.id)
    db_session.commit()
    first_count = db_session.query(CallEdge).filter(CallEdge.repository_id == repo.id).count()

    build_call_graph(db_session, repo.id)
    db_session.commit()
    second_count = db_session.query(CallEdge).filter(CallEdge.repository_id == repo.id).count()
    assert first_count == second_count == 1
