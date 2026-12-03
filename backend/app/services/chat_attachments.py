"""Attachment storage and persistence (ownership-scoped, like chat_conversations).

Files are stored under settings.upload_dir with a random hex name. The
user-supplied filename never touches the filesystem path."""
from __future__ import annotations

import logging
import os
import re
import secrets
from pathlib import Path

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.models import ChatAttachment, ChatConversation

logger = logging.getLogger("logguardian.fileintel")
_NAME_RE = re.compile(r"^[a-f0-9]{32}$")


def upload_root() -> Path:
    root = Path(settings.upload_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(root, 0o700)
    except OSError:
        pass
    return root


def new_storage_name() -> str:
    return secrets.token_hex(16)


def path_for(storage_name: str) -> Path:
    if not _NAME_RE.match(storage_name):
        raise ValueError("invalid storage name")
    return upload_root() / storage_name


def delete_files(storage_names: list[str]) -> None:
    for name in storage_names:
        try:
            path_for(name).unlink(missing_ok=True)
        except (OSError, ValueError):
            logger.warning("could not remove stored file %s", name)


def _owned(query, user):
    q = query.filter(ChatAttachment.user_id == user.id)
    if user.organization_id is not None:
        q = q.filter(ChatAttachment.organization_id == user.organization_id)
    return q


def get_attachment(db: Session, user, attachment_id: str) -> ChatAttachment | None:
    return _owned(db.query(ChatAttachment), user).filter(ChatAttachment.id == attachment_id).first()


def list_for_conversation(db: Session, conv: ChatConversation) -> list[ChatAttachment]:
    return (db.query(ChatAttachment).filter(ChatAttachment.conversation_id == conv.id)
            .order_by(ChatAttachment.created_at, ChatAttachment.id).all())


def count_for_conversation(db: Session, conv: ChatConversation) -> int:
    return db.query(func.count(ChatAttachment.id)).filter(ChatAttachment.conversation_id == conv.id).scalar() or 0


def user_usage_bytes(db: Session, user) -> int:
    return int(_owned(db.query(func.coalesce(func.sum(ChatAttachment.size_bytes), 0)), user).scalar() or 0)


def delete_attachment(db: Session, att: ChatAttachment) -> None:
    name = att.storage_name
    db.delete(att)
    db.commit()
    delete_files([name])


def attach_to_message(db: Session, user, conv: ChatConversation, ids: list[str], message_id: str) -> list[ChatAttachment]:
    """Links previously uploaded files of THIS conversation to a message. Unknown, foreign or
    other-conversation ids raise LookupError (the router turns that into 404)."""
    found: list[ChatAttachment] = []
    for aid in dict.fromkeys(ids):      # de-duplicate, keep order
        att = get_attachment(db, user, aid)
        if att is None or att.conversation_id != conv.id:
            raise LookupError(aid)
        att.message_id = message_id
        found.append(att)
    db.commit()
    return found
