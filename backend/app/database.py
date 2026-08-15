from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

from app.config import settings

connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
# pool_pre_ping: validates a pooled connection with a lightweight liveness
# check before handing it to a request, so a connection silently dropped by
# the database server (idle timeout, restart, network blip) is transparently
# replaced instead of surfacing as a request-time OperationalError.
# pool_recycle: proactively recycles connections older than 30 minutes so
# stale connections behind load balancers / firewalls with idle timeouts are
# never handed out. Both are no-ops for the SQLite backup path.
pool_kwargs = {} if settings.database_url.startswith("sqlite") else {
    "pool_pre_ping": True,
    "pool_recycle": 1800,
}
engine = create_engine(settings.database_url, connect_args=connect_args, **pool_kwargs)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """FastAPI dependency that yields a DB session and always closes it."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
