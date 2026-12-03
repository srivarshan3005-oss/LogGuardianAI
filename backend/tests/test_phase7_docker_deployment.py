"""
Phase 7 — Docker / deployment production audit regression tests.

Two kinds of test here:
  1. App-level behavior tests (real Settings loading) — e.g. proving
     CORS_ORIGINS is genuinely settable via env var, which the previous
     .env.example comment incorrectly claimed was unsupported.
  2. Static-analysis tests over the actual deployment files (Dockerfile,
     docker-compose.yml, docker-compose.dev.yml, nginx.conf) — these do
     NOT build or run any container (no Docker daemon is available in
     this sandbox); they parse/grep the files themselves to catch a
     regression if someone edits them later. Clearly not a substitute for
     live `docker build`/`docker run` verification.
"""
import os

import yaml

from app.config import Settings

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _read(*parts: str) -> str:
    with open(os.path.join(_REPO_ROOT, *parts)) as f:
        return f.read()


# ---------------------------------------------------------------------------
# CORS_ORIGINS is genuinely settable via env var (the old .env.example
# comment claimed otherwise)
# ---------------------------------------------------------------------------

def test_cors_origins_settable_via_env_var(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", '["https://app.example.com"]')
    s = Settings()
    assert s.cors_origins == ["https://app.example.com"]


def test_env_example_documents_cors_origins_correctly():
    content = _read("backend", ".env.example")
    assert "CORS_ORIGINS=" in content
    # Regression guard against the old wrong claim reappearing.
    assert "NOT supported" not in content


# ---------------------------------------------------------------------------
# Backend Dockerfile — graceful shutdown, non-root, no unnecessary compiler,
# healthcheck
# ---------------------------------------------------------------------------

def test_backend_dockerfile_uses_exec_for_graceful_shutdown():
    """Without `exec`, `sh -c "cmd1 && cmd2"` as PID 1 does not forward
    SIGTERM to cmd2 — confirmed empirically during the audit (a plain sh -c
    chain left the child process running after SIGTERM to the parent
    shell). docker stop / pod termination would hang for the full grace
    period and then SIGKILL uvicorn, skipping the app's shutdown lifespan
    and dropping in-flight requests instead of finishing them."""
    dockerfile = _read("backend", "Dockerfile")
    assert "exec uvicorn" in dockerfile


def test_backend_dockerfile_runs_as_non_root():
    dockerfile = _read("backend", "Dockerfile")
    assert "USER appuser" in dockerfile or "USER " in dockerfile.split("CMD")[0]


def test_backend_dockerfile_does_not_install_unnecessary_compiler():
    """psycopg2-binary (pinned in requirements.txt) ships a prebuilt wheel —
    no C extension is compiled at install time, so gcc in the final image
    is pure attack-surface/size cost with no functional benefit."""
    instruction_lines = [l for l in _read("backend", "Dockerfile").splitlines() if not l.strip().startswith("#")]
    assert not any("gcc" in l for l in instruction_lines)


def test_backend_dockerfile_has_healthcheck():
    instruction_lines = [l for l in _read("backend", "Dockerfile").splitlines() if not l.strip().startswith("#")]
    instructions = "\n".join(instruction_lines)
    assert "HEALTHCHECK" in instructions
    assert "/api/health" in instructions
    # Liveness must never depend on the database — the actual HEALTHCHECK
    # instruction must point at /api/health, never /api/health/ready.
    healthcheck_line = next(l for l in instruction_lines if l.startswith("HEALTHCHECK") or "CMD curl" in l)
    assert "/api/health/ready" not in healthcheck_line


# ---------------------------------------------------------------------------
# .dockerignore — secrets/dev artifacts never enter the build context
# ---------------------------------------------------------------------------

def test_backend_dockerignore_excludes_env_files():
    content = _read("backend", ".dockerignore")
    assert ".env" in content


def test_frontend_dockerignore_excludes_env_files():
    content = _read("frontend", ".dockerignore")
    assert ".env" in content
    assert "node_modules" in content


# ---------------------------------------------------------------------------
# Production docker-compose.yml — the ENVIRONMENT=production finding, secret
# passthrough, no publicly-exposed PostgreSQL port, restart policies
# ---------------------------------------------------------------------------

def _load_compose(filename: str) -> dict:
    return yaml.safe_load(_read(filename))


def test_prod_compose_sets_environment_production():
    """Without this, app/main.py's insecure-default-secret rejection guard
    (which only raises when environment == 'production') silently never
    fires for a deployment using this file — it would boot successfully on
    the documented-insecure JWT_SECRET/AI_KEY_ENCRYPTION_SECRET defaults
    with no warning at all if the operator forgot to override them."""
    compose = _load_compose("docker-compose.yml")
    backend_env = compose["services"]["backend"]["environment"]
    assert any(e.startswith("ENVIRONMENT=production") for e in backend_env)


def test_prod_compose_passes_through_ai_key_encryption_secret():
    compose = _load_compose("docker-compose.yml")
    backend_env = compose["services"]["backend"]["environment"]
    assert any(e.startswith("AI_KEY_ENCRYPTION_SECRET=") for e in backend_env)


def test_prod_compose_does_not_publish_postgres_port():
    """backend reaches postgres over the internal compose network at the
    `postgres` service name — no host port is needed, and publishing 5432
    on a host with any public network interface would expose PostgreSQL to
    the internet, protected only by POSTGRES_PASSWORD."""
    compose = _load_compose("docker-compose.yml")
    postgres_service = compose["services"]["postgres"]
    assert "ports" not in postgres_service or not postgres_service["ports"]


def test_prod_compose_has_restart_policies():
    compose = _load_compose("docker-compose.yml")
    for name, service in compose["services"].items():
        assert service.get("restart") == "unless-stopped", f"{name} has no restart policy"


def test_prod_compose_backend_has_healthcheck_and_frontend_waits_for_it():
    compose = _load_compose("docker-compose.yml")
    assert "healthcheck" in compose["services"]["backend"]
    frontend_depends = compose["services"]["frontend"]["depends_on"]
    assert frontend_depends.get("backend", {}).get("condition") == "service_healthy"


def test_dev_compose_uses_exec_for_graceful_shutdown_too():
    content = _read("docker-compose.dev.yml")
    assert "exec uvicorn" in content


def test_no_compose_file_hardcodes_a_real_looking_secret():
    """Every credential in both compose files must come from an env var
    substitution (${VAR:-default}) — never a bare literal value that looks
    like a real secret rather than a documented placeholder."""
    for filename in ("docker-compose.yml", "docker-compose.dev.yml"):
        compose = _load_compose(filename)
        for service in compose["services"].values():
            for entry in service.get("environment", []):
                if isinstance(entry, str) and "=" in entry:
                    key, _, value = entry.partition("=")
                    if any(s in key.upper() for s in ("SECRET", "PASSWORD", "API_KEY", "TOKEN")):
                        assert value.startswith("${"), f"{filename}: {key} is not env-substituted: {value!r}"


# ---------------------------------------------------------------------------
# nginx.conf — baseline security headers
# ---------------------------------------------------------------------------

def test_nginx_conf_has_baseline_security_headers():
    content = _read("frontend", "nginx.conf")
    assert "X-Content-Type-Options" in content
    assert "X-Frame-Options" in content
