from app.models import CodeFile, Repository, Symbol
from app.services.references import find_references


def _make_repo(db_session, name):
    repo = Repository(organization_id=None, owner="octocat", name=name)
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)
    return repo


def test_find_references_returns_all_usages_across_files(db_session):
    repo = _make_repo(db_session, f"ref-repo-{id(db_session)}")
    f1 = CodeFile(repository_id=repo.id, path="a.py", language="Python",
                   content="def process_order():\n    pass\n")
    f2 = CodeFile(repository_id=repo.id, path="b.py", language="Python",
                   content="from a import process_order\n\nprocess_order()\n")
    db_session.add_all([f1, f2])
    db_session.commit()
    for f in (f1, f2):
        db_session.refresh(f)
    db_session.add(Symbol(file_id=f1.id, repository_id=repo.id, name="process_order",
                           kind="function", line_number=1, signature="def process_order():"))
    db_session.commit()

    results = find_references(db_session, [repo.id], "process_order")
    paths = {r["path"] for r in results}
    assert paths == {"a.py", "b.py"}
    declarations = [r for r in results if r["is_declaration"]]
    assert len(declarations) == 1
    assert declarations[0]["path"] == "a.py"
    assert declarations[0]["line_number"] == 1


def test_find_references_whole_word_match_only(db_session):
    repo = _make_repo(db_session, f"ref-repo-word-{id(db_session)}")
    f = CodeFile(repository_id=repo.id, path="a.py", language="Python",
                 content="def user():\n    pass\n\ndef user_profile():\n    pass\n")
    db_session.add(f)
    db_session.commit()

    results = find_references(db_session, [repo.id], "user")
    lines = {r["line_text"] for r in results}
    assert "def user():" in lines
    assert "def user_profile():" not in lines


def test_find_references_empty_query_returns_empty(db_session):
    repo = _make_repo(db_session, f"ref-repo-empty-{id(db_session)}")
    assert find_references(db_session, [repo.id], "") == []


def test_find_references_no_repositories_returns_empty(db_session):
    assert find_references(db_session, [], "anything") == []


def test_find_references_respects_limit(db_session):
    repo = _make_repo(db_session, f"ref-repo-limit-{id(db_session)}")
    content = "\n".join(f"foo_target()  # call {i}" for i in range(10))
    f = CodeFile(repository_id=repo.id, path="a.py", language="Python", content=content)
    db_session.add(f)
    db_session.commit()

    results = find_references(db_session, [repo.id], "foo_target", limit=3)
    assert len(results) == 3
