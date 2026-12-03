"""Regression tests for two genuine defects found while verifying the Step 2 ZIP (reported in STEP3_TEST_REPORT.md).

1. app/main.py had ``import app.models_plugin`` which rebound the module-level name ``app`` (the FastAPI instance) to the
   Python *package*, so ``app.include_router(...)`` raised AttributeError and the backend could not start at all.
2. app/ai/chat/runner.py imported SQLAlchemy ``text`` but ``run_turn`` also used ``text`` as a loop variable, making it a
   function-local name: the PostgreSQL advisory-lock (and unlock) call raised UnboundLocalError, so every chat turn on
   PostgreSQL failed with ``lock_unavailable``.
"""
import ast
import os

from fastapi import FastAPI

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _src(rel):
    with open(os.path.join(BACKEND, rel), encoding="utf-8") as fh:
        return fh.read()


def test_main_app_name_is_the_fastapi_instance_and_plugin_routes_are_mounted():
    import app.main as main
    assert isinstance(main.app, FastAPI), "module-level `app` must stay the FastAPI instance"
    paths = set(main.app.openapi()["paths"])
    for p in ("/api/v1/plugin-runtime/status", "/api/v1/plugin-runtime/overview", "/api/v1/plugins/catalog"):
        assert p in paths, p


def test_main_never_rebinds_app_via_plain_import_statement():
    tree = ast.parse(_src("app/main.py"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = (alias.asname or alias.name.split(".")[0])
                assert bound != "app", "`import %s` rebinds the FastAPI instance name" % alias.name
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                assert (alias.asname or alias.name) != "app" or node.module != "app" or alias.asname, "from app import app shadows"


def test_plugin_tables_are_still_registered_with_sqlalchemy_metadata():
    import app.main  # noqa: F401
    from app.database import Base
    assert "plugin_installs" in Base.metadata.tables and "plugin_audit_events" in Base.metadata.tables


def _function(tree, name):
    return next(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name)


def test_chat_runner_does_not_shadow_sqlalchemy_text_in_run_turn():
    tree = ast.parse(_src("app/ai/chat/runner.py"))
    fn = _function(tree, "run_turn")
    local_text = [n for n in ast.walk(fn) if isinstance(n, ast.Name) and n.id == "text" and isinstance(n.ctx, ast.Store)]
    sql_calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "text"]
    assert not sql_calls, "run_turn calls `text(...)`; a local variable named `text` makes that an UnboundLocalError"
    # both the lock and the unlock statement must go through the non-shadowed alias
    src = _src("app/ai/chat/runner.py")
    assert "sql_text(\"SELECT pg_try_advisory_lock" in src and "sql_text(\"SELECT pg_advisory_unlock" in src
    assert local_text, "sanity: the loop variable that caused the original bug still exists, so the alias is what protects us"


def test_postgres_advisory_lock_path_is_guarded():
    """Guard that the PostgreSQL lock path (which only exists on PostgreSQL) is present and reports failures explicitly."""
    from app.database import engine
    if engine.dialect.name != "postgresql":
        import pytest
        pytest.skip("advisory-lock path only exists on PostgreSQL")
    from app.ai.chat import runner
    import inspect
    assert "lock_unavailable" in inspect.getsource(runner.run_turn)
    # Full streaming behaviour is exercised by tests/test_chat_api.py (22 tests that failed before the fix).
