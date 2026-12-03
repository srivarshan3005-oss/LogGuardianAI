"""API surface for the AI Repository Assistant (see
app/services/repository_assistant.py and app/ai/orchestrator.py's
ask_repository_assistant). Covers stateless Q&A, the AI Context Builder,
architecture/code understanding, intelligent suggestions, natural-language
navigation (delegated to the existing code_intelligence.navigate — not
duplicated here), and the multi-turn conversation API.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.ai import orchestrator
from app.database import get_db
from app.models import AssistantConversation, AssistantMessage
from app.routers.repositories import _get_repo_or_404
from app.schemas import (
    AssistantAskRequest, AssistantAskResponseOut, AssistantContextOut,
    AssistantConversationCreateRequest, AssistantConversationDetailOut, AssistantConversationMessageRequest,
    AssistantConversationOut, AssistantMessageOut, AssistantSuggestionsOut, ArchitectureOut, NavigateResultOut,
)
from app.security import get_current_user_obj
from app.services import code_intelligence, repository_assistant

router = APIRouter(prefix="/api/repositories", tags=["repository-assistant"])


def _conversation_out(conv: AssistantConversation) -> AssistantConversationOut:
    return AssistantConversationOut(
        id=conv.id, repository_id=conv.repository_id, title=conv.title or "",
        created_at=conv.created_at, updated_at=conv.updated_at, message_count=len(conv.messages),
    )


def _get_conversation_or_404(repo_id: str, conversation_id: str, db: Session) -> AssistantConversation:
    conv = db.query(AssistantConversation).filter(
        AssistantConversation.id == conversation_id, AssistantConversation.repository_id == repo_id,
    ).first()
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv


# --- Repository Q&A (stateless fallback) --------------------------------------

@router.post("/{repo_id}/assistant/ask", response_model=AssistantAskResponseOut)
async def ask_assistant(
    repo_id: str, payload: AssistantAskRequest,
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    """Single-shot natural-language Q&A with no conversation state — the
    "Stateless fallback" the Assistant Conversation API spec calls for.
    Every other assistant entry point (the conversation API) is a thin
    wrapper around this same orchestrator call plus persistence."""
    repo = _get_repo_or_404(repo_id, db, user.organization_id)
    if not payload.question.strip():
        raise HTTPException(status_code=422, detail="question must not be empty")
    result = await orchestrator.ask_repository_assistant(
        db, repo, payload.question, path=payload.path,
        organization_id=user.organization_id, actor_user_id=user.id,
    )
    return result


# --- AI Context Builder --------------------------------------------------------

@router.get("/{repo_id}/assistant/context", response_model=AssistantContextOut)
def assistant_context(
    repo_id: str, q: str = Query("", max_length=300), path: str | None = None,
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    """Exposes the same bounded context bundle the Q&A path builds
    internally (context graph + dependency graph + call graph + semantic
    search + repository health), independent of asking a question — lets
    the frontend show "what the assistant can see" for this repository."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    return repository_assistant.build_context(db, repo_id, question=q, path=path)


# --- Architecture Understanding -------------------------------------------------

@router.get("/{repo_id}/assistant/architecture", response_model=ArchitectureOut)
def assistant_architecture(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Module relationships, service dependencies, and application flow —
    derived from the dependency graph grouped by top-level path segment."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    return repository_assistant.explain_architecture(db, repo_id)


# --- Intelligent Suggestions -----------------------------------------------------

@router.get("/{repo_id}/assistant/suggestions", response_model=AssistantSuggestionsOut)
def assistant_suggestions(
    repo_id: str, path: str | None = None,
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    """Related files, impacted files, refactoring, missing tests,
    performance, security, and documentation suggestions — repo-wide, or
    focused on one file when `path` is given."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    suggestions = repository_assistant.intelligent_suggestions(db, repo_id, path=path)
    return {"repository_id": repo_id, "path": path, "suggestions": suggestions}


# --- Intelligent Navigation (delegates to the existing navigate service) -------

@router.get("/{repo_id}/assistant/navigate", response_model=NavigateResultOut)
def assistant_navigate(
    repo_id: str, q: str = Query(..., min_length=1, max_length=300),
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    """Natural-language navigation — jump to files, symbols, definitions,
    and implementations. Reuses code_intelligence.navigate (the same engine
    already exposed at GET /{repo_id}/navigate) rather than duplicating its
    logic; this alias exists so every Assistant capability lives under one
    consistent /assistant/* surface for the frontend."""
    _get_repo_or_404(repo_id, db, user.organization_id)
    return code_intelligence.navigate(db, repo_id, q)


# --- Assistant Conversation API (multi-turn) ------------------------------------

@router.post("/{repo_id}/assistant/conversations", response_model=AssistantConversationOut, status_code=201)
def create_conversation(
    repo_id: str, payload: AssistantConversationCreateRequest,
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    _get_repo_or_404(repo_id, db, user.organization_id)
    conv = AssistantConversation(
        repository_id=repo_id, organization_id=user.organization_id, user_id=user.id,
        title=(payload.title or "").strip()[:200],
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return _conversation_out(conv)


@router.get("/{repo_id}/assistant/conversations", response_model=list[AssistantConversationOut])
def list_conversations(repo_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    _get_repo_or_404(repo_id, db, user.organization_id)
    convs = (
        db.query(AssistantConversation)
        .filter(AssistantConversation.repository_id == repo_id)
        .order_by(AssistantConversation.updated_at.desc())
        .all()
    )
    return [_conversation_out(c) for c in convs]


@router.get("/{repo_id}/assistant/conversations/{conversation_id}", response_model=AssistantConversationDetailOut)
def get_conversation(
    repo_id: str, conversation_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    _get_repo_or_404(repo_id, db, user.organization_id)
    conv = _get_conversation_or_404(repo_id, conversation_id, db)
    return AssistantConversationDetailOut(
        **_conversation_out(conv).model_dump(),
        messages=[AssistantMessageOut.model_validate(m) for m in conv.messages],
    )


@router.delete("/{repo_id}/assistant/conversations/{conversation_id}", status_code=204)
def delete_conversation(
    repo_id: str, conversation_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    _get_repo_or_404(repo_id, db, user.organization_id)
    conv = _get_conversation_or_404(repo_id, conversation_id, db)
    db.delete(conv)  # messages cascade-delete via ondelete=CASCADE
    db.commit()


@router.post(
    "/{repo_id}/assistant/conversations/{conversation_id}/messages",
    response_model=AssistantConversationDetailOut,
)
async def post_conversation_message(
    repo_id: str, conversation_id: str, payload: AssistantConversationMessageRequest,
    db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    """Posts a user message into a conversation and returns the full
    conversation (including the new assistant reply). Prior turns in this
    conversation are replayed into the prompt as context memory (bounded —
    see repository_assistant.MAX_HISTORY_TURNS)."""
    repo = _get_repo_or_404(repo_id, db, user.organization_id)
    conv = _get_conversation_or_404(repo_id, conversation_id, db)
    if not payload.message.strip():
        raise HTTPException(status_code=422, detail="message must not be empty")

    history = [{"role": m.role, "content": m.content} for m in conv.messages]

    user_msg = AssistantMessage(conversation_id=conv.id, role="user", content=payload.message.strip())
    db.add(user_msg)
    db.flush()

    result = await orchestrator.ask_repository_assistant(
        db, repo, payload.message.strip(), path=payload.path, history=history,
        organization_id=user.organization_id, actor_user_id=user.id,
    )

    citations = [{"type": "file", **f} for f in result["cited_files"]] + \
                [{"type": "symbol", **s} for s in result["cited_symbols"]]
    assistant_msg = AssistantMessage(
        conversation_id=conv.id, role="assistant", content=result["answer"],
        citations=citations, provider=result["provider"], confidence=result["confidence"],
    )
    db.add(assistant_msg)

    if not conv.title:
        conv.title = payload.message.strip()[:80]
    from datetime import datetime
    conv.updated_at = datetime.utcnow()
    db.add(conv)
    db.commit()
    db.refresh(conv)

    return AssistantConversationDetailOut(
        **_conversation_out(conv).model_dump(),
        messages=[AssistantMessageOut.model_validate(m) for m in conv.messages],
    )
