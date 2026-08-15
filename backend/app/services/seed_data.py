"""Generates a realistic sample dataset so the app has something to show on
first run. In production you'd remove the log-seeding call and rely purely
on real uploads — the knowledge-base seed is reasonable to keep either way,
since it just gives similarity search something to match against initially.
"""
import random
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.models import LogEntry, KnowledgeBaseEntry, User, Organization
from app.config import settings
from app.security import hash_password


def seed_default_organization(db: Session) -> Organization:
    """
    Creates the single default organization every bootstrapped/migrated user
    belongs to until real multi-tenant org management (Phase 4) lets people
    create/join others. Idempotent — returns the existing row if already seeded.
    """
    org = db.query(Organization).filter(Organization.slug == settings.default_organization_slug).first()
    if org:
        return org
    org = Organization(
        slug=settings.default_organization_slug,
        name=settings.default_organization_name,
        ai_settings={
            "allow_external_ai": None,     # None = defer to app-wide default
            "allowed_providers": None,     # None = no restriction
            "consent_given_at": None,
            "consent_given_by": None,
        },
    )
    db.add(org)
    db.commit()
    db.refresh(org)
    return org


def seed_admin_user(db: Session, organization_id: str) -> None:
    """
    Creates exactly one real, database-backed admin account the first time
    the app boots with an empty users table — otherwise there'd be no way
    to log in at all on a fresh install. From that point on it's a normal
    hashed-password row in `users`, indistinguishable from a self-registered
    account, and anyone else can register their own account via
    POST /api/auth/register.
    """
    if db.query(User).first() is not None:
        return
    db.add(User(
        organization_id=organization_id,
        username=settings.initial_admin_username,
        email=f"{settings.initial_admin_username}@logguardian.local",
        password_hash=hash_password(settings.initial_admin_password),
        display_name=settings.initial_admin_username.capitalize(),
        role="admin",
    ))
    db.commit()


SERVICES = [
    "auth-service", "payment-gateway", "order-service", "inventory-service",
    "notification-service", "api-gateway", "search-service", "billing-service",
]

ERROR_TEMPLATES = [
    ("FATAL", "OutOfMemoryError: Java heap space exceeded during batch processing", "JVM Runtime"),
    ("CRITICAL", "Connection refused: database-primary:5432 unreachable after 3 retries", "Database Pool"),
    ("ERROR", "NullPointerException at OrderProcessor.calculateTotal(OrderProcessor.java:142)", "Order Processing"),
    ("ERROR", "SQLException: Deadlock found when trying to get lock on transaction", "Database Layer"),
    ("CRITICAL", "TimeoutException: upstream request exceeded 30000ms threshold", "Service Mesh"),
    ("ERROR", "AuthenticationFailedException: invalid JWT signature for token", "Auth Middleware"),
    ("WARNING", "High memory usage detected: 87% of allocated heap in use", "Resource Monitor"),
    ("ERROR", "ConnectionResetError: peer closed connection unexpectedly", "Network Layer"),
    ("FATAL", "StackOverflowError: recursive call depth exceeded in RecommendationEngine", "ML Engine"),
    ("WARNING", "Retry threshold approaching for downstream call to inventory-service", "Circuit Breaker"),
    ("INFO", "Health check passed for all downstream dependencies", "Health Monitor"),
    ("INFO", "Request processed successfully in 42ms", "Request Handler"),
]

DAY = timedelta(days=1)


def seed_logs(db: Session, organization_id: str, count: int = 800) -> None:
    """Only seeds if the log table is empty, so re-running main.py doesn't duplicate data."""
    if db.query(LogEntry).first() is not None:
        return

    now = datetime.utcnow()
    for _ in range(count):
        recent = random.random() < 0.4
        offset = timedelta(seconds=random.randint(0, int(DAY.total_seconds()))) if recent \
            else timedelta(seconds=random.randint(0, int((90 * DAY).total_seconds())))
        level, message, module = random.choice(ERROR_TEMPLATES)
        service = random.choice(SERVICES)
        ts = now - offset
        db.add(LogEntry(
            organization_id=organization_id,
            timestamp=ts,
            level=level,
            service=service,
            module=module,
            message=message,
            raw=f"{ts.isoformat()}Z [{level}] {service}: {message}",
        ))
    db.commit()


def seed_knowledge_base(db: Session, organization_id: str) -> None:
    if db.query(KnowledgeBaseEntry).first() is not None:
        return

    now = datetime.utcnow()
    entries = [
        dict(title="OutOfMemoryError", service="search-service", severity="FATAL",
             root_cause="An unbounded query result cache grew unchecked during a traffic spike, exhausting the JVM heap.",
             fix="Added a bounded LRU cache with a 30-minute TTL and capped entry count.",
             recovery_steps=["Restarted affected pods", "Rolled out bounded cache config", "Monitored heap for 2 hours"],
             eta="35 min", confidence=91, days_ago=21, tags=["memory", "cache", "search"]),
        dict(title="Connection refused", service="billing-service", severity="CRITICAL",
             root_cause="Database connection pool was exhausted after a batch billing job opened connections without releasing them.",
             fix="Added connection pool limits and ensured try-with-resources in the batch job.",
             recovery_steps=["Killed the runaway batch job", "Restarted the connection pool", "Reprocessed the billing batch"],
             eta="18 min", confidence=88, days_ago=35, tags=["database", "billing", "connection-pool"]),
        dict(title="AuthenticationFailedException", service="auth-service", severity="ERROR",
             root_cause="A key rotation was only partially propagated, leaving two auth nodes verifying against a stale public key.",
             fix="Forced re-sync of the key rotation across all auth nodes.",
             recovery_steps=["Identified lagging nodes", "Forced key rotation propagation", "Verified signature checks recovered"],
             eta="12 min", confidence=94, days_ago=52, tags=["auth", "jwt", "key-rotation"]),
        dict(title="SQLException", service="order-service", severity="ERROR",
             root_cause="Two order-update paths acquired row locks in opposite order under high concurrency, causing repeated deadlocks.",
             fix="Standardized lock acquisition order and added a retry-on-deadlock handler.",
             recovery_steps=["Killed hung transactions", "Deployed retry handler", "Confirmed deadlock rate dropped to zero"],
             eta="26 min", confidence=85, days_ago=74, tags=["database", "deadlock", "orders"]),
        dict(title="TimeoutException", service="inventory-service", severity="CRITICAL",
             root_cause="A downstream pricing dependency slowed under load, and the lack of a circuit breaker let failures cascade upstream.",
             fix="Added a circuit breaker with an 8s timeout and 50% error threshold.",
             recovery_steps=["Scaled the downstream pricing service", "Deployed circuit breaker config", "Watched p99 latency recover"],
             eta="31 min", confidence=89, days_ago=98, tags=["timeout", "circuit-breaker", "inventory"]),
    ]

    for e in entries:
        db.add(KnowledgeBaseEntry(
            organization_id=organization_id,
            title=e["title"], service=e["service"], severity=e["severity"],
            root_cause=e["root_cause"], fix=e["fix"],
            recovery_steps=e["recovery_steps"],
            eta=e["eta"], confidence=e["confidence"],
            tags=e["tags"],
            resolved_at=now - timedelta(days=e["days_ago"]),
        ))
    db.commit()
