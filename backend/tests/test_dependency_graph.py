from app.models import CodeFile, FileDependency, Repository
from app.services import dependency_parser
from app.services.dependency_graph_builder import build_dependency_graph


def test_parse_imports_python():
    content = "import os\nfrom app.models import Foo\nfrom . import bar\n"
    imports = dependency_parser.parse_imports("Python", content)
    assert "os" in imports
    assert "app.models" in imports


def test_parse_imports_javascript():
    content = "import Foo from './foo';\nimport './styles.css';\nconst x = require('../utils/helper');\n"
    imports = dependency_parser.parse_imports("JavaScript", content)
    assert "./foo" in imports
    assert "./styles.css" in imports
    assert "../utils/helper" in imports


def test_parse_imports_go_handles_block_and_single():
    content = 'import (\n\t"fmt"\n\t"github.com/acme/pkg"\n)\n\nimport "os"\n'
    imports = dependency_parser.parse_imports("Go", content)
    assert set(imports) == {"fmt", "github.com/acme/pkg", "os"}


def test_parse_imports_rust_expands_brace_group():
    content = "use std::{fs, io};\nuse crate::models::User;\n"
    imports = dependency_parser.parse_imports("Rust", content)
    assert "std::fs" in imports
    assert "std::io" in imports
    assert "crate::models::User" in imports


def test_parse_imports_unsupported_language_returns_empty():
    assert dependency_parser.parse_imports("COBOL", "some content") == []


def test_parse_imports_empty_content_returns_empty():
    assert dependency_parser.parse_imports("Python", "") == []


def test_resolve_import_python_relative(db_session):
    indexed = {"app/models.py": object(), "app/__init__.py": object()}
    resolved_path, resolved = dependency_parser.resolve_import("app/routers/repositories.py", "app.models", indexed)
    assert resolved_path == "app/models.py"
    assert resolved is True


def test_resolve_import_unresolvable_returns_false():
    indexed = {"app/models.py": object()}
    resolved_path, resolved = dependency_parser.resolve_import("app/main.py", "numpy", indexed)
    assert resolved is False


def _make_repo_with_files(db_session, org_id=None):
    repo = Repository(organization_id=org_id, owner="octocat", name=f"dep-repo-{id(db_session)}")
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)

    f1 = CodeFile(repository_id=repo.id, path="app/main.py", language="Python",
                   content="import app.utils\n\ndef run():\n    pass\n", lines_of_code=4)
    f2 = CodeFile(repository_id=repo.id, path="app/utils.py", language="Python",
                   content="def helper():\n    return 1\n", lines_of_code=2)
    f3 = CodeFile(repository_id=repo.id, path="app/orphan.py", language="Python",
                   content="import numpy\n", lines_of_code=1)
    db_session.add_all([f1, f2, f3])
    db_session.commit()
    for f in (f1, f2, f3):
        db_session.refresh(f)
    return repo, f1, f2, f3


def test_build_dependency_graph_creates_resolved_edge(db_session):
    repo, f1, f2, f3 = _make_repo_with_files(db_session)
    count = build_dependency_graph(db_session, repo.id)
    db_session.commit()

    edges = db_session.query(FileDependency).filter(FileDependency.repository_id == repo.id).all()
    assert count == len(edges) == 2  # f1 -> app.utils, f3 -> numpy

    resolved_edges = [e for e in edges if e.resolved]
    assert len(resolved_edges) == 1
    assert resolved_edges[0].from_file_id == f1.id
    assert resolved_edges[0].to_file_id == f2.id

    unresolved_edges = [e for e in edges if not e.resolved]
    assert len(unresolved_edges) == 1
    assert unresolved_edges[0].to_file_id is None
    assert unresolved_edges[0].import_raw == "numpy"


def test_build_dependency_graph_is_idempotent_on_rerun(db_session):
    repo, *_ = _make_repo_with_files(db_session)
    build_dependency_graph(db_session, repo.id)
    db_session.commit()
    build_dependency_graph(db_session, repo.id)
    db_session.commit()

    edges = db_session.query(FileDependency).filter(FileDependency.repository_id == repo.id).all()
    assert len(edges) == 2  # rebuilt, not duplicated


def test_build_dependency_graph_skips_files_without_content(db_session):
    repo = Repository(organization_id=None, owner="o", name=f"empty-repo-{id(db_session)}")
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)
    binary_file = CodeFile(repository_id=repo.id, path="assets/logo.png", language="", content=None)
    db_session.add(binary_file)
    db_session.commit()

    count = build_dependency_graph(db_session, repo.id)
    assert count == 0
