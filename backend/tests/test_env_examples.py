"""Shipped .env.example files must load into Settings unchanged (a typo here breaks every fresh install)."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = [ROOT / "backend" / ".env.example", ROOT / ".env.example"]


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: str(p.relative_to(ROOT)))
def test_env_example_loads_into_settings(path, monkeypatch):
    from app.config import Settings
    assert path.exists()
    for line in path.read_text(encoding="utf-8").splitlines():
        assert not line.rstrip().endswith("\\n"), f"literal backslash-n typo: {line}"
    # Isolate from the test process environment so only the example file is under test.
    for key in list(__import__("os").environ):
        if key.isupper() and key.split("_")[0] in {"CODING", "RATE", "JWT", "AI", "INITIAL", "OLLAMA", "DATABASE"}:
            monkeypatch.delenv(key, raising=False)
    s = Settings(_env_file=str(path))
    assert s.coding_execution_timeout_seconds == 120
