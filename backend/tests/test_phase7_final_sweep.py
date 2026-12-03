"""
Phase 7 — Item 9: final security sweep regression tests.

Covers the two hygiene gaps found in this pass:
  - No backend/.gitignore existed at all (only frontend/.gitignore did) —
    if this project is ever put under version control, .env/__pycache__/
    venv/ etc. could be accidentally committed with no gitignore to stop it.
  - frontend/.gitignore's `*.local` glob does not actually match a plain
    `.env` file (only `something.local`), so `.env` was never explicitly
    excluded there either.

Also re-confirms, as a regression guard, that safe-guards from earlier
Phase 7 items are still intact: AI provider error logging never uses
logger.exception() (Item 6), rate limiting defaults on (Item 3/7), and the
production insecure-secret guard is still wired up (Item 3).
"""
import os
import re

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _read(*parts: str) -> str:
    with open(os.path.join(_REPO_ROOT, *parts)) as f:
        return f.read()


def test_backend_gitignore_exists_and_excludes_env():
    content = _read("backend", ".gitignore")
    assert ".env" in content.splitlines()


def test_frontend_gitignore_excludes_env_explicitly():
    content = _read("frontend", ".gitignore")
    assert ".env" in content.splitlines()


def test_backend_gitignore_excludes_pycache_and_venv():
    content = _read("backend", ".gitignore")
    assert "__pycache__/" in content
    assert any("venv" in line for line in content.splitlines())


# ---------------------------------------------------------------------------
# Regression guards: earlier Phase 7 fixes still intact
# ---------------------------------------------------------------------------

def test_ai_providers_never_use_logger_exception():
    """Item 6's fix: logger.exception() renders a full traceback, which for
    the Gemini adapter specifically would include the API key embedded in
    the request URL. Every provider must route failures through
    log_provider_error() instead, which only ever logs the exception class
    name and HTTP status code."""
    for fname in ("claude_provider.py", "openai_provider.py", "gemini_provider.py"):
        content = _read("backend", "app", "ai", "providers", fname)
        assert "logger.exception" not in content
        assert "log_provider_error" in content

    orchestrator = _read("backend", "app", "ai", "orchestrator.py")
    # Only comments may mention logger.exception (explaining why it's
    # avoided) — no live logger.exception(...) call.
    live_lines = [l for l in orchestrator.splitlines() if not l.strip().startswith("#")]
    assert not any(re.search(r"\blogger\.exception\(", l) for l in live_lines)


def test_rate_limiting_defaults_enabled():
    from app.config import Settings
    assert Settings().rate_limit_enabled is True


def test_production_secret_guard_still_present_in_main():
    content = _read("backend", "app", "main.py")
    assert "INSECURE_DEFAULT_JWT_SECRET" in content
    assert 'settings.environment == "production"' in content


def test_log_upload_never_writes_using_raw_filename():
    """Regression guard against a future path-traversal footgun: the log
    upload handler must only read uploaded content into memory (parsed as
    text), never use the client-supplied filename to open/write a path on
    disk."""
    content = _read("backend", "app", "routers", "logs.py")
    assert "f.filename" in content  # used for extension-check/display
    assert "await f.read()" in content  # content read into memory, not saved to disk
    assert "open(" not in content
