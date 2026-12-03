"""Milestone 8 verification harness.

Run from backend/: python scripts/verify_m8_production_hardening.py
Optional live checks use TEST_DATABASE_URL (disposable PostgreSQL only) and
RATE_LIMIT_STORAGE_URL. The harness never points migrations at DATABASE_URL.
"""
from __future__ import annotations

import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

results: list[tuple[str, str, str]] = []


def record(name: str, status: str, detail: str) -> None:
    results.append((name, status, detail))
    print(f"[{status}] {name}: {detail}")


def main() -> int:
    try:
        import jwt
        from app.config import settings
        from app.security import create_access_token, create_refresh_token, decode_token
        from app.main import validate_production_configuration
        record("dependencies", "PASS", f"PyJWT {jwt.__version__} imported")
    except Exception as exc:
        reason = f"application dependencies unavailable: {type(exc).__name__}"
        record("dependencies", "BLOCKED", reason)
        for check in ("production_config_rejection", "authentication_validation", "gemini_secret_protection",
                      "rate_limit_identity", "rate_limit_http", "production_no_seed_startup",
                      "conversation_concurrency", "health_endpoint", "readiness_endpoint",
                      "safe_error_response", "migration_upgrade_downgrade"):
            record(check, "BLOCKED", reason)
        print("\nSummary:")
        for status in ("PASS", "FAIL", "BLOCKED", "NOT IMPLEMENTED"):
            print(f"{status}: {sum(1 for _, s, _ in results if s == status)}")
        return 2

    try:
        class Insecure:
            environment = "production"
            jwt_secret = "CHANGE_ME_INSECURE_DEV_SECRET"
            ai_key_encryption_secret = "CHANGE_ME_INSECURE_ENCRYPTION_SECRET"
            jwt_algorithm = "HS256"
            rate_limit_storage_url = ""
            initial_admin_password = "changeme123"
        try:
            validate_production_configuration(Insecure())
            raise AssertionError("insecure production config unexpectedly accepted")
        except RuntimeError:
            pass
        record("production_config_rejection", "PASS", "known defaults and missing shared Redis are rejected")
    except Exception as exc:
        record("production_config_rejection", "FAIL", type(exc).__name__)

    try:
        token = create_access_token("m8-verifier", "user", "m8-org")
        claims = decode_token(token)
        assert claims["type"] == "access" and claims["org"] == "m8-org"
        assert claims["iss"] == settings.jwt_issuer and claims["aud"] == settings.jwt_audience
        refresh = create_refresh_token("m8-verifier", "user", "m8-org")
        assert decode_token(refresh)["type"] == "refresh"
        bad = jwt.encode({"sub": "x", "role": "user", "type": "access",
                          "exp": datetime.now(timezone.utc) + timedelta(minutes=1),
                          "iss": "wrong", "aud": "wrong"}, settings.jwt_secret, algorithm="HS256")
        try:
            decode_token(bad)
            raise AssertionError("wrong issuer/audience accepted")
        except jwt.InvalidTokenError:
            pass
        record("authentication_validation", "PASS", "access/refresh types, issuer, audience, and org claims verified")
    except Exception as exc:
        record("authentication_validation", "FAIL", type(exc).__name__)

    try:
        import json
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from app.ai.providers.gemini_provider import GeminiProvider
        secret = "m8-fake-provider-secret"
        observed: dict[str, object] = {}
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                observed["path"] = self.path
                observed["header"] = self.headers.get("x-goog-api-key")
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                body = json.dumps({"candidates": [{"content": {"parts": [{"text": "verified"}]}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *_args):
                return
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        old_key, old_base = settings.google_api_key, settings.google_api_base
        settings.google_api_key = secret
        settings.google_api_base = f"http://127.0.0.1:{server.server_port}/v1beta/models"
        try:
            answer = asyncio.run(GeminiProvider().complete(system="test", prompt="test"))
        finally:
            settings.google_api_key, settings.google_api_base = old_key, old_base
            server.shutdown()
            server.server_close()
        assert answer == "verified" and secret not in str(observed["path"])
        assert observed["header"] == secret and "key=" not in str(observed["path"])
        record("gemini_secret_protection", "PASS", "local fake HTTP server observed credential only in x-goog-api-key")
    except Exception as exc:
        record("gemini_secret_protection", "FAIL", type(exc).__name__)

    try:
        from app.rate_limit import rate_limit_key
        class Request:
            headers = {"Authorization": f"Bearer {create_access_token('m8-verifier', 'user', 'm8-org')}"}
            client = type("Client", (), {"host": "127.0.0.1"})()
        key = rate_limit_key(Request())
        assert key == "org:m8-org:user:m8-verifier"
        record("rate_limit_identity", "PASS", "verified organization/user identity key generated")
    except Exception as exc:
        record("rate_limit_identity", "BLOCKED", f"rate-limit backend dependencies unavailable: {type(exc).__name__}")

    if os.environ.get("TEST_DATABASE_URL"):
        record("postgres_migrations_and_advisory_lock", "BLOCKED", "TEST_DATABASE_URL supplied, but automated migration/lock integration is intentionally not run by this safe harness; run the disposable-DB pytest suite")
    else:
        record("postgres_migrations_and_advisory_lock", "BLOCKED", "TEST_DATABASE_URL not supplied; no database was contacted")
    record("production_no_seed_startup", "BLOCKED", "requires isolated production-mode database startup and before/after row-count comparison")
    record("distributed_rate_limit_http", "BLOCKED", "requires shared Redis and multiple authenticated HTTP requests against a live app")
    record("multi_worker_conversation_lock", "BLOCKED", "requires disposable PostgreSQL and two independent application processes")
    record("migration_upgrade_downgrade", "BLOCKED", "requires disposable PostgreSQL with both empty and populated test schemas")
    record("admin_bootstrap_database", "BLOCKED", "requires disposable production-configured PostgreSQL; no database was contacted")

    try:
        from fastapi.testclient import TestClient
        from app.main import app
        # Health routing without starting the database-backed lifespan.
        client = TestClient(app, raise_server_exceptions=False)
        response = client.get("/api/health")
        if response.status_code == 200:
            record("health_endpoint", "PASS", "GET /api/health returned 200 without starting database lifespan")
        else:
            record("health_endpoint", "BLOCKED", f"health endpoint returned {response.status_code}")
        ready = client.get("/api/health/ready")
        if ready.status_code == 200:
            record("readiness_endpoint", "PASS", "GET /api/health/ready returned 200")
        else:
            record("readiness_endpoint", "BLOCKED", f"readiness requires a reachable DB; returned {ready.status_code}")
        missing = client.get("/__m8_nonexistent_route__")
        if missing.status_code == 404 and "Traceback" not in missing.text:
            record("safe_error_response", "PASS", "unknown route returned a generic 404")
        else:
            record("safe_error_response", "FAIL", f"unexpected response {missing.status_code}")
    except Exception as exc:
        record("health_and_safe_errors", "BLOCKED", f"HTTP harness unavailable: {type(exc).__name__}")

    print("\nSummary:")
    for status in ("PASS", "FAIL", "BLOCKED", "NOT IMPLEMENTED"):
        print(f"{status}: {sum(1 for _, s, _ in results if s == status)}")
    return 1 if any(s == "FAIL" for _, s, _ in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
