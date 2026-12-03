"""Explicit development-only demo dataset initialization. Run from backend/."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import settings  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.services.seed_data import seed_default_organization, seed_admin_user, seed_logs, seed_knowledge_base  # noqa: E402


def main() -> int:
    if settings.environment.lower() not in {"development", "dev", "test", "testing"}:
        print("Refusing to seed sample data outside development/test.", file=sys.stderr)
        return 2
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        org = seed_default_organization(db)
        seed_admin_user(db, org.id)
        seed_logs(db, org.id)
        seed_knowledge_base(db, org.id)
        print("Development demo data initialized.")
        return 0
    finally:
        db.close()

if __name__ == "__main__":
    raise SystemExit(main())
