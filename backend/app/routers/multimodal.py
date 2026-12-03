"""Milestone 7 multimodal endpoints. Paid external actions are explicit and fail closed."""
from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session

from app.ai.governance import consent
from app.ai.multimodal.providers import OPENAI_MULTIMODAL, MultimodalProviderError
from app.ai.governance.redactor import redact
from app.config import settings
from app.database import get_db
from app.models import AuditLog, ChatConversation, GeneratedFile
from app.rate_limit import limiter
from app.ai.chat.registry import CHAT_PROVIDERS
from app.security import get_current_user_obj
from app.services import chat_conversations as convs
from app.services import local_voice
from app.services.multimodal import AudioInspectionError, inspect_audio_duration, render_file, safe_filename, vision_capability

logger = logging.getLogger("logguardian.multimodal")
router = APIRouter(prefix="/api/multimodal", tags=["multimodal"])

AUDIO_TYPES = {"audio/webm", "audio/wav", "audio/x-wav", "audio/mpeg", "audio/mp4", "audio/m4a", "audio/ogg", "audio/flac"}
AUDIO_EXTS = {".webm", ".wav", ".mp3", ".mp4", ".m4a", ".ogg", ".flac"}


def _external_allowed(db: Session, user) -> bool:
    org = consent.get_org_ai_settings(db, user.organization_id)
    allowed = consent.resolve_allowed_providers(org)
    return (consent.resolve_external_ai_allowed(org) and consent.has_consent(org)
            and (allowed is None or "openai" in allowed))


def _openai_key(db: Session, user) -> str | None:
    if not _external_allowed(db, user):
        return None
    from app.services import user_ai_settings
    personal = user_ai_settings.get_decrypted_key(db, user.id)
    if personal and personal[0] == "openai":
        return personal[1]
    return settings.openai_api_key or None


def _audit(db: Session, user, action: str, *, entity_id: str | None = None, bytes_count: int = 0, provider: str = "none", fmt: str = "", redactions: int = 0) -> None:
    # Content, prompt, transcript, image bytes and credentials are deliberately excluded.
    db.add(AuditLog(organization_id=user.organization_id, actor_user_id=user.id, action=action,
                    entity_type="multimodal", entity_id=entity_id,
                    details={"bytes": int(bytes_count), "provider": provider, "format": fmt, "redactions_applied": int(redactions)}))
    db.commit()


def _conversation(db: Session, user, conversation_id: str) -> ChatConversation:
    conv = convs.get_conversation(db, user, conversation_id)
    if conv is None:
        raise HTTPException(404, "Conversation not found")
    return conv


def _store(db: Session, user, conv: ChatConversation, data: bytes, filename: str, mime: str, purpose: str) -> GeneratedFile:
    if not data or len(data) > settings.multimodal_max_generated_bytes:
        raise HTTPException(413, "Generated file is empty or exceeds the configured output limit.")
    root = (Path(settings.upload_dir).resolve() / "generated")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(root, 0o700)
    except OSError:
        pass
    storage_name = secrets.token_hex(16)
    path = root / storage_name
    with path.open("xb") as handle:
        os.chmod(path, 0o600)
        handle.write(data)
    record = GeneratedFile(organization_id=user.organization_id, user_id=user.id, conversation_id=conv.id,
                           filename=filename, storage_name=storage_name, content_type=mime,
                           size_bytes=len(data), purpose=purpose)
    db.add(record)
    try:
        db.commit(); db.refresh(record)
    except Exception:
        db.rollback(); path.unlink(missing_ok=True); raise
    return record


def _file_path(record: GeneratedFile) -> Path:
    root = (Path(settings.upload_dir).resolve() / "generated").resolve()
    path = (root / record.storage_name).resolve()
    if path.parent != root or not path.is_file():
        raise HTTPException(404, "Generated file not found")
    return path


class FileCreate(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=64)
    filename: str = Field(default="conversation-export", max_length=128)
    format: str = Field(pattern="^(txt|md|pdf|docx|xlsx|csv|json|pptx)$")
    content: str = Field(min_length=1)

    @field_validator("content")
    @classmethod
    def validate_content_budget(cls, value: str) -> str:
        if len(value) > settings.multimodal_max_text_chars:
            raise ValueError("export content exceeds the configured character limit")
        return value


class ImageGenerate(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=64)
    prompt: str = Field(min_length=3, max_length=4000)


@router.get("/capabilities")
def capabilities(db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    openai_key = _openai_key(db, user)
    return {
        "image_upload": True,
        "image_chat": "model-specific; requires a verified vision model and image transmission consent",
        "image_pixel_transmission_enabled": bool(settings.image_external_ai_enabled and _external_allowed(db, user)),
        "verified_vision_models": [
            {"provider": name, "model": item.id}
            for name, provider in CHAT_PROVIDERS.items()
            for item in provider.static_models()
            if vision_capability(name, item.id)
        ],
        "audio_transcription": {"available": bool(openai_key) or local_voice.stt_status().available,
                                "provider": "local-whisper" if local_voice.stt_status().available else ("openai" if openai_key else None),
                                "mode": "local, offline" if local_voice.stt_status().available else "external API; quota/pricing applies"},
        "text_to_speech": {"available": bool(openai_key) or local_voice.tts_status().available,
                           "provider": "local-piper" if local_voice.tts_status().available else ("openai" if openai_key else None),
                           "mode": "local, offline" if local_voice.tts_status().available else "external API; quota/pricing applies"},
        "local_speech_to_text": local_voice.stt_status().to_dict(),
        "local_text_to_speech": local_voice.tts_status().to_dict(),
        "image_generation": {"available": bool(openai_key), "provider": "openai" if openai_key else None,
                             "model": settings.multimodal_openai_image_model if openai_key else None,
                             "paid_action_requires_explicit_request": True},
        "browser_speech_recognition": "optional; browser-dependent and may use browser/vendor services",
        "browser_speech_synthesis": "optional; browser-dependent",
        "file_creation": ["txt", "md", "pdf", "docx", "xlsx", "csv", "json", "pptx"],
    }


@router.get("/provider-health")
@limiter.limit(settings.rate_limit_chat_admin_ops)
async def provider_health(request: Request, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    api_key = _openai_key(db, user)
    if not api_key:
        return {"provider": "openai", "configured": False, "reachable": None,
                "detail": "OpenAI is not configured or organization policy/consent does not permit it."}
    try:
        reachable = await OPENAI_MULTIMODAL.health(api_key=api_key)
    except Exception:
        reachable = False
    return {"provider": "openai", "configured": True, "reachable": reachable,
            "detail": "Provider health check completed." if reachable else "Provider health check failed."}


@router.post("/transcribe")
@limiter.limit(settings.rate_limit_upload)
async def transcribe_audio(request: Request, conversation_id: str = Form(...), file: UploadFile = File(...),
                           engine: str = Form("auto", pattern="^(auto|local|openai)$"),
                           db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    conv = _conversation(db, user, conversation_id)
    mime = (file.content_type or "").split(";")[0].lower()
    if mime not in AUDIO_TYPES:
        raise HTTPException(415, "Unsupported audio type. Use WebM, WAV, MP3, MP4/M4A, OGG or FLAC.")
    # Local-first: audio stays on this machine and needs no key or consent. OpenAI is only used when explicitly
    # requested, or in "auto" mode when no local engine is installed.
    use_local = engine == "local" or (engine == "auto" and local_voice.stt_status().available)
    api_key = None
    if not use_local:
        api_key = _openai_key(db, user)
        if not api_key:
            raise HTTPException(503, "Transcription is unavailable: install the local Whisper engine (python scripts/install_local_voice.py), "
                                     "or configure an OpenAI key and obtain organization external-AI consent.")
    raw = await file.read(settings.multimodal_max_audio_bytes + 1)
    if not raw or len(raw) > settings.multimodal_max_audio_bytes:
        raise HTTPException(413, "Audio is empty or exceeds the configured upload limit.")
    # Basic signature validation prevents extension/content-type spoofing.
    valid = ((mime == "audio/wav" or mime == "audio/x-wav") and raw.startswith(b"RIFF") or
             mime == "audio/webm" and raw.startswith(b"\x1aE\xdf\xa3") or
             mime == "audio/ogg" and raw.startswith(b"OggS") or
             mime == "audio/mpeg" and (raw.startswith(b"ID3") or raw[:1] == b"\xff") or
             mime in {"audio/mp4", "audio/m4a"} and b"ftyp" in raw[:16] or
             mime == "audio/flac" and raw.startswith(b"fLaC"))
    if not valid:
        raise HTTPException(415, "Audio signature does not match its declared format.")
    try:
        duration = inspect_audio_duration(raw, mime, settings.multimodal_max_audio_seconds)
    except AudioInspectionError as exc:
        raise HTTPException(exc.status_code, exc.message) from None
    safe_name = (file.filename or "recording.webm").replace("\\", "/").rsplit("/", 1)[-1]
    if Path(safe_name).suffix.lower() not in AUDIO_EXTS:
        safe_name = "recording.webm" if mime == "audio/webm" else "recording.audio"
    if use_local:
        try:
            transcript = await run_in_threadpool(local_voice.transcribe, raw, mime)
        except local_voice.LocalVoiceError as exc:
            raise HTTPException(exc.status, exc.message) from None
        _audit(db, user, "multimodal.audio.transcribe", bytes_count=len(raw), provider="local-whisper", fmt=mime)
        return {"transcript": transcript, "provider": "local-whisper", "conversation_id": conv.id,
                "duration_seconds": round(duration, 2), "mode": "local"}
    try:
        transcript = await OPENAI_MULTIMODAL.transcribe(api_key=api_key, model=settings.multimodal_openai_stt_model,
                                                       filename=safe_name, mime=mime, audio=raw)
    except MultimodalProviderError as exc:
        logger.warning("STT provider returned HTTP %s", exc.status_code)
        raise HTTPException(502, "The transcription provider rejected the audio request.") from None
    except ValueError:
        raise HTTPException(502, "Transcription failed or returned an invalid response. You can retry.") from None
    _audit(db, user, "multimodal.audio.transcribe", bytes_count=len(raw), provider="openai", fmt=mime)
    return {"transcript": transcript, "provider": "openai", "conversation_id": conv.id,
            "duration_seconds": round(duration, 2), "mode": "external"}


@router.post("/speech")
@limiter.limit(settings.rate_limit_chat)
async def text_to_speech(request: Request, conversation_id: str = Form(...), text: str = Form(...), voice: str = Form(""),
                         speed: float = Form(1.0), engine: str = Form("auto", pattern="^(auto|local|openai)$"),
                         db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    conv = _conversation(db, user, conversation_id)
    use_local = engine == "local" or (engine == "auto" and local_voice.tts_status().available
                                      and (not voice or local_voice.is_local_voice(voice)))
    if use_local:
        if local_voice.VOICE_NAME_RE.match(voice or "x") is None:
            raise HTTPException(422, "Invalid voice name.")
        try:
            wav = await run_in_threadpool(local_voice.synthesize, text, voice or None, speed)
        except local_voice.LocalVoiceError as exc:
            raise HTTPException(exc.status, exc.message) from None
        record = _store(db, user, conv, wav, "assistant-speech.wav", "audio/wav", "tts")
        _audit(db, user, "multimodal.audio.speech", entity_id=record.id, bytes_count=len(wav), provider="local-piper", fmt="wav")
        return {"id": record.id, "filename": record.filename, "content_type": record.content_type,
                "size_bytes": record.size_bytes, "url": f"/api/multimodal/files/{record.id}", "provider": "local-piper", "mode": "local"}
    voice = voice or "alloy"
    if not text.strip() or len(text) > 12000 or voice not in {"alloy", "ash", "ballad", "coral", "echo", "fable", "onyx", "nova", "sage", "shimmer"} or not 0.25 <= speed <= 4:
        raise HTTPException(422, "Invalid speech text, voice or speed.")
    api_key = _openai_key(db, user)
    if not api_key:
        raise HTTPException(503, "Text-to-speech is unavailable: configure an OpenAI key and obtain organization external-AI consent.")
    safe_text, redactions = redact(text) if settings.ai_redaction_enabled else (text, [])
    try:
        raw = await OPENAI_MULTIMODAL.speech(api_key=api_key, model=settings.multimodal_openai_tts_model,
                                            text=safe_text, voice=voice, speed=speed)
        if len(raw) > settings.multimodal_max_generated_bytes:
            raise ValueError("speech response exceeds output limit")
    except MultimodalProviderError as exc:
        logger.warning("TTS provider returned HTTP %s", exc.status_code)
        raise HTTPException(502, "The speech provider rejected the request.") from None
    except ValueError:
        raise HTTPException(502, "Speech generation failed or exceeded the configured limit. You can retry.") from None
    record = _store(db, user, conv, raw, "assistant-speech.mp3", "audio/mpeg", "tts")
    _audit(db, user, "multimodal.audio.speech", entity_id=record.id, bytes_count=len(raw), provider="openai", fmt="mp3", redactions=len(redactions))
    return {"id": record.id, "filename": record.filename, "content_type": record.content_type,
            "size_bytes": record.size_bytes, "url": f"/api/multimodal/files/{record.id}"}


@router.post("/images/generate")
@limiter.limit(settings.rate_limit_chat)
async def generate_image(request: Request, payload: ImageGenerate, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    conv = _conversation(db, user, payload.conversation_id)
    api_key = _openai_key(db, user)
    if not api_key:
        raise HTTPException(503, "Image generation is unavailable: configure an OpenAI key and obtain organization external-AI consent.")
    # Calling this endpoint is the explicit user action; no silent paid-provider fallback exists.
    safe_prompt, redactions = redact(payload.prompt) if settings.ai_redaction_enabled else (payload.prompt, [])
    try:
        raw = await OPENAI_MULTIMODAL.generate_image(api_key=api_key, model=settings.multimodal_openai_image_model,
                                                    prompt=safe_prompt)
        if len(raw) > settings.multimodal_max_generated_bytes:
            raise ValueError("image response exceeds output limit")
    except MultimodalProviderError as exc:
        logger.warning("Image generation provider returned HTTP %s", exc.status_code)
        raise HTTPException(502, "The image provider rejected the generation request.") from None
    except ValueError:
        raise HTTPException(502, "Image generation failed, exceeded the configured limit or returned an invalid image. You can retry.") from None
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise HTTPException(502, "The image provider returned an unsupported image format.")
    record = _store(db, user, conv, raw, "generated-image.png", "image/png", "image_generation")
    _audit(db, user, "multimodal.image.generate", entity_id=record.id, bytes_count=len(raw), provider="openai", fmt="png", redactions=len(redactions))
    return {"id": record.id, "filename": record.filename, "content_type": record.content_type,
            "size_bytes": record.size_bytes, "url": f"/api/multimodal/files/{record.id}",
            "provider": "openai", "model": settings.multimodal_openai_image_model}


@router.post("/files")
@limiter.limit(settings.rate_limit_chat)
def create_file(request: Request, payload: FileCreate, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    conv = _conversation(db, user, payload.conversation_id)
    try:
        raw, mime, ext = render_file(payload.format, payload.content, "LogGuardianAI conversation export")
    except (ValueError, TypeError, ImportError):
        raise HTTPException(422, "The requested content could not be converted to that file format.") from None
    if len(raw) > settings.multimodal_max_generated_bytes:
        raise HTTPException(413, "Generated file exceeds the configured output limit.")
    filename = safe_filename(payload.filename, ext)
    record = _store(db, user, conv, raw, filename, mime, "export")
    _audit(db, user, "multimodal.file.create", entity_id=record.id, bytes_count=len(raw), fmt=ext)
    return {"id": record.id, "filename": record.filename, "content_type": record.content_type,
            "size_bytes": record.size_bytes, "url": f"/api/multimodal/files/{record.id}"}


@router.get("/files")
def list_generated_files(conversation_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    _conversation(db, user, conversation_id)
    query = db.query(GeneratedFile).filter(GeneratedFile.user_id == user.id,
                                           GeneratedFile.conversation_id == conversation_id)
    if user.organization_id is not None:
        query = query.filter(GeneratedFile.organization_id == user.organization_id)
    rows = query.order_by(GeneratedFile.created_at.desc()).limit(100).all()
    return [{"id": row.id, "filename": row.filename, "content_type": row.content_type,
             "size_bytes": row.size_bytes, "purpose": row.purpose,
             "created_at": row.created_at.isoformat() if row.created_at else None,
             "url": f"/api/multimodal/files/{row.id}"} for row in rows]


@router.get("/files/{file_id}")
def download_file(file_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    query = db.query(GeneratedFile).filter(GeneratedFile.id == file_id, GeneratedFile.user_id == user.id)
    if user.organization_id is not None:
        query = query.filter(GeneratedFile.organization_id == user.organization_id)
    record = query.first()
    if record is None:
        raise HTTPException(404, "Generated file not found")
    path = _file_path(record)
    _audit(db, user, "multimodal.file.download", entity_id=record.id, bytes_count=record.size_bytes, fmt=record.filename.rsplit(".", 1)[-1])
    return FileResponse(path, media_type=record.content_type, filename=record.filename,
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
