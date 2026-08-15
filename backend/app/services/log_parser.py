"""
Parses raw, semi-structured log text into normalized entries.
Handles common formats like:
  2026-07-26T02:14:31Z [ERROR] payment-gateway: SQLException: Deadlock found ...
  2026-07-26 02:14:31 CRITICAL order-service - Connection refused: database-primary:5432

Also supports structured JSON logs (see parse_json_log_text below).
"""
import json
import re
from datetime import datetime, timedelta

LEVEL_RE = re.compile(r"\b(FATAL|CRITICAL|ERROR|WARNING|WARN|INFO)\b", re.IGNORECASE)
SERVICE_RE = re.compile(r"([a-z0-9\-]+-(service|gateway))", re.IGNORECASE)
ISO_TS_RE = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}")

VALID_LEVELS = {"FATAL", "CRITICAL", "ERROR", "WARNING", "INFO"}


def _parse_timestamp(line: str, fallback: datetime) -> datetime:
    match = ISO_TS_RE.search(line)
    if not match:
        return fallback
    raw = match.group(0).replace(" ", "T").rstrip("Z")
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return fallback


def parse_log_text(text: str) -> list[dict]:
    """Returns a list of dicts ready to be inserted as LogEntry rows."""
    lines = [l for l in text.splitlines() if l.strip()]
    now = datetime.utcnow()
    entries = []

    for i, line in enumerate(lines):
        level_match = LEVEL_RE.search(line)
        level = level_match.group(1).upper() if level_match else "INFO"
        if level == "WARN":
            level = "WARNING"

        service_match = SERVICE_RE.search(line)
        service = service_match.group(1) if service_match else "unknown-service"

        # Fall back to "i minutes ago" spacing if no timestamp is present in the line,
        # so entries still sort sensibly.
        fallback_ts = now - timedelta(minutes=(len(lines) - i))
        timestamp = _parse_timestamp(line, fallback_ts)

        # Everything after the level tag (or the whole line) becomes the message.
        message = line
        if level_match:
            message = line[level_match.end():].lstrip(" :]-").strip() or line

        entries.append({
            "timestamp": timestamp,
            "level": level,
            "service": service,
            "module": "Uploaded log",
            "message": message[:500],
            "raw": line[:1000],
        })

    return entries


def _coerce_json_entry(obj: dict, index: int, total: int, now: datetime) -> dict:
    """Maps a single structured log object (flexible key names) to our row shape."""
    level = str(obj.get("level") or obj.get("severity") or "INFO").upper()
    if level == "WARN":
        level = "WARNING"
    if level not in VALID_LEVELS:
        level = "INFO"

    service = obj.get("service") or obj.get("service_name") or obj.get("component") or "unknown-service"
    message = str(obj.get("message") or obj.get("msg") or obj.get("text") or "")
    module = obj.get("module") or obj.get("logger") or "Uploaded log (JSON)"

    ts_raw = obj.get("timestamp") or obj.get("time") or obj.get("ts")
    fallback_ts = now - timedelta(minutes=(total - index))
    timestamp = fallback_ts
    if ts_raw:
        try:
            timestamp = datetime.fromisoformat(str(ts_raw).replace("Z", ""))
        except ValueError:
            timestamp = fallback_ts

    raw = json.dumps(obj)[:1000]
    return {
        "timestamp": timestamp,
        "level": level,
        "service": str(service),
        "module": str(module),
        "message": message[:500] or raw[:500],
        "raw": raw,
    }


def parse_json_log_text(text: str) -> list[dict]:
    """
    Supports two shapes:
      1. A JSON array of log objects: [{"level": "ERROR", "service": "...", "message": "..."}]
      2. JSON-lines: one JSON object per line.
    Recognized keys (all optional, with sensible fallbacks): level/severity,
    service/service_name/component, message/msg/text, module/logger, timestamp/time/ts.
    """
    now = datetime.utcnow()
    text = text.strip()
    if not text:
        return []

    objects: list[dict] = []
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                objects = [o for o in parsed if isinstance(o, dict)]
        except json.JSONDecodeError:
            objects = []
    else:
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    objects.append(obj)
            except json.JSONDecodeError:
                continue

    total = len(objects)
    return [_coerce_json_entry(obj, i, total, now) for i, obj in enumerate(objects)]
