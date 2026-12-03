"""Tiny SDK utilities for validating declarative plugin manifests."""
from pathlib import Path
import json
from app.plugins import validate_manifest

def load_manifest(path: str | Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    errors = validate_manifest(data)
    if errors:
        raise ValueError("Invalid plugin manifest: " + "; ".join(errors))
    return data
