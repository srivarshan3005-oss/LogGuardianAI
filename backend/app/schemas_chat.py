"""Request/response models for the universal chat API (Milestone 1)."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.ai.chat.providers.base import MODEL_ID_RE
from app.config import settings


class FolderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("name must not be blank")
        return v


class FolderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    created_at: Optional[datetime] = None


class ConversationCreate(BaseModel):
    title: Optional[str] = Field(default=None, max_length=200)
    folder_id: Optional[str] = None


class ConversationUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    folder_id: Optional[str] = None     # explicit null un-files it (checked via model_fields_set)
    pinned: Optional[bool] = None

    @field_validator("title")
    @classmethod
    def _strip(cls, v):
        if v is not None:
            v = v.strip()
            if not v:
                raise ValueError("title must not be blank")
        return v


class AttachmentBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    filename: str
    kind: str
    size_bytes: int


class AttachmentOut(AttachmentBrief):
    conversation_id: str
    message_id: Optional[str] = None
    content_type: str
    text_chars: int = 0
    page_count: Optional[int] = None
    truncated: bool = False
    warnings: list[str] = []
    meta: dict = {}
    created_at: Optional[datetime] = None


class AttachmentTextOut(BaseModel):
    id: str
    filename: str
    total_chars: int
    offset: int
    limit: int
    text: str


class AttachmentSearchHit(BaseModel):
    label: Optional[str] = None
    start_line: Optional[int] = None
    end_line: Optional[int] = None
    snippet: str
    score: float
    source: Optional[str] = None
    retrieval_mode: Optional[str] = None


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    role: str
    content: str
    status: str = "complete"
    provider: Optional[str] = None
    model: Optional[str] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    error_kind: Optional[str] = None
    created_at: Optional[datetime] = None
    attachments: list[AttachmentBrief] = []


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    title: str
    folder_id: Optional[str] = None
    pinned: bool = False
    last_provider: Optional[str] = None
    last_model: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class ConversationDetail(ConversationOut):
    messages: list[MessageOut] = []


class ConversationList(BaseModel):
    items: list[ConversationOut]
    total: int
    limit: int
    offset: int


class _GenerationOptions(BaseModel):
    """provider omitted/'auto' -> the server tries configured providers in order.
    A specific provider is used alone unless fallback=true."""
    provider: Optional[str] = None
    model: Optional[str] = None
    fallback: bool = False

    @field_validator("provider")
    @classmethod
    def _provider(cls, v):
        if v is None or v == "auto" or v == "":
            return None
        from app.ai.chat.registry import CHAT_PROVIDERS
        if v not in CHAT_PROVIDERS:
            raise ValueError(f"unknown provider; choose one of: auto, {', '.join(CHAT_PROVIDERS)}")
        return v

    @field_validator("model")
    @classmethod
    def _model(cls, v):
        if v is None or v == "":
            return None
        if not MODEL_ID_RE.match(v):
            raise ValueError("invalid model identifier")
        return v

    @model_validator(mode="after")
    def _model_needs_provider(self):
        if self.model and not self.provider:
            raise ValueError("model requires an explicit provider")
        if self.model and self.provider and not settings.chat_allow_custom_models:
            from app.ai.chat.registry import CHAT_PROVIDERS
            allowed = {m.id for m in CHAT_PROVIDERS[self.provider].static_models()}
            if self.model not in allowed:
                raise ValueError("this server only allows each provider's configured model")
        return self


class SendMessageRequest(_GenerationOptions):
    content: str = Field(min_length=1)
    attachment_ids: list[str] = Field(default_factory=list, max_length=20)

    @field_validator("content")
    @classmethod
    def _content(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("message must not be blank")
        if len(v) > settings.chat_max_message_chars:
            raise ValueError(f"message is too long (max {settings.chat_max_message_chars} characters)")
        return v

    @field_validator("attachment_ids")
    @classmethod
    def _attachment_ids(cls, v: list[str]) -> list[str]:
        v = list(dict.fromkeys(v))
        if len(v) > settings.attachments_per_message:
            raise ValueError(f"at most {settings.attachments_per_message} attachments per message")
        return v


class EditMessageRequest(SendMessageRequest):
    pass


class RegenerateRequest(_GenerationOptions):
    pass


class ProviderTestRequest(BaseModel):
    provider: str
    model: Optional[str] = None

    @field_validator("model")
    @classmethod
    def _model(cls, v):
        if v and not MODEL_ID_RE.match(v):
            raise ValueError("invalid model identifier")
        return v or None
