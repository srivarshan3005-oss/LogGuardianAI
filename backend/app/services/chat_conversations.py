"""Conversation / folder / message persistence for the universal chat.

SECURITY INVARIANT: every function takes the authenticated `user` and filters
on user_id (and organization_id) server-side. Callers never pass a user id from
request data. A conversation that belongs to someone else is indistinguishable
from one that does not exist (returns None -> 404), so ids can't be probed.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import exists, or_
from sqlalchemy.orm import Session

from app.models import ChatConversation, ChatConversationMessage, ChatFolder

DEFAULT_TITLE = "New conversation"
TITLE_MAX = 60


class ConflictError(Exception):
    pass


def _owned(query, model, user):
    q = query.filter(model.user_id == user.id)
    if user.organization_id is not None:
        q = q.filter(model.organization_id == user.organization_id)
    return q


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ----- folders ---------------------------------------------------------------

def list_folders(db: Session, user) -> list[ChatFolder]:
    return _owned(db.query(ChatFolder), ChatFolder, user).order_by(ChatFolder.name).all()


def get_folder(db: Session, user, folder_id: str) -> ChatFolder | None:
    return _owned(db.query(ChatFolder), ChatFolder, user).filter(ChatFolder.id == folder_id).first()


def create_folder(db: Session, user, name: str) -> ChatFolder:
    name = name.strip()
    if _owned(db.query(ChatFolder), ChatFolder, user).filter(ChatFolder.name == name).first():
        raise ConflictError("A folder with that name already exists.")
    folder = ChatFolder(user_id=user.id, organization_id=user.organization_id, name=name)
    db.add(folder)
    db.commit()
    db.refresh(folder)
    return folder


def rename_folder(db: Session, folder: ChatFolder, user, name: str) -> ChatFolder:
    name = name.strip()
    clash = _owned(db.query(ChatFolder), ChatFolder, user).filter(ChatFolder.name == name, ChatFolder.id != folder.id).first()
    if clash:
        raise ConflictError("A folder with that name already exists.")
    folder.name = name
    db.commit()
    db.refresh(folder)
    return folder


def delete_folder(db: Session, folder: ChatFolder) -> None:
    """Conversations in the folder are kept (moved to 'no folder'), never deleted."""
    db.query(ChatConversation).filter(ChatConversation.folder_id == folder.id).update({"folder_id": None})
    db.delete(folder)
    db.commit()


# ----- conversations ------------------------------------------------------------

def create_conversation(db: Session, user, title: str | None = None, folder_id: str | None = None) -> ChatConversation:
    conv = ChatConversation(
        user_id=user.id, organization_id=user.organization_id,
        title=(title or DEFAULT_TITLE).strip()[:200] or DEFAULT_TITLE,
        title_is_custom=bool(title and title.strip()), folder_id=folder_id,
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def get_conversation(db: Session, user, conversation_id: str) -> ChatConversation | None:
    return _owned(db.query(ChatConversation), ChatConversation, user).filter(ChatConversation.id == conversation_id).first()


def list_conversations(db: Session, user, *, q: str | None = None, folder_id: str | None = None,
                       unfiled: bool = False, limit: int = 50, offset: int = 0) -> tuple[list[ChatConversation], int]:
    query = _owned(db.query(ChatConversation), ChatConversation, user)
    if folder_id:
        query = query.filter(ChatConversation.folder_id == folder_id)
    elif unfiled:
        query = query.filter(ChatConversation.folder_id.is_(None))
    if q and q.strip():
        pattern = f"%{_escape_like(q.strip())}%"
        in_messages = exists().where(
            ChatConversationMessage.conversation_id == ChatConversation.id,
            ChatConversationMessage.content.ilike(pattern, escape="\\"),
        )
        query = query.filter(or_(ChatConversation.title.ilike(pattern, escape="\\"), in_messages))
    total = query.count()
    rows = (query.order_by(ChatConversation.pinned.desc(), ChatConversation.updated_at.desc(), ChatConversation.id)
            .offset(offset).limit(limit).all())
    return rows, total


def rename_conversation(db: Session, conv: ChatConversation, title: str) -> ChatConversation:
    conv.title = title.strip()[:200]
    conv.title_is_custom = True
    db.commit()
    db.refresh(conv)
    return conv


def delete_conversation(db: Session, conv: ChatConversation) -> None:
    from pathlib import Path
    from app.config import settings
    from app.models import ChatAttachment, GeneratedFile
    from app.services import chat_attachments
    stored = [n for (n,) in db.query(ChatAttachment.storage_name).filter(ChatAttachment.conversation_id == conv.id).all()]
    generated = [n for (n,) in db.query(GeneratedFile.storage_name).filter(GeneratedFile.conversation_id == conv.id).all()]
    db.delete(conv)
    db.commit()
    chat_attachments.delete_files(stored)   # after the commit: never leave rows pointing at missing files
    generated_root = (Path(settings.upload_dir).resolve() / "generated").resolve()
    for name in generated:
        if len(name) == 32 and all(ch in "0123456789abcdef" for ch in name):
            path = (generated_root / name).resolve()
            if path.parent == generated_root:
                path.unlink(missing_ok=True)


def auto_title(text: str) -> str:
    one_line = " ".join(text.split())
    if len(one_line) <= TITLE_MAX:
        return one_line or DEFAULT_TITLE
    return one_line[: TITLE_MAX - 1].rstrip() + "…"


# ----- messages -------------------------------------------------------------------

def list_messages(db: Session, conv: ChatConversation) -> list[ChatConversationMessage]:
    return (db.query(ChatConversationMessage).filter(ChatConversationMessage.conversation_id == conv.id)
            .order_by(ChatConversationMessage.created_at, ChatConversationMessage.id).all())


def get_message(db: Session, conv: ChatConversation, message_id: str) -> ChatConversationMessage | None:
    return (db.query(ChatConversationMessage)
            .filter(ChatConversationMessage.conversation_id == conv.id, ChatConversationMessage.id == message_id).first())


def add_user_message(db: Session, conv: ChatConversation, content: str) -> ChatConversationMessage:
    msg = ChatConversationMessage(conversation_id=conv.id, role="user", content=content, status="complete")
    db.add(msg)
    if not conv.title_is_custom and conv.title == DEFAULT_TITLE:
        conv.title = auto_title(content)
    conv.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(msg)
    return msg


def delete_messages_after(db: Session, conv: ChatConversation, message: ChatConversationMessage) -> int:
    """Deletes every message created after `message` (used by edit)."""
    later = [m for m in list_messages(db, conv) if (m.created_at, m.id) > (message.created_at, message.id)]
    for m in later:
        db.delete(m)
    db.commit()
    return len(later)


def delete_trailing_assistant(db: Session, conv: ChatConversation) -> bool:
    """Regenerate: drop the last message if it is an assistant reply."""
    msgs = list_messages(db, conv)
    if msgs and msgs[-1].role == "assistant":
        db.delete(msgs[-1])
        db.commit()
        return True
    return False
