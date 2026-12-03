"""Milestone 5 user-scoped memory, preferences and conversation summary APIs."""
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.database import get_db
from app.security import get_current_user_obj
from app.rate_limit import limiter
from app.config import settings
from app.models import ChatConversation, ConversationSummary
from app.services import conversation_intelligence as svc

router = APIRouter(prefix="/api", tags=["conversation-intelligence"])

class PreferencesPatch(BaseModel):
    settings: dict = Field(default_factory=dict)
    memory_enabled: bool | None = None

class MemoryCreate(BaseModel):
    content: str = Field(min_length=1, max_length=1200)
    category: str = "preference"
    source_conversation_id: str | None = None

class MemoryUpdate(BaseModel):
    content: str = Field(min_length=1, max_length=1200)
    category: str = "preference"


def _memory_out(row):
    return {"id": row.id, "content": row.content, "category": row.category,
        "source_conversation_id": row.source_conversation_id, "expires_at": row.expires_at,
        "created_at": row.created_at, "updated_at": row.updated_at}

@router.get("/settings/preferences")
@limiter.limit("60/minute")
def get_preferences(request: Request, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    row = svc.get_preferences(db, user)
    return {"settings": (row.settings or {}) if row else {}, "memory_enabled": bool(row.memory_enabled) if row else False}

@router.patch("/settings/preferences")
@limiter.limit("30/minute")
def patch_preferences(request: Request, payload: PreferencesPatch, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    try:
        row = svc.save_preferences(db, user, payload.settings, payload.memory_enabled)
        return {"settings": row.settings, "memory_enabled": row.memory_enabled}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None

@router.get("/memories")
@limiter.limit("60/minute")
def get_memories(request: Request, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    return [_memory_out(x) for x in svc.list_memories(db, user)]

@router.post("/memories", status_code=201)
@limiter.limit("20/minute")
def post_memory(request: Request, payload: MemoryCreate, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    pref = svc.get_preferences(db, user)
    if not pref or not pref.memory_enabled:
        raise HTTPException(409, "Enable memory in Settings before saving entries")
    try: return _memory_out(svc.create_memory(db, user, payload.content, payload.category, payload.source_conversation_id))
    except ValueError as exc: raise HTTPException(422, str(exc)) from None

@router.patch("/memories/{memory_id}")
@limiter.limit("30/minute")
def patch_memory(request: Request, memory_id: str, payload: MemoryUpdate, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    try: row = svc.update_memory(db, user, memory_id, payload.content, payload.category)
    except ValueError as exc: raise HTTPException(422, str(exc)) from None
    if not row: raise HTTPException(404, "Memory not found")
    return _memory_out(row)

@router.delete("/memories/{memory_id}", status_code=204)
@limiter.limit("30/minute")
def remove_memory(request: Request, memory_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    if not svc.delete_memory(db, user, memory_id): raise HTTPException(404, "Memory not found")

@router.get("/conversations/{conversation_id}/summary")
@limiter.limit("60/minute")
def get_summary(request: Request, conversation_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    conv = db.query(ChatConversation).filter(ChatConversation.id == conversation_id,
        ChatConversation.user_id == user.id, ChatConversation.organization_id == user.organization_id).first()
    if not conv: raise HTTPException(404, "Conversation not found")
    row = db.query(ConversationSummary).filter(ConversationSummary.conversation_id == conv.id,
        ConversationSummary.user_id == user.id, ConversationSummary.organization_id == user.organization_id).order_by(ConversationSummary.level.desc()).first()
    if not row: return {"available": False, "covered_count": 0, "content": None}
    return {"available": True, "level": row.level, "covered_count": row.covered_count,
        "through_message_id": row.through_message_id, "content": row.content, "updated_at": row.updated_at}
