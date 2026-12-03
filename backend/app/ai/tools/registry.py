"""Milestone 3 read-only tool registry.

Only fixed server functions are executable. No dynamic imports, shell, SQL from
model output, or arbitrary URL fetching are exposed here.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from sqlalchemy.orm import Session

from app.models import Incident, KnowledgeBaseEntry, LogEntry, Repository

@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    risk: str
    input_schema: dict[str, Any]
    handler: Callable[[Session, Any, dict[str, Any]], Any]


def _bounded_query(args: dict, key: str = "query", maximum: int = 120) -> str:
    value = str(args.get(key, "")).strip()
    if len(value) > maximum:
        raise ValueError(f"{key} is too long")
    return value


def search_incidents(db: Session, user, args: dict) -> list[dict]:
    query = _bounded_query(args)
    limit = min(max(int(args.get("limit", 10)), 1), 25)
    q = db.query(Incident).filter(Incident.organization_id == user.organization_id)
    if query:
        like = f"%{query}%"
        q = q.filter((Incident.title.ilike(like)) | (Incident.service.ilike(like)) | (Incident.sample_raw.ilike(like)))
    rows = q.order_by(Incident.last_seen.desc()).limit(limit).all()
    return [{"id": r.id, "title": r.title, "service": r.service, "severity": r.severity,
             "status": r.status, "count": r.count, "last_seen": r.last_seen.isoformat() if r.last_seen else None}
            for r in rows]


def get_incident(db: Session, user, args: dict) -> dict | None:
    incident_id = _bounded_query(args, "incident_id", 80)
    row = db.query(Incident).filter(Incident.id == incident_id,
                                    Incident.organization_id == user.organization_id).first()
    if row is None:
        return None
    return {"id": row.id, "title": row.title, "service": row.service, "module": row.module,
            "severity": row.severity, "status": row.status, "count": row.count,
            "first_seen": row.first_seen.isoformat() if row.first_seen else None,
            "last_seen": row.last_seen.isoformat() if row.last_seen else None,
            "sample_raw": (row.sample_raw or "")[:4000]}


def search_logs(db: Session, user, args: dict) -> list[dict]:
    query = _bounded_query(args)
    limit = min(max(int(args.get("limit", 10)), 1), 25)
    q = db.query(LogEntry).filter(LogEntry.organization_id == user.organization_id)
    if query:
        like = f"%{query}%"
        q = q.filter((LogEntry.message.ilike(like)) | (LogEntry.service.ilike(like)) | (LogEntry.module.ilike(like)))
    rows = q.order_by(LogEntry.timestamp.desc()).limit(limit).all()
    return [{"id": r.id, "timestamp": r.timestamp.isoformat() if r.timestamp else None,
             "level": r.level, "service": r.service, "module": r.module,
             "message": (r.message or "")[:2000]} for r in rows]


def list_repositories(db: Session, user, args: dict) -> list[dict]:
    limit = min(max(int(args.get("limit", 20)), 1), 50)
    q = db.query(Repository).filter(Repository.organization_id == user.organization_id)
    rows = q.order_by(Repository.id.asc()).limit(limit).all()
    return [{"id": r.id, "name": getattr(r, "name", None),
             "owner": r.owner, "provider": r.provider, "default_branch": r.default_branch}
            for r in rows]


def search_knowledge_base(db: Session, user, args: dict) -> list[dict]:
    query = _bounded_query(args)
    limit = min(max(int(args.get("limit", 10)), 1), 25)
    q = db.query(KnowledgeBaseEntry).filter(KnowledgeBaseEntry.organization_id == user.organization_id)
    if query:
        like = f"%{query}%"
        q = q.filter((KnowledgeBaseEntry.title.ilike(like)) | (KnowledgeBaseEntry.service.ilike(like)) |
                     (KnowledgeBaseEntry.root_cause.ilike(like)) | (KnowledgeBaseEntry.fix.ilike(like)))
    rows = q.order_by(KnowledgeBaseEntry.resolved_at.desc()).limit(limit).all()
    return [{"id": r.id, "title": r.title, "service": r.service, "severity": r.severity,
             "root_cause": (r.root_cause or "")[:2000], "fix": (r.fix or "")[:2000],
             "recovery_steps": (r.recovery_steps or [])[:10]} for r in rows]


def ask_repository(db: Session, user, args: dict) -> dict:
    """Answer from the existing indexed repository intelligence, without model calls.

    The repository is first scoped to the caller's organization. The existing
    repository assistant then supplies bounded context and grounded file citations.
    """
    repository_id = _bounded_query(args, "repository_id", 80)
    question = _bounded_query(args, "question", 300)
    if not question:
        raise ValueError("question is required")
    repo = db.query(Repository).filter(
        Repository.id == repository_id,
        Repository.organization_id == user.organization_id,
    ).first()
    if repo is None:
        return {"found": False, "answer": "Repository not found.", "cited_files": [], "cited_symbols": []}

    # This read-only tool uses the deterministic path. It cannot initiate an
    # external provider request or bypass the normal AI governance pipeline.
    from app.services import repository_assistant
    context = repository_assistant.build_context(db, repository_id, question=question)
    answer = repository_assistant.heuristic_answer(db, repository_id, question, context)
    return {"found": True, "repository": repo.name, **answer}


TOOLS: dict[str, ToolSpec] = {
    "search_incidents": ToolSpec("search_incidents", "Search incidents in the current user's organization.", "read",
        {"type":"object","properties":{"query":{"type":"string","maxLength":120},"limit":{"type":"integer","minimum":1,"maximum":25}},"additionalProperties":False}, search_incidents),
    "get_incident": ToolSpec("get_incident", "Get one incident by ID in the current user's organization.", "read",
        {"type":"object","properties":{"incident_id":{"type":"string","maxLength":80}},"required":["incident_id"],"additionalProperties":False}, get_incident),
    "search_logs": ToolSpec("search_logs", "Search recent logs in the current user's organization.", "read",
        {"type":"object","properties":{"query":{"type":"string","maxLength":120},"limit":{"type":"integer","minimum":1,"maximum":25}},"additionalProperties":False}, search_logs),
    "list_repositories": ToolSpec("list_repositories", "List repositories visible to the current user's organization.", "read",
        {"type":"object","properties":{"limit":{"type":"integer","minimum":1,"maximum":50}},"additionalProperties":False}, list_repositories),
    "search_knowledge_base": ToolSpec("search_knowledge_base", "Search the current organization's knowledge base.", "read",
        {"type":"object","properties":{"query":{"type":"string","maxLength":120},"limit":{"type":"integer","minimum":1,"maximum":25}},"additionalProperties":False}, search_knowledge_base),
    "ask_repository": ToolSpec("ask_repository", "Ask a question about an indexed repository visible to the current organization. Uses grounded indexed-code context and citations.", "read",
        {"type":"object","properties":{"repository_id":{"type":"string","maxLength":80},"question":{"type":"string","maxLength":300}},"required":["repository_id","question"],"additionalProperties":False}, ask_repository),
}


def public_catalog() -> list[dict]:
    return [{"name": t.name, "description": t.description, "risk": t.risk,
             "input_schema": t.input_schema} for t in TOOLS.values()]
