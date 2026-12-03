"""Authenticated, stateless website builder API. Output is returned, never stored on the server."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from fastapi.responses import Response

from app.config import settings
from app.database import get_db
from app.models import AuditLog
from app.rate_limit import limiter
from app.security import get_current_user_obj
from app.services import website_ai, website_vite
from app.services import website_builder as svc

router = APIRouter(prefix="/api/v1/website-builder", tags=["website builder"])


def _build(spec: svc.SiteSpec):
    try:
        files = svc.generate(spec)
    except ValueError as e:
        raise HTTPException(413, str(e)) from None
    return files, svc.validate(files)


@router.post("/generate")
@limiter.limit(settings.rate_limit_upload)
def generate(request: Request, spec: svc.SiteSpec, user=Depends(get_current_user_obj)):
    files, validation = _build(spec)
    return {"files": [{"path": p, "bytes": len(c.encode()), "content": c} for p, c in sorted(files.items())],
            "validation": validation,
            "method": "Template-based generation from your spec; no AI model or compile step was used."}


@router.post("/download")
@limiter.limit(settings.rate_limit_upload)
def download(request: Request, spec: svc.SiteSpec, user=Depends(get_current_user_obj)):
    files, validation = _build(spec)
    if not validation["valid"]:
        raise HTTPException(422, "Generated site failed validation: " + "; ".join(validation["problems"][:5]))
    return Response(svc.to_zip(files), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="site.zip"',
                             "X-Content-Type-Options": "nosniff"})


class DraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=3, max_length=website_ai.MAX_PROMPT_CHARS)
    provider: str | None = Field(default=None, max_length=40)
    model: str | None = Field(default=None, max_length=120)


@router.get("/capabilities")
def capabilities(user=Depends(get_current_user_obj)):
    return {"static_template": {"available": True, "method": "deterministic template generation; no compile step"},
            "vite_react_build": website_vite.toolchain_status(),
            "ai_draft": {"available": True, "method": "an LLM proposes a spec that must pass strict validation; "
                                                      "it never writes HTML/JS/CSS. Needs a configured model provider."}}


@router.post("/draft")
@limiter.limit(settings.rate_limit_chat)
async def draft(request: Request, body: DraftRequest, db: Session = Depends(get_db), user=Depends(get_current_user_obj)):
    result = await website_ai.draft(db, user, body.prompt, provider=body.provider or None, model=body.model or None)
    db.add(AuditLog(organization_id=user.organization_id, actor_user_id=user.id, action="website_builder.draft",
                    entity_type="website_builder", entity_id=None,
                    details={"available": result["available"], "valid": result.get("valid"), "provider": result.get("provider"),
                             "external": result.get("external", False), "attempts": result.get("attempts"),
                             "prompt_chars": len(body.prompt)}))
    db.commit()
    return result


def _vite_build(spec: svc.SiteSpec) -> dict:
    try:
        return website_vite.build(spec)
    except website_vite.BuildError as e:
        raise HTTPException(e.status, e.message + (" " + e.detail if e.detail else "")) from None


@router.post("/build")
@limiter.limit("6/minute")
def build(request: Request, spec: svc.SiteSpec, user=Depends(get_current_user_obj)):
    """Real Vite + React production build of the spec, validated afterwards. Returns file list and validation."""
    r = _vite_build(spec)
    return {"files": [{"path": p, "bytes": len(c)} for p, c in sorted(r["files"].items())],
            "validation": r["validation"], "build": r["build"],
            "method": "Vite + React production build of your spec, then validated. Served over http(s), the React layer runs; "
                      "the pre-rendered HTML is readable without JavaScript."}


@router.post("/build/download")
@limiter.limit("6/minute")
def build_download(request: Request, spec: svc.SiteSpec, user=Depends(get_current_user_obj)):
    r = _vite_build(spec)
    if not r["validation"]["valid"]:
        raise HTTPException(422, "Built site failed validation: " + "; ".join(r["validation"]["problems"][:5]))
    files = dict(r["files"])
    files["README.md"] = (f"# {spec.site_title}\n\nProduction build (Vite + React). Serve this folder with any static web server "
                          "(for example `python -m http.server`). The pages are readable without JavaScript; opening index.html "
                          "straight from disk (file://) shows that readable version because browsers block module scripts there.\n").encode()
    return Response(svc.to_zip({k: v for k, v in files.items()}), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="site-vite.zip"', "X-Content-Type-Options": "nosniff"})
