"""
API surface for the per-user "Bring Your Own AI API Key" feature (see
app/services/user_ai_settings.py). Deliberately a separate path/module from
`/api/settings/ai-governance` (app/routers/ai_governance.py), which controls
org-wide provider policy — this is per-user, optional, and only ever
supplies a request-time key override into the existing provider
abstraction; it never changes what any other user experiences.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import UserAISettingOut, UserAISettingUpdate
from app.security import get_current_user_obj
from app.services import user_ai_settings

router = APIRouter(prefix="/api/settings/ai", tags=["user-ai-settings"])


@router.get("", response_model=UserAISettingOut)
def get_ai_settings(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Status only — configured/provider/masked_key. Never the real key."""
    return user_ai_settings.get_status(db, user.id)


def _update(payload: UserAISettingUpdate, db: Session, user) -> UserAISettingOut:
    try:
        return user_ai_settings.save_key(db, user.id, payload.provider, payload.api_key)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.put("", response_model=UserAISettingOut)
def put_ai_settings(
    payload: UserAISettingUpdate, db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    return _update(payload, db, user)


@router.patch("", response_model=UserAISettingOut)
def patch_ai_settings(
    payload: UserAISettingUpdate, db: Session = Depends(get_db), user=Depends(get_current_user_obj),
):
    return _update(payload, db, user)


@router.delete("", status_code=204)
def delete_ai_settings(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    user_ai_settings.delete_key(db, user.id)
