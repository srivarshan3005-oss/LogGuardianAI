"""
Infrastructure connection management. Reuses the existing Fernet-based
`app.services.encryption` (the same module user_ai_settings.py uses for
BYOK provider keys) — no second encryption implementation. Connections are
always organization-scoped and read-only by construction: nothing in this
module, or in any collector it dispatches to, ever calls a write/mutate
operation against Docker, Kubernetes, or a CI/CD provider.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session

from app.models import InfrastructureConnection
from app.services.encryption import decrypt_secret, encrypt_secret

CONNECTION_TYPES = ("docker", "kubernetes", "github_actions", "gitlab_ci", "jenkins")

STATUS_CONNECTED = "connected"
STATUS_UNAVAILABLE = "unavailable"
STATUS_INVALID = "invalid"
STATUS_DISABLED = "disabled"


class InvalidConnectionConfig(Exception):
    """Raised when a connection's type or configuration is malformed."""


def _validate_type(connection_type: str) -> None:
    if connection_type not in CONNECTION_TYPES:
        raise InvalidConnectionConfig(
            f"Unsupported connection_type '{connection_type}'. Must be one of {CONNECTION_TYPES}."
        )


def create_connection(
    db: Session, *, organization_id: str, created_by_user_id: str, name: str,
    connection_type: str, config: dict | None = None, secret: str | None = None,
) -> InfrastructureConnection:
    _validate_type(connection_type)
    conn = InfrastructureConnection(
        organization_id=organization_id,
        name=name.strip(),
        connection_type=connection_type,
        config=config or {},
        encrypted_secret=encrypt_secret(secret) if secret else None,
        status=STATUS_UNAVAILABLE,
        status_detail="Not yet tested.",
        enabled=True,
        created_by_user_id=created_by_user_id,
    )
    db.add(conn)
    db.commit()
    db.refresh(conn)
    return conn


def update_connection(
    db: Session, conn: InfrastructureConnection, *, name: str | None = None,
    config: dict | None = None, secret: str | None = None, enabled: bool | None = None,
) -> InfrastructureConnection:
    if name is not None:
        conn.name = name.strip()
    if config is not None:
        conn.config = config
    if secret is not None:
        # Empty string explicitly clears the stored secret; a non-empty
        # string replaces it. `None` (the default/unset case) leaves it alone.
        conn.encrypted_secret = encrypt_secret(secret) if secret else None
    if enabled is not None:
        conn.enabled = enabled
        if not enabled:
            conn.status = STATUS_DISABLED
            conn.status_detail = "Connection disabled by an organization admin."
    conn.updated_at = datetime.utcnow()
    db.add(conn)
    db.commit()
    db.refresh(conn)
    return conn


def delete_connection(db: Session, conn: InfrastructureConnection) -> None:
    db.delete(conn)
    db.commit()


def list_connections(db: Session, organization_id: str) -> list[InfrastructureConnection]:
    return (
        db.query(InfrastructureConnection)
        .filter(InfrastructureConnection.organization_id == organization_id)
        .order_by(InfrastructureConnection.created_at.desc())
        .all()
    )


def get_connection_or_none(db: Session, connection_id: str, organization_id: str) -> InfrastructureConnection | None:
    """Filters by organization_id in the query itself (not a post-hoc check)
    so a connection belonging to another org is indistinguishable from one
    that doesn't exist — callers should 404, not 403, on None."""
    return (
        db.query(InfrastructureConnection)
        .filter(
            InfrastructureConnection.id == connection_id,
            InfrastructureConnection.organization_id == organization_id,
        )
        .first()
    )


def get_secret(conn: InfrastructureConnection) -> str | None:
    """Decrypts a connection's stored secret for internal use by a
    collector. Never call this from a route handler that serializes the
    result back to the client."""
    if not conn.encrypted_secret:
        return None
    return decrypt_secret(conn.encrypted_secret)


def mask_connection(conn: InfrastructureConnection) -> dict:
    """API-safe representation: config is passed through as-is (it is
    documented as non-secret by convention — collectors must never put
    tokens/passwords there, only in `secret`), but the encrypted secret
    itself is never included, only whether one is configured."""
    return {
        "id": conn.id,
        "organization_id": conn.organization_id,
        "name": conn.name,
        "connection_type": conn.connection_type,
        "config": conn.config or {},
        "secret_configured": bool(conn.encrypted_secret),
        "status": conn.status,
        "status_detail": conn.status_detail,
        "enabled": conn.enabled,
        "last_checked_at": conn.last_checked_at.isoformat() if conn.last_checked_at else None,
        "consecutive_failures": conn.consecutive_failures,
        "last_success_at": conn.last_success_at.isoformat() if conn.last_success_at else None,
        "last_failure_at": conn.last_failure_at.isoformat() if conn.last_failure_at else None,
        "created_at": conn.created_at.isoformat() if conn.created_at else None,
        "updated_at": conn.updated_at.isoformat() if conn.updated_at else None,
    }


async def test_connection(db: Session, conn: InfrastructureConnection) -> dict:
    """Dispatches to the right collector's `check()` coroutine, persists
    the resulting status/detail/last_checked_at, and returns the same
    result to the caller. Never raises for a reachability failure — an
    unreachable source is a normal, expected `unavailable` result, not an
    error; this only raises for a genuinely unsupported connection_type,
    which should be impossible given _validate_type at creation time."""
    from app.services.infrastructure import cicd_collector, docker_collector, kubernetes_collector

    if not conn.enabled:
        result = {"status": STATUS_DISABLED, "detail": "Connection is disabled."}
    elif conn.connection_type == "docker":
        result = await docker_collector.check_connection(conn)
    elif conn.connection_type == "kubernetes":
        result = await kubernetes_collector.check_connection(conn)
    elif conn.connection_type in ("github_actions", "gitlab_ci", "jenkins"):
        result = await cicd_collector.check_connection(conn)
    else:
        raise InvalidConnectionConfig(f"Unsupported connection_type '{conn.connection_type}'.")

    conn.status = result["status"]
    conn.status_detail = result.get("detail")
    conn.last_checked_at = datetime.utcnow()
    db.add(conn)
    db.commit()
    db.refresh(conn)
    return result
