"""Milestone 3 authenticated read-only tools and web search endpoints.

The API exposes a fixed allow-list. It deliberately does not accept SQL,
shell commands, arbitrary function names, or model-authored code.
"""
from __future__ import annotations

import json
import logging
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.ai.governance import consent
from app.ai.governance.redactor import redact
from app.ai.tools.registry import TOOLS, public_catalog
from app.database import get_db
from app.models import AuditLog
from app.config import settings
from app.rate_limit import limiter
from app.security import get_current_user_obj
from app.services.research.search import SearchUnavailable, search_web

logger = logging.getLogger("logguardian.tools")
router = APIRouter(prefix="/api/assistant-tools", tags=["assistant-tools"])

class ToolCall(BaseModel):
    arguments: dict = Field(default_factory=dict)

class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    limit: int = Field(default=5, ge=1, le=10)


def _audit(db: Session, user, action: str, details: dict) -> None:
    # Metadata only. Never persist tool arguments or returned content.
    db.add(AuditLog(organization_id=user.organization_id, actor_user_id=user.id,
                    action=action, entity_type="assistant_tool", details=details))
    db.commit()

@router.get("/catalog")
def catalog(user=Depends(get_current_user_obj)):
    return {"tools": public_catalog(), "execution_mode": "server_read_only",
            "writes_enabled": False, "approval_workflow": "not_implemented"}

@router.post("/{tool_name}/execute")
@limiter.limit(settings.rate_limit_chat)
def execute_tool(request: Request, tool_name: str, payload: ToolCall, db: Session = Depends(get_db),
                 user=Depends(get_current_user_obj)):
    tool = TOOLS.get(tool_name)
    if tool is None:
        raise HTTPException(status_code=404, detail="Tool not found")
    if tool.risk != "read":
        raise HTTPException(status_code=403, detail="Only read-only tools are enabled in this milestone")
    schema = tool.input_schema
    args = payload.arguments
    properties = schema.get("properties", {})
    allowed = set(properties)
    if set(args) - allowed or any(k not in args for k in schema.get("required", [])):
        raise HTTPException(status_code=422, detail="Tool arguments do not match the declared schema")
    for key, value in args.items():
        rule = properties[key]
        expected = rule.get("type")
        if expected == "string":
            valid = isinstance(value, str) and len(value) <= rule.get("maxLength", 10000)
        elif expected == "integer":
            valid = isinstance(value, int) and not isinstance(value, bool)
            if valid and "minimum" in rule:
                valid = value >= rule["minimum"]
            if valid and "maximum" in rule:
                valid = value <= rule["maximum"]
        else:
            valid = False
        if not valid:
            raise HTTPException(status_code=422, detail=f"Invalid value for tool argument: {key}")
    try:
        result = tool.handler(db, user, args)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except Exception:
        logger.exception("assistant read tool failed: %s", tool_name)
        raise HTTPException(status_code=500, detail="Tool execution failed") from None
    _audit(db, user, "assistant.tool.executed", {"tool": tool_name, "risk": "read", "status": "success"})
    return {"tool": tool_name, "status": "success", "result": result}

@router.post("/web-search")
@limiter.limit(settings.rate_limit_chat)
async def web_search(payload: SearchRequest, request: Request, db: Session = Depends(get_db),
                     user=Depends(get_current_user_obj)):
    org = consent.get_org_ai_settings(db, user.organization_id)
    if not consent.resolve_external_ai_allowed(org):
        raise HTTPException(status_code=403, detail="Your organization has disabled external search providers")
    safe_query, redactions = redact(payload.query)
    try:
        result = await search_web(safe_query, limit=min(payload.limit, 10))
    except SearchUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except Exception:
        logger.exception("web search provider request failed")
        raise HTTPException(status_code=502, detail="Search provider request failed") from None
    # Provider results are untrusted. Bound every field before returning them.
    clean = []
    for item in result.get("results", [])[:10]:
        url = str(item.get("url", ""))[:2048]
        if not (url.startswith("https://") or url.startswith("http://")):
            continue
        clean.append({"title": str(item.get("title", ""))[:300], "url": url,
                      "snippet": str(item.get("snippet", ""))[:1200],
                      "published": str(item.get("published") or "")[:80],
                      "domain": str(item.get("domain", ""))[:100]})
    _audit(db, user, "assistant.web_search", {"provider": result.get("provider"),
        "result_count": len(clean), "redactions_applied": redactions, "status": "success"})
    return {"provider": result.get("provider"), "query_redacted": bool(redactions),
            "results": clean, "citation_status": "search_provider_results_not_page_fetched",
            "retrieved_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()}
