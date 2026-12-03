
"""
Shared pytest fixtures.

Uses a dedicated logguardian_test PostgreSQL database so tests never
touch the development/demo database.

The DATABASE_URL environment variable must be set before importing
any app modules because app.config.settings is initialized at import time.

Redis credentials are read from the root .env file without displaying
or hardcoding secrets. Windows-hosted tests connect through localhost.
"""

import os
from getpass import getpass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from dotenv import dotenv_values
from sqlalchemy.engine import URL


# ---------------------------------------------------------------------
# PostgreSQL test database configuration
# ---------------------------------------------------------------------

# Ask securely for the actual PostgreSQL password.
# The password is not echoed in the terminal or saved in this file.
_test_password = getpass(
    "Enter PostgreSQL password for logguardian_test: "
)

# Always target the dedicated test database.
os.environ["DATABASE_URL"] = URL.create(
    drivername="postgresql+psycopg2",
    username="postgres",
    password=_test_password,
    host="127.0.0.1",
    port=5432,
    database="logguardian_test",
).render_as_string(hide_password=False)


# ---------------------------------------------------------------------
# Redis test connection configuration
# ---------------------------------------------------------------------

# Read the existing Redis URL from the project root .env.
# Do not print, expose, or hardcode the Redis password.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
env_values = dotenv_values(PROJECT_ROOT / ".env")

redis_url = env_values.get("RATE_LIMIT_STORAGE_URL")

if not redis_url:
    raise RuntimeError(
        "RATE_LIMIT_STORAGE_URL is missing from the project root .env"
    )

parsed_redis_url = urlsplit(redis_url)

if parsed_redis_url.scheme not in ("redis", "rediss"):
    raise RuntimeError(
        "RATE_LIMIT_STORAGE_URL must use redis:// or rediss://"
    )

if not parsed_redis_url.hostname:
    raise RuntimeError(
        "RATE_LIMIT_STORAGE_URL does not contain a Redis hostname"
    )

# Preserve authentication credentials, scheme, database path,
# query parameters and fragment. Change only the hostname.
userinfo = (
    parsed_redis_url.netloc.rsplit("@", 1)[0] + "@"
    if "@" in parsed_redis_url.netloc
    else ""
)

redis_port = parsed_redis_url.port or 6379

test_redis_url = urlunsplit(
    (
        parsed_redis_url.scheme,
        f"{userinfo}127.0.0.1:{redis_port}",
        parsed_redis_url.path,
        parsed_redis_url.query,
        parsed_redis_url.fragment,
    )
)

# This override applies only to this pytest process.
os.environ["RATE_LIMIT_STORAGE_URL"] = test_redis_url


# ---------------------------------------------------------------------
# Test environment settings
# ---------------------------------------------------------------------

os.environ["ENVIRONMENT"] = "test"
os.environ["RATE_LIMIT_LOGIN"] = "10/minute"
os.environ["RATE_LIMIT_REGISTER"] = "5/minute"
os.environ["WORKFLOW_SCHEDULER_ENABLED"] = "false"
os.environ["INFRASTRUCTURE_SYNC_ENABLED"] = "false"
os.environ["SEED_DEMO_DATA_ON_STARTUP"] = "true"


# ---------------------------------------------------------------------
# Application and pytest imports
# ---------------------------------------------------------------------

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.database import Base  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Organization  # noqa: E402


# ---------------------------------------------------------------------
# Database session configuration
# ---------------------------------------------------------------------

TEST_DATABASE_URL = os.environ["DATABASE_URL"]

engine = create_engine(TEST_DATABASE_URL)

TestSessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


# ---------------------------------------------------------------------
# Shared test fixtures
# ---------------------------------------------------------------------

@pytest.fixture(scope="session", autouse=True)
def _setup_schema():
    """Fresh schema for the dedicated test database."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)

    yield

    Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="session")
def client():
    """Run the application lifespan once for the test session."""
    from app.rate_limit import limiter

    limiter.reset()

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def db_session():
    """Provide a database session for an individual test."""
    session = TestSessionLocal()

    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def test_org(db_session):
    """Get or create the shared test organization."""
    org = (
        db_session.query(Organization)
        .filter(Organization.slug == "test-org")
        .first()
    )

    if not org:
        org = Organization(
            slug="test-org",
            name="Test Org",
        )

        db_session.add(org)
        db_session.commit()
        db_session.refresh(org)

    return org


@pytest.fixture()
def auth_headers(client, test_org):
    """Register a fresh user and return authentication headers."""
    import uuid

    from app.rate_limit import limiter

    limiter.reset()

    username = f"testuser{uuid.uuid4().hex[:8]}"

    response = client.post(
        "/api/auth/register",
        json={
            "username": username,
            "email": f"{username}@example.com",
            "password": "TestPass123",
        },
    )

    assert response.status_code == 201, response.text

    token = response.json()["access_token"]

    return {
        "Authorization": f"Bearer {token}"
    }, username


@pytest.fixture()
def admin_headers(client):
    """Log in using the seeded administrator account."""
    from app.rate_limit import limiter
    from app.config import settings

    limiter.reset()

    response = client.post(
        "/api/auth/login",
        data={
            "username": settings.initial_admin_username,
            "password": settings.initial_admin_password,
        },
    )

    assert response.status_code == 200, response.text

    token = response.json()["access_token"]

    return {
        "Authorization": f"Bearer {token}"
    }, settings.initial_admin_username
