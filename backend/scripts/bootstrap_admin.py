"""Create the first production administrator explicitly.

Usage (from backend/): ENVIRONMENT=production ADMIN_BOOTSTRAP_PASSWORD='...' \
  python scripts/bootstrap_admin.py
The password is never accepted as a command-line argument or printed.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.models import Organization, User  # noqa: E402
from app.security import hash_password, validate_password_strength  # noqa: E402


def main() -> int:
    if settings.environment.lower() != "production":
        print("Refusing admin bootstrap outside production.", file=sys.stderr)
        return 2
    password = os.environ.get("ADMIN_BOOTSTRAP_PASSWORD", "")
    error = validate_password_strength(password)
    if error or len(password) < 12:
        print("ADMIN_BOOTSTRAP_PASSWORD must be at least 12 characters and meet the password policy.", file=sys.stderr)
        return 2
    if password.lower() in {"changeme123", "admin", "password", "password123"}:
        print("Known default passwords are prohibited.", file=sys.stderr)
        return 2
    db = SessionLocal()
    try:
        if db.query(User).first() is not None:
            print("Bootstrap refused: users already exist.", file=sys.stderr)
            return 3
        org = db.query(Organization).filter(Organization.slug == settings.default_organization_slug).first()
        if org is None:
            org = Organization(slug=settings.default_organization_slug, name=settings.default_organization_name)
            db.add(org)
            db.flush()
        username = settings.initial_admin_username
        db.add(User(organization_id=org.id, username=username,
                    email=f"{username}@logguardian.local", password_hash=hash_password(password),
                    display_name=username, role="admin"))
        db.commit()
        print("Initial administrator created. No credential material was logged.")
        return 0
    except Exception:
        db.rollback()
        print("Administrator bootstrap failed; inspect server logs without exposing secrets.", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
