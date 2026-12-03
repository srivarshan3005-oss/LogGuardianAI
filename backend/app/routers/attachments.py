"""File attachments for the universal chat (Milestone 2).

Upload pipeline:  size/quota checks -> stream to a random name under upload_dir ->
type check (extension + magic bytes) -> extraction in an isolated worker process ->
row saved. Anything that fails removes the stored bytes. Files are only ever served
back to their owner, as a download (never rendered inline).
"""
from __future__ import annotations

import hashlib
import logging

import anyio
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
import csv
import io
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import ChatAttachment
from app.rate_limit import limiter
from app.schemas_chat import AttachmentOut, AttachmentSearchHit, AttachmentTextOut
from app.security import get_current_user_obj
from app.services import chat_attachments as store
from app.services import chat_conversations as convs
from app.services import security_audit
from app.services.file_intel import detect as det
from app.services.file_intel import retrieval
from app.services.file_intel.extract import ExtractionBusy, extract_file
from app.services.file_intel.extractors import ExtractionError

logger = logging.getLogger("logguardian.fileintel")
router = APIRouter(tags=["attachments"])
_CHUNK = 1024 * 1024
_ENVELOPE = 1024 * 1024          # allowance for multipart framing on top of the file itself


def _att_or_404(db: Session, user, attachment_id: str) -> ChatAttachment:
    att = store.get_attachment(db, user, attachment_id)
    if att is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Attachment not found")
    return att


@router.post("/api/conversations/{conversation_id}/attachments", response_model=AttachmentOut, status_code=status.HTTP_201_CREATED)
@limiter.limit(settings.rate_limit_upload)
async def upload_attachment(request: Request, conversation_id: str, file: UploadFile = File(...),
                            db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    conv = convs.get_conversation(db, user, conversation_id)
    if conv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")

    # Refuse oversized bodies up front (Starlette spools multipart to disk before this handler
    # runs, so an unbounded body must not be accepted). A reverse proxy should also cap body size.
    declared = request.headers.get("content-length")
    if declared is None:
        raise HTTPException(status.HTTP_411_LENGTH_REQUIRED, "Content-Length is required for uploads.")
    if not declared.isdigit() or int(declared) > settings.upload_max_bytes + _ENVELOPE:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                            f"File is too large (limit {settings.upload_max_bytes // 1048576} MB).")
    if store.count_for_conversation(db, conv) >= settings.attachments_per_conversation:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"A conversation can hold at most {settings.attachments_per_conversation} files. Delete one first.")
    if store.user_usage_bytes(db, user) + int(declared) > settings.upload_user_quota_bytes:
        raise HTTPException(status.HTTP_409_CONFLICT, "Your upload storage quota is full. Delete some attachments first.")

    display_name = det.sanitize_filename(file.filename)
    storage_name = store.new_storage_name()
    path = store.path_for(storage_name)
    size, digest = 0, hashlib.sha256()
    try:
        with open(path, "wb") as out:
            while chunk := await file.read(_CHUNK):
                size += len(chunk)
                if size > settings.upload_max_bytes:
                    raise det.RejectedUpload(f"File is too large (limit {settings.upload_max_bytes // 1048576} MB).", 413)
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            raise det.RejectedUpload("The file is empty.", 422)
        detected = det.detect(str(path), display_name)
        if detected.kind == "image" and size > settings.upload_max_image_bytes:
            raise det.RejectedUpload(f"Images can be at most {settings.upload_max_image_bytes // 1048576} MB.", 413)
        try:
            extraction = await anyio.to_thread.run_sync(extract_file, detected.kind, str(path))
        except ExtractionBusy as exc:        # transient capacity limit, not a problem with the file: 503, not 422
            raise det.RejectedUpload(str(exc), 503) from None
        except ExtractionError as exc:
            raise det.RejectedUpload(str(exc), 422) from None
    except det.RejectedUpload as exc:
        store.delete_files([storage_name])
        security_audit.record_file_event(db, user=user, action="file.reject", entity_id=None,
                                         details={"filename": display_name, "size_bytes": size, "reason": exc.message})
        raise HTTPException(exc.status, exc.message,
                            headers={"Retry-After": "10"} if exc.status == 503 else None) from None
    except Exception:
        store.delete_files([storage_name])
        logger.exception("upload failed")
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "The upload could not be processed.") from None

    att = ChatAttachment(
        organization_id=user.organization_id, user_id=user.id, conversation_id=conv.id, filename=display_name,
        kind=detected.kind, content_type=detected.content_type, size_bytes=size, sha256=digest.hexdigest(),
        storage_name=storage_name, extracted_text=extraction.text, text_chars=len(extraction.text),
        page_count=extraction.page_count, truncated=extraction.truncated, warnings=extraction.warnings, meta=extraction.meta,
    )
    db.add(att)
    db.commit()
    db.refresh(att)
    security_audit.record_file_event(db, user=user, action="file.upload", entity_id=att.id,
                                     details={"filename": display_name, "kind": att.kind, "size_bytes": size,
                                              "text_chars": att.text_chars, "warnings": len(att.warnings)})
    return att


@router.get("/api/conversations/{conversation_id}/attachments", response_model=list[AttachmentOut])
def list_attachments(conversation_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    conv = convs.get_conversation(db, user, conversation_id)
    if conv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return store.list_for_conversation(db, conv)


@router.get("/api/attachments/{attachment_id}", response_model=AttachmentOut)
def get_attachment(attachment_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    return _att_or_404(db, user, attachment_id)


@router.get("/api/attachments/{attachment_id}/text", response_model=AttachmentTextOut)
def attachment_text(attachment_id: str, offset: int = Query(default=0, ge=0), limit: int = Query(default=20000, ge=1, le=50000),
                    db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """What the assistant can see of this file (extracted text), for transparency."""
    att = _att_or_404(db, user, attachment_id)
    return AttachmentTextOut(id=att.id, filename=att.filename, total_chars=att.text_chars, offset=offset, limit=limit,
                             text=(att.extracted_text or "")[offset:offset + limit])


@router.get("/api/attachments/{attachment_id}/search", response_model=list[AttachmentSearchHit])
def search_attachment(attachment_id: str, q: str = Query(min_length=1, max_length=200), limit: int = Query(default=8, ge=1, le=25),
                      db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    att = _att_or_404(db, user, attachment_id)
    return retrieval.search_attachment(att, q, limit)


@router.get("/api/conversations/{conversation_id}/attachments/search", response_model=list[AttachmentSearchHit])
def search_conversation_attachments(conversation_id: str, q: str = Query(min_length=1, max_length=200),
                                    limit: int = Query(default=20, ge=1, le=50),
                                    db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Search every attachment in this owned conversation and retain source labels."""
    conv = convs.get_conversation(db, user, conversation_id)
    if conv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    hits = []
    for att in store.list_for_conversation(db, conv):
        for hit in retrieval.search_attachment(att, q, limit=min(limit, 10)):
            hits.append(hit)
    return sorted(hits, key=lambda item: item.get("score", 0), reverse=True)[:limit]


@router.get("/api/attachments/{attachment_id}/tables/{table_index}.csv")
def download_extracted_table(attachment_id: str, table_index: int,
                             db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    """Export one extracted PDF table as CSV; the source attachment remains unchanged."""
    att = _att_or_404(db, user, attachment_id)
    tables = (att.meta or {}).get("tables", [])
    if table_index < 0 or table_index >= len(tables):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Extracted table not found")
    rows = tables[table_index].get("rows", [])
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerows(rows)
    payload = io.BytesIO(output.getvalue().encode("utf-8-sig"))
    security_audit.record_file_event(db, user=user, action="file.table_export", entity_id=att.id,
                                     details={"table_index": table_index, "rows": len(rows)})
    return StreamingResponse(payload, media_type="text/csv; charset=utf-8",
                              headers={"Content-Disposition": f'attachment; filename="table-{table_index + 1}.csv"',
                                       "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


@router.get("/api/attachments/{attachment_id}/download")
def download_attachment(attachment_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    att = _att_or_404(db, user, attachment_id)
    try:
        path = store.path_for(att.storage_name)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File is no longer available") from None
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "File is no longer available")
    security_audit.record_file_event(db, user=user, action="file.download", entity_id=att.id, details={"filename": att.filename})
    return FileResponse(path, media_type="application/octet-stream", filename=att.filename, content_disposition_type="attachment",
                        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


@router.delete("/api/attachments/{attachment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_attachment(attachment_id: str, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    att = _att_or_404(db, user, attachment_id)
    details = {"filename": att.filename, "kind": att.kind}
    store.delete_attachment(db, att)
    security_audit.record_file_event(db, user=user, action="file.delete", entity_id=attachment_id, details=details)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
