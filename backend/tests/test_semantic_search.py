from app.models import CodeEmbedding, CodeFile, Repository
from app.services import semantic_search


def _make_repo(db_session, name):
    repo = Repository(organization_id=None, owner="octocat", name=name)
    db_session.add(repo)
    db_session.commit()
    db_session.refresh(repo)
    return repo


def test_tokenize_splits_snake_and_camel_case():
    tokens = semantic_search.tokenize("validate_password_strength checkPasswordStrength")
    assert "validate" in tokens
    assert "password" in tokens
    assert "strength" in tokens
    assert "check" in tokens


def test_build_vector_empty_text_returns_empty():
    vector, norm = semantic_search.build_vector("")
    assert vector == {}
    assert norm == 0.0


def test_cosine_similarity_identical_vectors_is_one():
    vector, norm = semantic_search.build_vector("password authentication token validation")
    sim = semantic_search.cosine_similarity(vector, norm, vector, norm)
    assert abs(sim - 1.0) < 1e-9


def test_cosine_similarity_unrelated_text_is_low():
    v1, n1 = semantic_search.build_vector("password authentication login security")
    v2, n2 = semantic_search.build_vector("banana fruit smoothie recipe kitchen")
    sim = semantic_search.cosine_similarity(v1, n1, v2, n2)
    assert sim < 0.3


def test_ensure_embeddings_creates_and_reuses(db_session):
    repo = _make_repo(db_session, f"sem-repo-{id(db_session)}")
    f = CodeFile(repository_id=repo.id, path="auth.py", language="Python",
                 content="def validate_password(pw):\n    return len(pw) > 8\n")
    db_session.add(f)
    db_session.commit()
    db_session.refresh(f)

    computed_first = semantic_search.ensure_embeddings(db_session, repo.id)
    assert computed_first == 1
    embedding = db_session.query(CodeEmbedding).filter(CodeEmbedding.file_id == f.id).first()
    assert embedding is not None
    assert embedding.norm > 0

    computed_second = semantic_search.ensure_embeddings(db_session, repo.id)
    assert computed_second == 0  # already fresh, not recomputed


def test_semantic_search_finds_conceptually_related_file_without_exact_match(db_session):
    repo = _make_repo(db_session, f"sem-repo-nl-{id(db_session)}")
    f1 = CodeFile(repository_id=repo.id, path="auth/password_validator.py", language="Python",
                   content="def check_strength(password):\n    # verifies password complexity and length\n    return len(password) >= 8\n")
    f2 = CodeFile(repository_id=repo.id, path="reports/export.py", language="Python",
                   content="def export_csv(rows):\n    # writes report rows to a csv file on disk\n    pass\n")
    db_session.add_all([f1, f2])
    db_session.commit()

    results = semantic_search.semantic_search(db_session, [repo.id], "password strength validation", limit=5)
    assert results
    assert results[0]["path"] == "auth/password_validator.py"


def test_semantic_search_no_repositories_returns_empty(db_session):
    assert semantic_search.semantic_search(db_session, [], "anything") == []


def test_semantic_search_empty_query_returns_empty(db_session):
    repo = _make_repo(db_session, f"sem-repo-empty-{id(db_session)}")
    assert semantic_search.semantic_search(db_session, [repo.id], "   ") == []
