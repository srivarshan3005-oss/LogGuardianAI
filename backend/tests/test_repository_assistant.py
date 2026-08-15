"""
Service-level tests for the AI Repository Assistant
(app/services/repository_assistant.py): the context builder, heuristic
Q&A, architecture explanation, and intelligent suggestions. Endpoint-level
tests (including the multi-turn conversation API) live in
test_repository_assistant_endpoints.py.
"""
from app.models import CodeFile, Repository, Symbol
from app.services import repository_assistant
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


_MAIN = "import app.service\n\ndef main():\n    return app.service.run()\n"
_SERVICE = "# Runs the core workflow\ndef run():\n    return validate_password('x')\n\ndef validate_password(pw):\n    return len(pw) > 8\n"


def _seed_basic_repo(db_session, name):
    repo = _make_repo(db_session, name)
    _index_file(db_session, repo.id, "app/main.py", "Python", _MAIN)
    _index_file(db_session, repo.id, "app/service.py", "Python", _SERVICE)
    _build_and_finalize(db_session, repo)
    return repo


# --- build_context -------------------------------------------------------------

def test_build_context_includes_semantic_hits_for_question(db_session):
    repo = _seed_basic_repo(db_session, f"ctx-repo-{id(db_session)}")
    context = repository_assistant.build_context(db_session, repo.id, question="password validation")
    assert any(h["path"] == "app/service.py" for h in context["semantic_hits"])
    assert context["metrics"]["file_count"] == 2


def test_build_context_focused_file_includes_related_and_impacted(db_session):
    repo = _seed_basic_repo(db_session, f"ctx-focus-repo-{id(db_session)}")
    context = repository_assistant.build_context(db_session, repo.id, path="app/service.py")
    assert context["focused_file"]["path"] == "app/service.py"
    assert any(f["path"] == "app/main.py" for f in context["impacted_files"])
    assert len(context["focused_symbols"]) == 2


def test_build_context_no_question_or_path_still_returns_metrics(db_session):
    repo = _seed_basic_repo(db_session, f"ctx-empty-repo-{id(db_session)}")
    context = repository_assistant.build_context(db_session, repo.id)
    assert context["semantic_hits"] == []
    assert context["focused_file"] is None
    assert context["metrics"]["file_count"] == 2


# --- heuristic_answer -----------------------------------------------------------

def test_heuristic_answer_cites_relevant_file_and_symbol(db_session):
    repo = _seed_basic_repo(db_session, f"heur-repo-{id(db_session)}")
    context = repository_assistant.build_context(db_session, repo.id, question="how is the password validated")
    result = repository_assistant.heuristic_answer(db_session, repo.id, "how is the password validated", context)
    assert result["cited_files"]
    assert any(f["path"] == "app/service.py" for f in result["cited_files"])
    assert any(s["name"] == "validate_password" for s in result["cited_symbols"])
    assert result["confidence"] > 0
    assert "service.py" in result["answer"]


def test_heuristic_answer_empty_question_prompts_for_one(db_session):
    repo = _seed_basic_repo(db_session, f"heur-empty-repo-{id(db_session)}")
    context = repository_assistant.build_context(db_session, repo.id, question="")
    result = repository_assistant.heuristic_answer(db_session, repo.id, "", context)
    assert "Ask a question" in result["answer"]
    assert result["cited_files"] == []


def test_heuristic_answer_no_match_reports_repo_scale_instead_of_guessing(db_session):
    repo = _seed_basic_repo(db_session, f"heur-nomatch-repo-{id(db_session)}")
    context = repository_assistant.build_context(db_session, repo.id, question="zzzznonexistenttopicxyz")
    result = repository_assistant.heuristic_answer(db_session, repo.id, "zzzznonexistenttopicxyz", context)
    assert result["cited_files"] == []
    assert "2 indexed file" in result["answer"]


# --- build_prompt ----------------------------------------------------------------

def test_build_prompt_embeds_context_and_question(db_session):
    repo = _seed_basic_repo(db_session, f"prompt-repo-{id(db_session)}")
    context = repository_assistant.build_context(db_session, repo.id, question="password validation", path="app/service.py")
    system, prompt = repository_assistant.build_prompt(repo, "how is the password validated", context)
    assert "cited_files" in system  # instructed to cite only real paths
    assert "app/service.py" in prompt
    assert "how is the password validated" in prompt


def test_build_prompt_includes_history_when_given(db_session):
    repo = _seed_basic_repo(db_session, f"prompt-hist-repo-{id(db_session)}")
    context = repository_assistant.build_context(db_session, repo.id, question="follow up")
    history = [{"role": "user", "content": "what does main do"}, {"role": "assistant", "content": "It calls run()."}]
    _, prompt = repository_assistant.build_prompt(repo, "follow up", context, history)
    assert "what does main do" in prompt
    assert "It calls run()." in prompt


# --- explain_architecture --------------------------------------------------------

def test_explain_architecture_groups_by_top_level_module(db_session):
    repo = _make_repo(db_session, f"arch-repo-{id(db_session)}")
    _index_file(db_session, repo.id, "app/main.py", "Python", _MAIN)
    _index_file(db_session, repo.id, "app/service.py", "Python", _SERVICE)
    _index_file(db_session, repo.id, "lib/helpers.py", "Python", "def helper():\n    pass\n")
    _build_and_finalize(db_session, repo)

    arch = repository_assistant.explain_architecture(db_session, repo.id)
    module_names = {m["name"] for m in arch["modules"]}
    assert module_names == {"app", "lib"}
    assert any(e["path"] == "app/main.py" for e in arch["entrypoints"])
    assert arch["flow"]
    assert arch["flow"][0]["entrypoint"] == "app/main.py"


def test_explain_architecture_empty_repository(db_session):
    repo = _make_repo(db_session, f"arch-empty-repo-{id(db_session)}")
    arch = repository_assistant.explain_architecture(db_session, repo.id)
    assert arch["modules"] == []
    assert "sync this repository" in arch["summary"]


# --- intelligent_suggestions ------------------------------------------------------

def test_suggestions_flags_missing_tests_when_none_exist(db_session):
    repo = _seed_basic_repo(db_session, f"sugg-tests-repo-{id(db_session)}")
    suggestions = repository_assistant.intelligent_suggestions(db_session, repo.id)
    categories = {s["category"] for s in suggestions}
    assert "missing_tests" in categories


def test_suggestions_flags_hardcoded_secret(db_session):
    repo = _make_repo(db_session, f"sugg-secret-repo-{id(db_session)}")
    _index_file(db_session, repo.id, "app/config.py", "Python", 'api_key = "sk_live_abcdef123456"\n')
    _build_and_finalize(db_session, repo)

    suggestions = repository_assistant.intelligent_suggestions(db_session, repo.id)
    security = [s for s in suggestions if s["category"] == "security"]
    assert any("config.py" in s["title"] for s in security)


def test_suggestions_flags_dangerous_call(db_session):
    repo = _make_repo(db_session, f"sugg-danger-repo-{id(db_session)}")
    _index_file(db_session, repo.id, "app/runner.py", "Python", "def run(cmd):\n    return eval(cmd)\n")
    _build_and_finalize(db_session, repo)

    suggestions = repository_assistant.intelligent_suggestions(db_session, repo.id)
    security = [s for s in suggestions if s["category"] == "security"]
    assert any("runner.py" in s["title"] for s in security)


def test_suggestions_focused_on_path_includes_related_and_impacted(db_session):
    repo = _seed_basic_repo(db_session, f"sugg-path-repo-{id(db_session)}")
    suggestions = repository_assistant.intelligent_suggestions(db_session, repo.id, path="app/service.py")
    categories = {s["category"] for s in suggestions}
    assert "impacted_files" in categories


def test_suggestions_unknown_path_returns_error_item(db_session):
    repo = _seed_basic_repo(db_session, f"sugg-badpath-repo-{id(db_session)}")
    suggestions = repository_assistant.intelligent_suggestions(db_session, repo.id, path="does/not/exist.py")
    assert suggestions[0]["category"] == "error"


def test_suggestions_flags_missing_documentation(db_session):
    repo = _make_repo(db_session, f"sugg-docs-repo-{id(db_session)}")
    _index_file(db_session, repo.id, "app/undocumented.py", "Python", "def a():\n    pass\ndef b():\n    pass\n")
    _build_and_finalize(db_session, repo)

    suggestions = repository_assistant.intelligent_suggestions(db_session, repo.id)
    docs = [s for s in suggestions if s["category"] == "documentation"]
    assert any("undocumented.py" in s["title"] for s in docs)
