from app.models import CodeFile, Repository, Symbol
from app.services import context_graph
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


def _build_chain_repo(db_session, name):
    """core.py <- service.py <- api.py, with a call edge api.main() -> service.run()."""
    repo = _make_repo(db_session, name)
    core = _index_file(db_session, repo.id, "app/core.py", "Python", "def base():\n    pass\n")
    service = _index_file(db_session, repo.id, "app/service.py", "Python",
                           "import app.core\n\ndef run():\n    pass\n")
    api = _index_file(db_session, repo.id, "app/api.py", "Python",
                       "import app.service\n\ndef main():\n    return run()\n")
    build_dependency_graph(db_session, repo.id)
    build_call_graph(db_session, repo.id)
    db_session.commit()
    return repo, core, service, api


def test_graph_overview_includes_file_and_symbol_nodes(db_session):
    repo, core, service, api = _build_chain_repo(db_session, f"ctx-repo-overview-{id(db_session)}")
    overview = context_graph.graph_overview(db_session, repo.id)

    assert overview["file_count"] == 3
    file_node_ids = {n["id"] for n in overview["nodes"] if n["type"] == "file"}
    assert f"file:{core.id}" in file_node_ids
    symbol_node_ids = {n["id"] for n in overview["nodes"] if n["type"] == "symbol"}
    assert len(symbol_node_ids) == overview["symbol_count"]
    edge_types = {e["type"] for e in overview["edges"]}
    assert "depends_on" in edge_types
    assert "calls" in edge_types


def test_graph_overview_truncates_at_max_nodes(db_session):
    repo, *_ = _build_chain_repo(db_session, f"ctx-repo-truncate-{id(db_session)}")
    overview = context_graph.graph_overview(db_session, repo.id, max_nodes=1)
    assert overview["truncated"] is True


def test_graph_neighbors_finds_direct_file_dependency(db_session):
    repo, core, service, api = _build_chain_repo(db_session, f"ctx-repo-neighbors-{id(db_session)}")
    result = context_graph.graph_neighbors(db_session, repo.id, f"file:{service.id}", depth=1)
    neighbor_paths = {n["label"] for n in result["neighbors"] if n["type"] == "file"}
    assert "app/core.py" in neighbor_paths


def test_graph_neighbors_respects_depth(db_session):
    repo, core, service, api = _build_chain_repo(db_session, f"ctx-repo-depth-{id(db_session)}")
    depth1 = context_graph.graph_neighbors(db_session, repo.id, f"file:{api.id}", depth=1)
    depth2 = context_graph.graph_neighbors(db_session, repo.id, f"file:{api.id}", depth=2)
    depth1_paths = {n["label"] for n in depth1["neighbors"]}
    depth2_paths = {n["label"] for n in depth2["neighbors"]}
    assert "app/core.py" not in depth1_paths
    assert "app/core.py" in depth2_paths


def test_graph_neighbors_unknown_node_returns_empty(db_session):
    repo, *_ = _build_chain_repo(db_session, f"ctx-repo-unknown-{id(db_session)}")
    result = context_graph.graph_neighbors(db_session, repo.id, "file:CF-doesnotexist")
    assert result["neighbors"] == []


def test_shortest_path_between_connected_files(db_session):
    repo, core, service, api = _build_chain_repo(db_session, f"ctx-repo-path-{id(db_session)}")
    result = context_graph.shortest_path(db_session, repo.id, f"file:{api.id}", f"file:{core.id}")
    assert result["found"] is True
    path_labels = [n["label"] for n in result["path"]]
    assert path_labels[0] == "app/api.py"
    assert path_labels[-1] == "app/core.py"


def test_shortest_path_same_node(db_session):
    repo, core, *_ = _build_chain_repo(db_session, f"ctx-repo-samepath-{id(db_session)}")
    result = context_graph.shortest_path(db_session, repo.id, f"file:{core.id}", f"file:{core.id}")
    assert result["found"] is True
    assert len(result["path"]) == 1


def test_shortest_path_disconnected_nodes_returns_not_found(db_session):
    repo = _make_repo(db_session, f"ctx-repo-disconnected-{id(db_session)}")
    a = _index_file(db_session, repo.id, "a.py", "Python", "x = 1\n")
    b = _index_file(db_session, repo.id, "b.py", "Python", "y = 2\n")
    build_dependency_graph(db_session, repo.id)
    db_session.commit()

    result = context_graph.shortest_path(db_session, repo.id, f"file:{a.id}", f"file:{b.id}")
    assert result["found"] is False
    assert result["path"] == []


def test_dependency_chain_walks_forward_transitively(db_session):
    repo, core, service, api = _build_chain_repo(db_session, f"ctx-repo-chain-{id(db_session)}")
    result = context_graph.dependency_chain(db_session, repo.id, api.id)
    chain_paths = {c["path"]: c["depth"] for c in result["chain"]}
    assert chain_paths["app/api.py"] == 0
    assert chain_paths["app/service.py"] == 1
    assert chain_paths["app/core.py"] == 2


def test_impact_graph_walks_backward_transitively(db_session):
    repo, core, service, api = _build_chain_repo(db_session, f"ctx-repo-impact-{id(db_session)}")
    result = context_graph.impact_graph(db_session, repo.id, core.id)
    impacted_paths = {n["path"]: n["depth"] for n in result["nodes"]}
    assert impacted_paths["app/core.py"] == 0
    assert impacted_paths["app/service.py"] == 1
    assert impacted_paths["app/api.py"] == 2
    assert len(result["edges"]) == 2


def test_impact_graph_no_dependents_returns_only_self(db_session):
    repo = _make_repo(db_session, f"ctx-repo-impact-empty-{id(db_session)}")
    f = _index_file(db_session, repo.id, "lonely.py", "Python", "x = 1\n")
    build_dependency_graph(db_session, repo.id)
    db_session.commit()

    result = context_graph.impact_graph(db_session, repo.id, f.id)
    assert len(result["nodes"]) == 1
    assert result["edges"] == []
