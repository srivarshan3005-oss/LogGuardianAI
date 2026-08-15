"""
Shared pytest fixtures. Uses a dedicated `logguardian_test` PostgreSQL
database (never the dev/demo database) so tests never touch real data.
The DATABASE_URL env var must be set BEFORE any `app.*` module is imported,
since app.config.settings is instantiated once at import time — hence this
override happens at the very top of conftest.py, ahead of every other import.
"""
import os

os.environ["DATABASE_URL"] = "postgresql+psycopg2://postgres:logguardian_dev@localhost:5432/logguardian_test"
os.environ["RATE_LIMIT_LOGIN"] = "10/minute"
os.environ["RATE_LIMIT_REGISTER"] = "5/minute"
os.environ["WORKFLOW_SCHEDULER_ENABLED"] = "false"
os.environ["INFRASTRUCTURE_SYNC_ENABLED"] = "false"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.database import Base  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Organization  # noqa: E402

TEST_DATABASE_URL = os.environ["DATABASE_URL"]
engine = create_engine(TEST_DATABASE_URL)
TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture(scope="session", autouse=True)
def _setup_schema():
    """Fresh schema for the whole test session (tests manage their own row-level isolation)."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="session")
def client():
    """
    Session-scoped so the app's lifespan (which seeds ~800 demo log rows)
    runs exactly once for the whole test run, not once per test — get_db is
    NOT overridden, so route handlers use the real get_db() dependency
    against the test database (via DATABASE_URL set above), exactly like
    production request handling.
    """
    from app.rate_limit import limiter
    limiter.reset()
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def db_session():
    session = TestSessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def test_org(db_session):
    org = db_session.query(Organization).filter(Organization.slug == "test-org").first()
    if not org:
        org = Organization(slug="test-org", name="Test Org")
        db_session.add(org)
        db_session.commit()
        db_session.refresh(org)
    return org


@pytest.fixture()
def auth_headers(client, test_org):
    """Registers a fresh user and returns ready-to-use auth headers.
    Resets the rate limiter first — rate-limiting tests intentionally
    exhaust it, and this fixture is used by many unrelated tests that need
    a clean quota regardless of test execution order."""
    from app.rate_limit import limiter
    limiter.reset()

    import uuid
    username = f"testuser{uuid.uuid4().hex[:8]}"
    resp = client.post("/api/auth/register", json={
        "username": username, "email": f"{username}@example.com", "password": "TestPass123",
    })
    assert resp.status_code == 201, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, username


@pytest.fixture()
def admin_headers(client):
    """Logs in as the app's real seeded admin account (created once at
    startup by seed_admin_user — see app/services/seed_data.py) rather than
    minting a fake token, so admin-gated tests exercise the same login path
    as everything else. Same organization as auth_headers' users (both land
    in the default org), which is what lets audit-log tests assert an admin
    can see a regular user's events."""
    from app.rate_limit import limiter
    limiter.reset()
    from app.config import settings

    resp = client.post("/api/auth/login", data={
        "username": settings.initial_admin_username,
        "password": settings.initial_admin_password,
    })
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, settings.initial_admin_username
