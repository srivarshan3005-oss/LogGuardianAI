#!/usr/bin/env python3
"""
One-time setup helper: creates .env files (root, backend/, frontend/) from
their .env.example templates if they don't already exist, and — unlike a
plain `cp .env.example .env` — replaces the insecure placeholder secrets
with freshly generated random ones.

Why this exists: app/main.py's startup lifespan deliberately refuses to
boot with ENVIRONMENT=production while JWT_SECRET or
AI_KEY_ENCRYPTION_SECRET are still set to their documented insecure
defaults (see backend/app/main.py). That's the correct behavior for a
real deployment, but it means the production docker-compose.yml will
fail on `docker-compose up` for anyone who hasn't manually created a
.env with real secrets first. Running this script once removes that
manual step.

Safe to run multiple times: existing .env files are never overwritten.

Usage:
    python3 scripts/generate_env.py
"""
from __future__ import annotations

import secrets
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Placeholders that must never survive into a generated .env.
def generated_values() -> dict[str, str]:
    database_password = secrets.token_urlsafe(32)
    redis_password = secrets.token_urlsafe(32)
    return {
        "CHANGE_ME_INSECURE_DEV_SECRET": secrets.token_hex(32),
        "CHANGE_ME_INSECURE_ENCRYPTION_SECRET": secrets.token_hex(32),
        "REPLACE_WITH_RANDOM_64_CHARACTER_SECRET": secrets.token_hex(32),
        "REPLACE_WITH_DIFFERENT_RANDOM_64_CHARACTER_SECRET": secrets.token_hex(32),
        "REPLACE_WITH_RANDOM_ADMIN_PASSWORD": secrets.token_urlsafe(24),
        "REPLACE_WITH_UNIQUE_DATABASE_PASSWORD": database_password,
        "REPLACE_WITH_UNIQUE_REDIS_PASSWORD": redis_password,
    }

# (example file, target file) pairs to process.
TARGETS = [
    (ROOT / ".env.example", ROOT / ".env"),
    (ROOT / "backend" / ".env.example", ROOT / "backend" / ".env"),
    (ROOT / "frontend" / ".env.example", ROOT / "frontend" / ".env"),
]


def generate_one(example_path: Path, target_path: Path) -> None:
    if not example_path.exists():
        return  # nothing to template from (e.g. frontend has no secrets to rotate)

    if target_path.exists():
        print(f"  skip  {target_path.relative_to(ROOT)} (already exists)")
        return

    contents = example_path.read_text()
    # Reuse the same generated DB/Redis credentials across every occurrence
    # in this .env file (notably REDIS_PASSWORD and RATE_LIMIT_STORAGE_URL).
    for placeholder, value in generated_values().items():
        if placeholder in contents:
            contents = contents.replace(placeholder, value)

    target_path.write_text(contents)
    print(f"  wrote {target_path.relative_to(ROOT)} (with generated secrets)")


def main() -> None:
    print("LogGuardian AI — generating .env files...")
    for example_path, target_path in TARGETS:
        generate_one(example_path, target_path)
    print(
        "\nDone. Review the generated .env files if you want to change ports, "
        "CORS origins, or add AI provider API keys (ANTHROPIC_API_KEY, "
        "OPENAI_API_KEY, GOOGLE_API_KEY) — the app runs fine with none of "
        "those set, using the built-in heuristic analysis engine."
    )


if __name__ == "__main__":
    main()
