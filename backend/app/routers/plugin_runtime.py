"""Plugin runtime API: signed-package lifecycle, approvals and sandboxed execution.

Separate from the metadata-only ``/api/v1/plugins`` catalogue (which is unchanged and still never executes code).
Everything here is organisation-scoped through the authenticated user's ``organization_id``; lifecycle and
approval endpoints require an organisation administrator. All verification, isolation-gate and permission
enforcement lives in ``PluginRuntimeService`` (server side); this module only authenticates and translates errors.
The runtime is OFF by default and fails closed (503) until configured - see PLUGIN_RUNTIME_ARCHITECTURE.md.
"""
import json
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from app.plugins.errors import PluginSecurityError
from app.plugins.runtime.config import get_service
from app.plugins.runtime.errors import ServiceError
from app.plugins.runtime.service import MAX_PACKAGE_BYTES, Actor
from app.security import get_current_user_obj

router = APIRouter(prefix="/api/v1/plugin-runtime", tags=["plugin runtime"])


def _is_admin(user) -> bool:
    return str(getattr(user, "role", "")).lower() in {"admin", "super_admin", "org_admin"}


def _actor(user) -> Actor:
    org = getattr(user, "organization_id", None)
    if not isinstance(org, str) or not org.strip():
        raise HTTPException(403, "A valid organization membership is required")
    uid = str(getattr(user, "id", None) or getattr(user, "username", None) or getattr(user, "email", "unknown"))
    return Actor(org_id=org, user_id=uid, role="admin" if _is_admin(user) else "member", kind="user")


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    except PluginSecurityError as exc:
        raise HTTPException(422, "%s: %s" % (exc.code, str(exc)[:200])) from None


def _svc():
    """Service accessor that converts configuration/availability failures into clean HTTP errors."""
    try:
        return get_service()
    except ServiceError as exc:
        raise HTTPException(exc.status, str(exc)) from None
    except PluginSecurityError as exc:
        raise HTTPException(503, "plugin runtime is misconfigured: %s" % exc.code) from None


MAX_FORM_JSON_BYTES = 64 * 1024


def _json_field(raw: str, kind, name: str):
    if len(raw.encode("utf-8", "replace")) > MAX_FORM_JSON_BYTES:
        raise HTTPException(422, "%s is too large" % name)
    try:
        val = json.loads(raw)
    except ValueError:
        raise HTTPException(422, "%s must be valid JSON" % name) from None
    if not isinstance(val, kind):
        raise HTTPException(422, "%s has the wrong JSON type" % name)
    if kind is list and (len(val) > 64 or any(not isinstance(x, str) or not x or len(x) > 253 for x in val)):
        raise HTTPException(422, "%s must be a list of at most 64 non-empty strings" % name)
    return val


class ConfigBody(BaseModel):
    model_config = {"extra": "forbid"}
    config: dict = Field(default_factory=dict)


class ApproveBody(BaseModel):
    model_config = {"extra": "forbid"}
    granted_permissions: Optional[list[str]] = Field(default=None, max_length=64)
    granted_hosts: Optional[list[str]] = Field(default=None, max_length=64)


class DenyBody(BaseModel):
    model_config = {"extra": "forbid"}
    note: str = Field(default="", max_length=300)


class ExecuteRequest(BaseModel):
    input: dict = Field(default_factory=dict)
    approval_id: Optional[str] = Field(default=None, max_length=64)


@router.get("/status")
def runtime_status(user=Depends(get_current_user_obj)):
    actor = _actor(user)
    svc = _svc()
    rep = svc.gate.report()
    return {"backend": rep.backend, "available": rep.available, "isolation_verified": rep.isolation_verified,
            "mode": rep.mode, "failed_checks": rep.failed, "reason": rep.reason,
            "execution_policy": "Plugins run only inside a verified isolation boundary; otherwise execution is BLOCKED."}


@router.post("/probe")
def rerun_probe(user=Depends(get_current_user_obj)):
    actor = _actor(user)
    svc = _svc()
    if actor.role != "admin":
        raise HTTPException(403, "Organization administrator approval required")
    return svc.gate.report(force=True).to_dict()


@router.get("/installed")
def installed(user=Depends(get_current_user_obj)):
    actor = _actor(user)
    return {"plugins": _call(_svc().list_installed, actor)}


@router.get("/overview")
def overview(user=Depends(get_current_user_obj)):
    """Runtime/isolation-gate status, per-plugin verification + execution availability, pending counts."""
    return _call(_svc().overview, _actor(user))


@router.get("/failures")
def failures(limit: int = 50, user=Depends(get_current_user_obj)):
    return _call(_svc().failures, _actor(user), limit)


@router.post("/inspect")
async def inspect(package: UploadFile = File(...), user=Depends(get_current_user_obj)):
    """Verify an uploaded package and describe what it would be allowed to do. Never installs or runs anything."""
    actor = _actor(user)
    svc = _svc()
    data = await package.read(MAX_PACKAGE_BYTES + 1)
    return _call(svc.inspect_package, actor, data)


@router.post("/requests/install")
async def request_install(package: UploadFile = File(...), requested_permissions: str = Form("[]"),
                          requested_hosts: Optional[str] = Form(None), config: str = Form("{}"), user=Depends(get_current_user_obj)):
    actor = _actor(user)
    svc = _svc()
    data = await package.read(MAX_PACKAGE_BYTES + 1)
    perms = _json_field(requested_permissions, list, "requested_permissions")
    hosts = _json_field(requested_hosts, list, "requested_hosts") if requested_hosts else None
    return _call(svc.request_install, actor, data, perms, hosts, _json_field(config, dict, "config"))


@router.get("/requests")
def list_requests(status: Optional[str] = None, user=Depends(get_current_user_obj)):
    if status is not None and status not in {"pending", "approved", "denied", "expired", "cancelled", "failed"}:
        raise HTTPException(422, "unknown status filter")
    return {"requests": _call(_svc().list_requests, _actor(user), status)}


@router.post("/requests/{request_id}/approve")
def approve_request(request_id: str, body: Optional[ApproveBody] = None, user=Depends(get_current_user_obj)):
    body = body or ApproveBody()
    return _call(_svc().approve_request, _actor(user), request_id, body.granted_permissions, body.granted_hosts)


@router.post("/requests/{request_id}/deny")
def deny_request(request_id: str, body: Optional[DenyBody] = None, user=Depends(get_current_user_obj)):
    return _call(_svc().deny_request, _actor(user), request_id, (body or DenyBody()).note)


@router.post("/requests/{request_id}/cancel")
def cancel_request(request_id: str, user=Depends(get_current_user_obj)):
    return _call(_svc().cancel_request, _actor(user), request_id)


@router.get("/installed/{plugin_id}")
def installed_detail(plugin_id: str, user=Depends(get_current_user_obj)):
    return _call(_svc().detail, _actor(user), plugin_id)


@router.put("/{plugin_id}/config")
def configure(plugin_id: str, body: ConfigBody, user=Depends(get_current_user_obj)):
    return _call(_svc().configure, _actor(user), plugin_id, body.config)


@router.post("/install")
async def install(package: UploadFile = File(...), granted_permissions: str = Form("[]"),
                  granted_hosts: Optional[str] = Form(None), config: str = Form("{}"), user=Depends(get_current_user_obj)):
    actor = _actor(user)
    data = await package.read(MAX_PACKAGE_BYTES + 1)
    perms = _json_field(granted_permissions, list, "granted_permissions")
    hosts = _json_field(granted_hosts, list, "granted_hosts") if granted_hosts else None
    cfg = _json_field(config, dict, "config")
    return _call(_svc().install, actor, data, perms, hosts, cfg)


@router.post("/{plugin_id}/update")
async def update(plugin_id: str, package: UploadFile = File(...), granted_permissions: str = Form("[]"),
                 granted_hosts: Optional[str] = Form(None), config: str = Form("{}"), user=Depends(get_current_user_obj)):
    actor = _actor(user)
    data = await package.read(MAX_PACKAGE_BYTES + 1)
    return _call(_svc().update, actor, plugin_id, data, _json_field(granted_permissions, list, "granted_permissions"),
                 _json_field(granted_hosts, list, "granted_hosts") if granted_hosts else None, _json_field(config, dict, "config"))


@router.post("/{plugin_id}/enable")
def enable(plugin_id: str, user=Depends(get_current_user_obj)):
    return _call(_svc().enable, _actor(user), plugin_id)


@router.post("/{plugin_id}/disable")
def disable(plugin_id: str, user=Depends(get_current_user_obj)):
    return _call(_svc().disable, _actor(user), plugin_id)


@router.post("/{plugin_id}/rollback")
def rollback(plugin_id: str, user=Depends(get_current_user_obj)):
    return _call(_svc().rollback, _actor(user), plugin_id)


@router.delete("/{plugin_id}")
def uninstall(plugin_id: str, user=Depends(get_current_user_obj)):
    return _call(_svc().uninstall, _actor(user), plugin_id)


@router.get("/{plugin_id}/versions")
def versions(plugin_id: str, user=Depends(get_current_user_obj)):
    return {"versions": _call(_svc().versions, _actor(user), plugin_id)}


@router.get("/{plugin_id}/logs")
def logs(plugin_id: str, user=Depends(get_current_user_obj)):
    return {"executions": _call(_svc().logs, _actor(user), plugin_id)}


@router.post("/{plugin_id}/tools/{tool}/execute")
def execute(plugin_id: str, tool: str, body: ExecuteRequest, user=Depends(get_current_user_obj)):
    return _call(_svc().execute, _actor(user), plugin_id, tool, body.input, body.approval_id)


@router.get("/approvals")
def approvals(status: Optional[str] = None, user=Depends(get_current_user_obj)):
    return {"approvals": _call(_svc().list_approvals, _actor(user), status)}


@router.post("/approvals/{approval_id}/approve")
def approve(approval_id: str, user=Depends(get_current_user_obj)):
    return _call(_svc().approve, _actor(user), approval_id)


@router.post("/approvals/{approval_id}/deny")
def deny(approval_id: str, user=Depends(get_current_user_obj)):
    return _call(_svc().deny, _actor(user), approval_id)


@router.get("/audit")
def audit(plugin_id: Optional[str] = None, user=Depends(get_current_user_obj)):
    return {"events": _call(_svc().audit_events, _actor(user), plugin_id)}
