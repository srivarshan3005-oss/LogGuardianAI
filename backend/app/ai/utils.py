"""Shared helpers for the ai/ package."""
import json
import re


def extract_json(text: str | None) -> dict | None:
    """Best-effort JSON extraction from a model response that may include
    stray prose or markdown code fences around the JSON object.
    (Migrated unchanged from the original app/services/ai_service.py.)"""
    if not text:
        return None
    cleaned = re.sub(r"```json|```", "", text).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1:
        return None
    try:
        return json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError:
        return None
