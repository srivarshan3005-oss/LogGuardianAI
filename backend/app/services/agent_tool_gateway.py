"""Secure opt-in gateway for registered plugin tools used by server-side agents.

The gateway never accepts an agent identity from request JSON. Agent credentials are
random, stored as hashes, organization-scoped, and issued only by a human administrator.
Every action requires a separate human approval and an exact canonical input hash.
"""
from __future__ import annotations
import asyncio, hashlib, hmac, json, secrets, uuid, logging
from datetime import datetime, timedelta
from sqlalchemy.exc import IntegrityError
from app.database import SessionLocal
from app.models_plugin import AgentToolRegistration, AgentPrincipalRecord, AgentActionApproval, AgentGatewayAudit
from app.plugins.runtime.service import Actor
from app.plugins.runtime.config import get_service
from app.plugins.runtime.errors import ServiceError

MAX_AGENT_INPUT_BYTES = 8192
APPROVAL_TTL_SECONDS = 600
MAX_ACTIONS_PER_PRINCIPAL_PER_MINUTE = 20
logger = logging.getLogger("logguardian.agent_tool_gateway")

def canonical_input(value: dict) -> tuple[str, str]:
    if not isinstance(value, dict):
        raise ServiceError("tool input must be a JSON object", 422)
    try:
        raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
        encoded = raw.encode("utf-8")
    except (TypeError, ValueError, UnicodeError):
        raise ServiceError("tool input must be canonical JSON", 422) from None
    if len(encoded) > MAX_AGENT_INPUT_BYTES:
        raise ServiceError("canonical tool input exceeds the 8 KB limit", 413)
    return raw, hashlib.sha256(encoded).hexdigest()

def tool_definition_hash(tool: dict) -> str:
    """SHA-256 of the canonical (sorted, compact, finite-only) tool definition."""
    raw = json.dumps(tool, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def live_binding(detail: dict, tool_name: str):
    """Binding of the plugin tool as it is verified *right now*, or None.

    None means the plugin is not enabled, not freshly verified, or no longer
    declares the tool. Every caller must treat None as "block".
    """
    if detail.get("status") != "enabled" or (detail.get("verification") or {}).get("status") != "verified":
        return None
    tool = next((t for t in ((detail.get("manifest") or {}).get("tools") or [])
                 if t.get("name") == tool_name), None)
    if tool is None or not detail.get("active_version") or not detail.get("package_sha256"):
        return None
    return {"version": detail["active_version"], "package_sha256": detail["package_sha256"],
            "tool_definition_sha256": tool_definition_hash(tool)}


def binding_matches(reg, live) -> bool:
    """True only if the registration was bound AND still equals the live package/tool."""
    if not live or not (reg.plugin_version and reg.package_sha256 and reg.tool_definition_sha256):
        return False  # unbound legacy row or unverifiable plugin: fail closed
    return (hmac.compare_digest(reg.plugin_version, live["version"])
            and hmac.compare_digest(reg.package_sha256, live["package_sha256"])
            and hmac.compare_digest(reg.tool_definition_sha256, live["tool_definition_sha256"]))


def _audit(db, org, principal, actor, action, plugin=None, tool=None, approval=None, detail=None):
    db.add(AgentGatewayAudit(id="aga_" + uuid.uuid4().hex, organization_id=org,
        principal_id=principal, actor_id=str(actor), action=action, plugin_id=plugin,
        tool_name=tool, approval_id=approval,
        detail_json=json.dumps(detail or {}, sort_keys=True, separators=(",", ":"))))

def issue_principal(db, user, name: str):
    if user.role != "admin" or not user.organization_id:
        raise ServiceError("organization administrator required", 403)
    if not isinstance(name, str) or not name.strip() or len(name) > 80 or name.strip().startswith("__internal__"):
        raise ServiceError("principal name must be 1-80 characters and cannot use the reserved internal prefix", 422)
    token = secrets.token_urlsafe(40)
    row = AgentPrincipalRecord(id="agp_" + uuid.uuid4().hex, organization_id=user.organization_id,
        name=name.strip(), token_hash=hashlib.sha256(token.encode()).hexdigest(),
        status="active", created_by=user.id)
    db.add(row)
    _audit(db, user.organization_id, row.id, user.id, "principal_issued")
    try: db.commit()
    except Exception:
        db.rollback()
        raise ServiceError("principal issuance could not be audited", 503) from None
    return {"principal_id": row.id, "name": row.name, "token": token,
            "warning": "This credential is shown once. Store it securely; it cannot be retrieved."}

def list_principals(db, user):
    if user.role != "admin" or not user.organization_id:
        raise ServiceError("organization administrator required", 403)
    return [{"id":r.id,"name":r.name,"status":r.status,"created_at":r.created_at.isoformat() if r.created_at else None}
            for r in db.query(AgentPrincipalRecord).filter_by(organization_id=user.organization_id)
            .order_by(AgentPrincipalRecord.created_at.desc()).all()]

def suspend_principal(db, user, principal_id):
    if user.role != "admin" or not user.organization_id:
        raise ServiceError("organization administrator required", 403)
    row=db.query(AgentPrincipalRecord).filter_by(id=principal_id,organization_id=user.organization_id).first()
    if not row: raise ServiceError("principal not found",404)
    row.status="suspended"
    _audit(db,user.organization_id,row.id,user.id,"principal_suspended")
    try: db.commit()
    except Exception:
        db.rollback(); raise ServiceError("principal suspension audit failed",503) from None
    return {"principal_id":row.id,"status":"suspended"}

def resolve_principal(db, token):
    if not isinstance(token, str) or not 20 <= len(token) <= 256:
        raise ServiceError("agent principal authentication required", 401)
    row = db.query(AgentPrincipalRecord).filter(
        AgentPrincipalRecord.token_hash == hashlib.sha256(token.encode()).hexdigest(),
        AgentPrincipalRecord.status == "active").first()
    if not row: raise ServiceError("agent principal authentication failed", 401)
    return row

def register_tool(db, user, plugin_id, tool_name):
    if user.role != "admin" or not user.organization_id:
        raise ServiceError("organization administrator required", 403)
    if not plugin_id or len(plugin_id) > 64 or not tool_name or len(tool_name) > 64:
        raise ServiceError("invalid plugin or tool identifier", 422)
    from app.plugins.runtime.config import get_service
    from app.plugins.runtime.service import Actor
    actor = Actor(org_id=user.organization_id, user_id=user.id, role="admin", kind="user")
    detail = get_service().detail(actor, plugin_id)
    binding = live_binding(detail, tool_name)
    if binding is None:
        raise ServiceError("tool is not present in a currently enabled, freshly verified installed package", 404)
    row = db.query(AgentToolRegistration).filter_by(
        organization_id=user.organization_id, plugin_id=plugin_id, tool_name=tool_name).first()
    if row:
        row.enabled = "true"; row.registered_by = user.id; row.updated_at = datetime.utcnow()
    else:
        row = AgentToolRegistration(id="agt_" + uuid.uuid4().hex, organization_id=user.organization_id,
            plugin_id=plugin_id, tool_name=tool_name, enabled="true", registered_by=user.id)
        db.add(row)
    row.plugin_version = binding["version"]
    row.package_sha256 = binding["package_sha256"]
    row.tool_definition_sha256 = binding["tool_definition_sha256"]
    _audit(db, user.organization_id, None, user.id, "tool_registered", plugin_id, tool_name,
           detail={"version": binding["version"], "package_sha256": binding["package_sha256"],
                   "tool_definition_sha256": binding["tool_definition_sha256"]})
    try: db.commit()
    except Exception:
        db.rollback(); raise ServiceError("registration audit failed; registration blocked", 503) from None
    return {"id": row.id, "plugin_id": plugin_id, "tool_name": tool_name, "enabled": True,
            "plugin_version": binding["version"], "package_sha256": binding["package_sha256"],
            "tool_definition_sha256": binding["tool_definition_sha256"]}

def discover_tools(db, principal):
    """Return only explicitly registered tools whose installed package is freshly verified and enabled."""
    active=db.query(AgentPrincipalRecord).filter_by(id=principal.id,
        organization_id=principal.organization_id,status="active").first()
    if not active: raise ServiceError("agent principal is suspended or unavailable",403)
    rows=db.query(AgentToolRegistration).filter_by(organization_id=principal.organization_id,
        enabled="true").order_by(AgentToolRegistration.created_at.desc()).limit(200).all()
    actor=Actor(org_id=principal.organization_id,user_id="agent:"+principal.id,role="member",kind="user")
    found=[]
    for row in rows:
        try:
            detail=get_service().detail(actor,row.plugin_id)
            if binding_matches(row, live_binding(detail, row.tool_name)):
                found.append({"plugin_id":row.plugin_id,"tool_name":row.tool_name,
                              "version":detail.get("active_version")})
        except Exception:
            # A failed verification must never turn into a discoverable tool.
            continue
    return found

def list_tools(db, org):
    return [{"id":r.id,"plugin_id":r.plugin_id,"tool_name":r.tool_name,"enabled":r.enabled=="true"}
            for r in db.query(AgentToolRegistration).filter_by(organization_id=org).order_by(AgentToolRegistration.created_at.desc()).all()]

def set_tool_enabled(db, user, registration_id, enabled):
    if user.role != "admin" or not user.organization_id: raise ServiceError("organization administrator required",403)
    row=db.query(AgentToolRegistration).filter_by(id=registration_id,organization_id=user.organization_id).first()
    if not row: raise ServiceError("registration not found",404)
    row.enabled="true" if enabled else "false"
    _audit(db,user.organization_id,None,user.id,"tool_enabled" if enabled else "tool_suspended",row.plugin_id,row.tool_name)
    try: db.commit()
    except Exception: db.rollback(); raise ServiceError("registration audit failed",503) from None
    return {"id":row.id,"enabled":enabled}

def get_internal_principal(db, organization_id: str, agent_name: str):
    """Create/resolve a non-exported server principal for trusted orchestration code."""
    if not organization_id or not agent_name or len(agent_name) > 80:
        raise ServiceError("invalid internal agent identity", 422)
    name = "__internal__" + agent_name
    row = db.query(AgentPrincipalRecord).filter_by(organization_id=organization_id, name=name).first()
    if row and row.created_by != "system":
        raise ServiceError("reserved internal principal identity collision", 409)
    if row and row.status == "active": return row
    if row: raise ServiceError("internal agent principal is suspended", 403)
    row = AgentPrincipalRecord(id="agp_" + uuid.uuid4().hex, organization_id=organization_id,
        name=name, token_hash=hashlib.sha256(secrets.token_bytes(48)).hexdigest(),
        status="active", created_by="system")
    db.add(row)
    try:
        _audit(db, organization_id, row.id, "system", "internal_principal_created")
        db.commit()
    except Exception:
        db.rollback(); raise ServiceError("internal principal creation audit failed", 503) from None
    return row


def expire_pending_approvals(db) -> int:
    now=datetime.utcnow()
    rows=db.query(AgentActionApproval).filter(AgentActionApproval.status=="pending",
        AgentActionApproval.expires_at<=now).all()
    expired_count=0
    for row in rows:
        changed=db.query(AgentActionApproval).filter_by(id=row.id,
            organization_id=row.organization_id,status="pending").filter(
            AgentActionApproval.expires_at<=now).update({
                AgentActionApproval.status:"expired",AgentActionApproval.input_json:None
            },synchronize_session=False)
        if changed:
            _audit(db,row.organization_id,row.principal_id,"system","approval_expired",
                   row.plugin_id,row.tool_name,row.id)
            expired_count += 1
    try: db.commit()
    except Exception:
        db.rollback(); raise ServiceError("approval expiry audit unavailable",503) from None
    return expired_count

async def agent_approval_expiry_loop(interval_seconds: int = 30):
    """Background TTL purge; DB compare-and-swap prevents duplicate expiry events across workers."""
    while True:
        db=SessionLocal()
        try:
            expire_pending_approvals(db)
        except Exception:
            logger.exception("agent approval expiry sweep failed; expired inputs remain non-executable")
        finally:
            db.close()
        await asyncio.sleep(max(5, min(int(interval_seconds), 300)))


def request_action(db, principal, plugin_id, tool_name, tool_input, initiated_by=None):
    raw, digest = canonical_input(tool_input)
    expire_pending_approvals(db)
    principal=db.query(AgentPrincipalRecord).filter_by(id=principal.id,
        organization_id=principal.organization_id,status="active").with_for_update().first()
    if not principal: raise ServiceError("agent principal is suspended or unavailable",403)
    reg=db.query(AgentToolRegistration).filter_by(organization_id=principal.organization_id,
        plugin_id=plugin_id,tool_name=tool_name,enabled="true").with_for_update().first()
    if not reg: raise ServiceError("tool is not registered and enabled for this organization",403)
    # Re-validate live installed state and tool definition on every request.
    actor=Actor(org_id=principal.organization_id,user_id="agent:"+principal.id,role="member",kind="user")
    detail=get_service().detail(actor,plugin_id)
    live=live_binding(detail,tool_name)
    if live is None:
        raise ServiceError("plugin is not enabled and freshly verified, or the tool is unavailable",403)
    if not binding_matches(reg,live):
        raise ServiceError("tool registration no longer matches the installed package; an administrator must re-register it",409)
    now=datetime.utcnow()
    recent=db.query(AgentGatewayAudit).filter_by(organization_id=principal.organization_id,
        principal_id=principal.id,action="approval_requested").filter(
        AgentGatewayAudit.created_at>=now-timedelta(minutes=1)).count()
    if recent >= MAX_ACTIONS_PER_PRINCIPAL_PER_MINUTE:
        raise ServiceError("agent principal action budget exceeded",429)
    # The pending-only unique index and the principal row lock close duplicate races.
    existing=db.query(AgentActionApproval).filter_by(organization_id=principal.organization_id,
        principal_id=principal.id,plugin_id=plugin_id,tool_name=tool_name,input_sha256=digest,status="pending").filter(
        AgentActionApproval.expires_at>now).first()
    if existing:
        if initiated_by and existing.initiated_by and existing.initiated_by!=initiated_by:
            # Sharing another human's pending request would let the second human
            # request-then-approve the same action.
            raise ServiceError("an identical action is already pending, initiated by another user",409)
        try:
            _audit(db,principal.organization_id,principal.id,"agent:"+principal.id,"approval_deduplicated",plugin_id,tool_name,existing.id)
            db.commit()
        except Exception:
            db.rollback(); raise ServiceError("write-ahead audit unavailable; action blocked",503) from None
        return {"status":"approval_required","approval_id":existing.id,"expires_at":existing.expires_at.isoformat(),"deduplicated":True}
    aid="aap_"+uuid.uuid4().hex
    row=AgentActionApproval(id=aid,organization_id=principal.organization_id,principal_id=principal.id,
        requested_by="agent:"+principal.id,initiated_by=initiated_by,plugin_id=plugin_id,tool_name=tool_name,input_json=raw,
        input_sha256=digest,package_sha256=live["package_sha256"],
        tool_definition_sha256=live["tool_definition_sha256"],status="pending",expires_at=now+timedelta(seconds=APPROVAL_TTL_SECONDS))
    db.add(row)
    try:
        _audit(db,principal.organization_id,principal.id,"agent:"+principal.id,"approval_requested",plugin_id,tool_name,aid,{"input_sha256":digest})
        db.commit()
    except IntegrityError:
        db.rollback()
        # Partial unique index closes the concurrent duplicate-request race.
        winner=db.query(AgentActionApproval).filter_by(organization_id=principal.organization_id,
            principal_id=principal.id,plugin_id=plugin_id,tool_name=tool_name,input_sha256=digest,
            status="pending").filter(AgentActionApproval.expires_at>now).first()
        if winner:
            try:
                _audit(db,principal.organization_id,principal.id,"agent:"+principal.id,"approval_deduplicated",
                       plugin_id,tool_name,winner.id)
                db.commit()
            except Exception:
                db.rollback(); raise ServiceError("write-ahead audit unavailable; action blocked",503) from None
            return {"status":"approval_required","approval_id":winner.id,"expires_at":winner.expires_at.isoformat(),"deduplicated":True}
        raise ServiceError("approval request could not be safely recorded",503) from None
    except Exception:
        db.rollback(); raise ServiceError("write-ahead audit unavailable; action blocked",503) from None
    return {"status":"approval_required","approval_id":aid,"input":tool_input,
            "input_sha256":digest,"expires_at":row.expires_at.isoformat(),
            "message":"A human organization administrator must approve this exact input."}

def list_approvals(db, user, status="pending"):
    if user.role!="admin" or not user.organization_id: raise ServiceError("organization administrator required",403)
    expire_pending_approvals(db)
    q=db.query(AgentActionApproval).filter_by(organization_id=user.organization_id)
    if status: q=q.filter_by(status=status)
    return [{"id":r.id,"principal_id":r.principal_id,"plugin_id":r.plugin_id,"tool_name":r.tool_name,
        "input":json.loads(r.input_json) if r.input_json else None,
        "canonical_input":r.input_json,"input_sha256":r.input_sha256,
        "status":r.status,"expires_at":r.expires_at.isoformat(),"requested_by":r.requested_by}
        for r in q.order_by(AgentActionApproval.created_at.desc()).limit(200).all()]

def decide_approval(db, user, approval_id, decision):
    if user.role!="admin" or not user.organization_id: raise ServiceError("human organization administrator required",403)
    row=db.query(AgentActionApproval).filter_by(id=approval_id,organization_id=user.organization_id).with_for_update().first()
    if not row: raise ServiceError("approval not found",404)
    principal_record=db.query(AgentPrincipalRecord).filter_by(id=row.principal_id,organization_id=user.organization_id).first()
    if row.requested_by==user.id or row.initiated_by==user.id or (principal_record and principal_record.created_by==user.id):
        raise ServiceError("the requesting/initiating user or agent principal owner cannot approve this action",403)
    now=datetime.utcnow()
    if row.status!="pending" or row.expires_at<=now:
        if row.status=="pending":
            row.status="expired"; row.input_json=None
            _audit(db,user.organization_id,row.principal_id,"system","approval_expired",row.plugin_id,row.tool_name,row.id)
            try: db.commit()
            except Exception:
                db.rollback(); raise ServiceError("approval expiry audit unavailable",503) from None
        raise ServiceError("approval is no longer pending or has expired",409)
    changed=db.query(AgentActionApproval).filter_by(id=approval_id,
        organization_id=user.organization_id,status="pending").filter(
        AgentActionApproval.expires_at>now).update({
            AgentActionApproval.status:decision,
            AgentActionApproval.decided_by:user.id,
            AgentActionApproval.decided_at:now,
            AgentActionApproval.input_json:None,
        },synchronize_session=False)
    if changed != 1:
        db.rollback()
        raise ServiceError("approval decision lost a concurrency race",409)
    try:
        _audit(db,user.organization_id,row.principal_id,user.id,"approval_"+decision,row.plugin_id,row.tool_name,row.id)
        db.commit()
    except Exception:
        db.rollback(); raise ServiceError("approval decision could not be audited",503) from None
    return {"approval_id":row.id,"status":decision,"input_purged":True}

def _revalidate_binding(db, principal, reg, approval, plugin_id, tool_name):
    """Block execution unless the live verified package still equals what was registered
    AND what was in force when this exact action was requested."""
    read_actor=Actor(org_id=principal.organization_id,user_id="agent:"+principal.id,role="member",kind="user")
    try:
        live=live_binding(get_service().detail(read_actor,plugin_id),tool_name)
    except Exception:
        live=None
    ok = binding_matches(reg,live) and bool(approval.package_sha256 and approval.tool_definition_sha256) \
        and hmac.compare_digest(approval.package_sha256,live["package_sha256"]) \
        and hmac.compare_digest(approval.tool_definition_sha256,live["tool_definition_sha256"])
    if ok: return
    try:
        _audit(db,principal.organization_id,principal.id,"agent:"+principal.id,"execution_blocked_binding_mismatch",
               plugin_id,tool_name,approval.id)
        db.commit()
    except Exception:
        db.rollback()
    raise ServiceError("plugin version, package or tool definition changed since registration/approval; execution blocked",409)


def execute_approved(db, principal, approval_id, plugin_id, tool_name, tool_input, runtime_approval_id=None):
    raw,digest=canonical_input(tool_input)
    principal=db.query(AgentPrincipalRecord).filter_by(id=principal.id,
        organization_id=principal.organization_id,status="active").with_for_update().first()
    if not principal: raise ServiceError("agent principal is suspended or unavailable",403)
    reg=db.query(AgentToolRegistration).filter_by(organization_id=principal.organization_id,
        plugin_id=plugin_id,tool_name=tool_name,enabled="true").with_for_update().first()
    if not reg: raise ServiceError("tool registration is suspended",403)
    now=datetime.utcnow()
    row=db.query(AgentActionApproval).filter_by(id=approval_id,organization_id=principal.organization_id,
        principal_id=principal.id,plugin_id=plugin_id,tool_name=tool_name,input_sha256=digest).first()
    if not row or row.expires_at<=now:
        raise ServiceError("approval missing, expired, or not bound to this exact input",403)
    _revalidate_binding(db,principal,reg,row,plugin_id,tool_name)
    if row.status == "approved" and row.consumed_at is None and not runtime_approval_id:
        changed=db.query(AgentActionApproval).filter_by(id=approval_id,organization_id=principal.organization_id,
            principal_id=principal.id,plugin_id=plugin_id,tool_name=tool_name,input_sha256=digest,
            status="approved",consumed_at=None).filter(AgentActionApproval.expires_at>now).update(
                {AgentActionApproval.status:"consumed",AgentActionApproval.consumed_at:now},synchronize_session=False)
        if changed != 1:
            db.rollback(); raise ServiceError("approval was already consumed",403)
    elif row.status == "consumed" and row.consumed_at is not None and runtime_approval_id:
        # A second human approval may be required by the signed manifest's
        # requires_approval flag. This path is available only for such tools.
        read_actor=Actor(org_id=principal.organization_id,user_id="agent:"+principal.id,role="member",kind="user")
        detail=get_service().detail(read_actor,plugin_id)
        tool=next((t for t in (detail.get("manifest") or {}).get("tools",[]) if t.get("name")==tool_name),None)
        if not tool or not tool.get("requires_approval"):
            raise ServiceError("runtime approval is not applicable to this tool",403)
    else:
        raise ServiceError("approval missing, expired, consumed, or not bound to this exact input",403)
    try:
        _audit(db,principal.organization_id,principal.id,"agent:"+principal.id,
               "execution_authorized" if not runtime_approval_id else "runtime_approval_rerun",
               plugin_id,tool_name,approval_id,{"input_sha256":digest})
        db.commit()
    except Exception:
        db.rollback(); raise ServiceError("write-ahead audit unavailable; execution blocked",503) from None
    # Reacquire tenant principal + registration row locks after the durable
    # write-ahead commit. A concurrent suspension either wins before this
    # check (execution is blocked) or waits until the already-authorized run ends.
    locked_principal=db.query(AgentPrincipalRecord).filter_by(id=principal.id,
        organization_id=principal.organization_id,status="active").with_for_update().first()
    locked_registration=db.query(AgentToolRegistration).filter_by(
        organization_id=principal.organization_id,plugin_id=plugin_id,
        tool_name=tool_name,enabled="true").with_for_update().first()
    if not locked_principal or not locked_registration:
        db.rollback()
        raise ServiceError("agent principal or tool registration was suspended; execution blocked",403)
    _revalidate_binding(db,principal,locked_registration,row,plugin_id,tool_name)
    actor=Actor(org_id=principal.organization_id,user_id="agent:"+principal.id,role="member",kind="system")  # least privilege: execute() needs no admin role
    try:
        result=get_service().execute(actor,plugin_id,tool_name,tool_input,runtime_approval_id)
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise


def list_gateway_audit(db, user, limit=100):
    if user.role != "admin" or not user.organization_id:
        raise ServiceError("organization administrator required",403)
    limit=max(1,min(int(limit),500))
    rows=db.query(AgentGatewayAudit).filter_by(organization_id=user.organization_id).order_by(
        AgentGatewayAudit.created_at.desc()).limit(limit).all()
    return [{"id":r.id,"principal_id":r.principal_id,"actor_id":r.actor_id,"action":r.action,
        "plugin_id":r.plugin_id,"tool_name":r.tool_name,"approval_id":r.approval_id,
        "detail":json.loads(r.detail_json or "{}"),"created_at":r.created_at.isoformat() if r.created_at else None}
        for r in rows]
