"""Organization-scoped plugin catalogue and metadata lifecycle API.
No uploaded or third-party code is executed; installs are metadata registrations.
"""
import json, uuid
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from app.database import get_db
from app.security import get_current_user_obj
from app.models_plugin import PluginInstall, PluginAuditEvent
from app.plugins import CATALOG, validate_manifest

router = APIRouter(prefix="/api/v1/plugins", tags=["plugin ecosystem"])

def is_admin(user):
    return str(getattr(user, "role", "")).lower() in {"admin", "super_admin", "org_admin"}


def require_org_admin(user):
    """Plugin metadata must always be bound to a real tenant."""
    organization_id = getattr(user, "organization_id", None)
    if not isinstance(organization_id, str) or not organization_id.strip():
        raise HTTPException(403, "A valid organization membership is required for plugin management")
    if not is_admin(user):
        raise HTTPException(403, "Organization administrator approval required")
    return organization_id
def log_event(db, org, plugin, actor, action, detail=None):
    db.add(PluginAuditEvent(id="PAUD-"+uuid.uuid4().hex[:12], organization_id=org, plugin_id=plugin, actor=str(actor), action=action, detail_json=json.dumps(detail or {})))

@router.get("/catalog")
def catalog(query: str = "", category: str = "", user=Depends(get_current_user_obj)):
    items = CATALOG
    if query.strip():
        q=query.casefold(); items=[x for x in items if q in x["name"].casefold() or q in x["description"].casefold() or q in x["id"]]
    if category: items=[x for x in items if x["category"].casefold()==category.casefold()]
    # Every catalogue entry is a curated *declaration*. None of them is a package: nothing here is signed, verified or runnable.
    items=[dict(x, entry_type="metadata-only", executable=False, package_verified=False) for x in items]
    return {"plugins": items, "execution_policy":"Third-party code execution is disabled; catalogue entries are metadata only."}

@router.get("/installed")
def installed(db: Session=Depends(get_db), user=Depends(get_current_user_obj)):
    organization_id = getattr(user, "organization_id", None)
    if not isinstance(organization_id, str) or not organization_id.strip():
        raise HTTPException(403, "A valid organization membership is required")
    rows=db.query(PluginInstall).filter(PluginInstall.organization_id==organization_id).all()
    return {"plugins":[{"id":r.plugin_id,"version":r.version,"status":r.status,"permissions":json.loads(r.permissions_json),"config":json.loads(r.config_json),"installed_at":r.created_at.isoformat() if r.created_at else None} for r in rows]}

class InstallRequest(BaseModel):
    model_config = {"extra": "forbid"}
    plugin_id: str = Field(min_length=3, max_length=64, pattern=r"^[a-z][a-z0-9-]{2,63}$")
    permissions: list[str] = Field(default_factory=list, max_length=16)

@router.post("/install", status_code=201)
def install(payload: InstallRequest, db: Session=Depends(get_db), user=Depends(get_current_user_obj)):
    organization_id = require_org_admin(user)
    item=next((x for x in CATALOG if x["id"]==payload.plugin_id),None)
    if not item: raise HTTPException(404,"Plugin is not in the curated catalogue")
    if item["execution"]=="disabled": raise HTTPException(409,"This catalogue item is metadata-only and cannot be activated or installed for execution")
    requested=set(payload.permissions); declared=set(item["permissions"])
    if len(requested) != len(payload.permissions):
        raise HTTPException(422, "Duplicate permissions are not allowed")
    if not requested.issubset(declared): raise HTTPException(422,"Requested permissions exceed declared permissions")
    if db.query(PluginInstall).filter_by(organization_id=organization_id,plugin_id=item["id"]).first(): raise HTTPException(409,"Plugin already registered")
    row=PluginInstall(id="PLG-"+uuid.uuid4().hex[:12],organization_id=organization_id,plugin_id=item["id"],version=item["version"],permissions_json=json.dumps(sorted(requested)),installed_by=str(user.username),status="disabled")
    db.add(row); log_event(db,organization_id,item["id"],user.username,"install",{"version":item["version"],"permissions":sorted(requested)}); db.commit()
    return {"id":item["id"],"status":"installed-disabled","message":"Registered metadata only; execution is not enabled."}

@router.post("/{plugin_id}/{action}")
def lifecycle(plugin_id: str, action: str, db: Session=Depends(get_db), user=Depends(get_current_user_obj)):
    organization_id = require_org_admin(user)
    if action not in {"enable","disable","uninstall"}: raise HTTPException(404,"Unsupported lifecycle action")
    row=db.query(PluginInstall).filter_by(organization_id=organization_id,plugin_id=plugin_id).first()
    if not row: raise HTTPException(404,"Plugin not installed")
    # Fail closed: no catalogue plugin has executable runtime, so enable is prohibited.
    if action=="enable": raise HTTPException(409,"Plugin execution runtime is not available; activation blocked")
    if action=="disable": row.status="disabled"
    else: db.delete(row)
    log_event(db,organization_id,plugin_id,user.username,action); db.commit()
    return {"id":plugin_id,"status":action+"d" if action=="disable" else "uninstalled"}

@router.get("/audit")
def audit(db: Session=Depends(get_db), user=Depends(get_current_user_obj)):
    organization_id = getattr(user, "organization_id", None)
    if not isinstance(organization_id, str) or not organization_id.strip():
        raise HTTPException(403, "A valid organization membership is required")
    rows=db.query(PluginAuditEvent).filter(PluginAuditEvent.organization_id==organization_id).order_by(PluginAuditEvent.created_at.desc()).limit(100).all()
    return {"events":[{"plugin_id":e.plugin_id,"actor":e.actor,"action":e.action,"detail":json.loads(e.detail_json),"created_at":e.created_at.isoformat() if e.created_at else None} for e in rows]}

@router.get("/ui", include_in_schema=False)
def plugin_marketplace_ui():
    from fastapi.responses import HTMLResponse
    return HTMLResponse('''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>LogGuardianAI Plugin Catalogue</title><style>body{font:16px system-ui;background:#10151e;color:#eef2f8;margin:0;padding:2rem}main{max-width:1000px;margin:auto}input,button{font:inherit;padding:.7rem;border-radius:9px;border:1px solid #475569;background:#1b2432;color:inherit}button{cursor:pointer;background:#284c83}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:1rem}.card{border:1px solid #39485b;border-radius:14px;padding:1rem;background:#18202c}.muted{color:#b5c0cf}.warning{border-left:4px solid #f0b44a;padding:.8rem;margin:1rem 0;background:#30291b}</style></head><body><main><h1>Plugin catalogue</h1><p class="muted">Curated declarations only. Third-party code execution is disabled.</p><div class="warning">Catalogue entries are not represented as verified live integrations. Enable/activation is intentionally blocked until a secure runtime is implemented.</div><input id="token" placeholder="Paste session access token (held in this page only)" style="width:min(95%,600px)"><p><input id="search" placeholder="Search plugins"><button onclick="loadCatalog()">Search</button><button onclick="loadInstalled()">Installed</button></p><div id="msg" class="muted"></div><div class="grid" id="cards"></div></main><script>
const api='/api/v1/plugins'; function auth(){return {'Authorization':'Bearer '+document.getElementById('token').value.trim()};}
async function loadCatalog(){try{let q=document.getElementById('search').value;let r=await fetch(api+'/catalog?query='+encodeURIComponent(q),{headers:auth()});let j=await r.json();if(!r.ok)throw Error(j.detail||r.status);render(j.plugins);document.getElementById('msg').textContent=j.execution_policy||''}catch(e){document.getElementById('msg').textContent='Error: '+e.message}}
async function loadInstalled(){try{let r=await fetch(api+'/installed',{headers:auth()});let j=await r.json();if(!r.ok)throw Error(j.detail||r.status);render(j.plugins,true);document.getElementById('msg').textContent='Organization-scoped installed metadata'}catch(e){document.getElementById('msg').textContent='Error: '+e.message}}
function render(items,installed=false){let root=document.getElementById('cards');root.innerHTML='';items.forEach(p=>{let c=document.createElement('article');c.className='card';let title=document.createElement('h3');title.textContent=p.name||p.id;c.appendChild(title);let desc=document.createElement('p');desc.textContent=p.description||('Status: '+p.status);c.appendChild(desc);let meta=document.createElement('p');meta.className='muted';meta.textContent=(p.category||'Installed')+' · v'+(p.version||'—')+' · '+(p.publisher||'');c.appendChild(meta);let perms=document.createElement('p');perms.textContent='Permissions: '+JSON.stringify(p.permissions||[]);c.appendChild(perms);if(!installed&&p.execution==='declarative'){let b=document.createElement('button');b.textContent='Register disabled';b.onclick=async()=>{try{let rr=await fetch(api+'/install',{method:'POST',headers:{...auth(),'Content-Type':'application/json'},body:JSON.stringify({plugin_id:p.id,permissions:[]})});let jj=await rr.json();document.getElementById('msg').textContent=rr.ok?jj.message:(jj.detail||rr.status)}catch(e){document.getElementById('msg').textContent=e.message}};c.appendChild(b)}root.appendChild(c)})}loadCatalog();</script></body></html>''')
