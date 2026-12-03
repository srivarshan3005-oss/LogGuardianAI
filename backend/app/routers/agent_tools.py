"""Human-governed Agent Tool Gateway API."""
from typing import Optional
from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field, ConfigDict
from app.security import get_current_user_obj
from app.database import get_db
from app.services import agent_tool_gateway as gateway
from app.plugins.runtime.errors import ServiceError
from app.rate_limit import limiter

router=APIRouter(prefix="/api/v1/agent-tools",tags=["agent tools"])

def call(fn,*args,**kwargs):
    try: return fn(*args,**kwargs)
    except ServiceError as e: raise HTTPException(e.status,str(e)) from None
    except Exception: raise HTTPException(503,"Agent Tool Gateway unavailable; operation blocked") from None

class PrincipalBody(BaseModel):
    model_config=ConfigDict(extra="forbid")
    name:str=Field(min_length=1,max_length=80)
class RegisterBody(BaseModel):
    model_config=ConfigDict(extra="forbid")
    plugin_id:str=Field(min_length=3,max_length=64,pattern=r"^[a-z][a-z0-9-]+$")
    tool_name:str=Field(min_length=1,max_length=64,pattern=r"^[a-z][a-z0-9_]{0,63}$")
class InvokeBody(BaseModel):
    model_config=ConfigDict(extra="forbid")
    input:dict=Field(default_factory=dict)
    approval_id:Optional[str]=Field(default=None,max_length=64)
    runtime_approval_id:Optional[str]=Field(default=None,max_length=64)
class DecisionBody(BaseModel):
    model_config=ConfigDict(extra="forbid")
    decision:str=Field(pattern="^(approved|denied)$")

@router.post("/principals")
@limiter.limit("10/minute")
def create_principal(request:Request,body:PrincipalBody,user=Depends(get_current_user_obj),db=Depends(get_db)):
    return call(gateway.issue_principal,db,user,body.name)

@router.get("/principals")
@limiter.limit("60/minute")
def principals(request:Request,user=Depends(get_current_user_obj),db=Depends(get_db)):
    return {"principals":call(gateway.list_principals,db,user)}

@router.post("/principals/{principal_id}/suspend")
@limiter.limit("20/minute")
def suspend_principal(request:Request,principal_id:str,user=Depends(get_current_user_obj),db=Depends(get_db)):
    return call(gateway.suspend_principal,db,user,principal_id)

@router.get("/registrations")
@limiter.limit("60/minute")
def registrations(request:Request,user=Depends(get_current_user_obj),db=Depends(get_db)):
    if user.role!="admin" or not user.organization_id: raise HTTPException(403,"Organization administrator required")
    return {"tools":gateway.list_tools(db,user.organization_id)}

@router.post("/registrations")
@limiter.limit("20/minute")
def register(request:Request,body:RegisterBody,user=Depends(get_current_user_obj),db=Depends(get_db)):
    return call(gateway.register_tool,db,user,body.plugin_id,body.tool_name)

@router.post("/registrations/{registration_id}/suspend")
@limiter.limit("20/minute")
def suspend(request:Request,registration_id:str,user=Depends(get_current_user_obj),db=Depends(get_db)):
    return call(gateway.set_tool_enabled,db,user,registration_id,False)

@router.post("/registrations/{registration_id}/enable")
@limiter.limit("20/minute")
def enable(request:Request,registration_id:str,user=Depends(get_current_user_obj),db=Depends(get_db)):
    return call(gateway.set_tool_enabled,db,user,registration_id,True)

@router.get("/approvals")
@limiter.limit("60/minute")
def approvals(request:Request,status:str="pending",user=Depends(get_current_user_obj),db=Depends(get_db)):
    if status not in {"pending","approved","denied","expired","consumed"}: raise HTTPException(422,"Invalid status")
    return {"approvals":call(gateway.list_approvals,db,user,status)}

@router.post("/approvals/{approval_id}/decision")
@limiter.limit("20/minute")
def decision(request:Request,approval_id:str,body:DecisionBody,user=Depends(get_current_user_obj),db=Depends(get_db)):
    return call(gateway.decide_approval,db,user,approval_id,body.decision)

@router.post("/invoke/{plugin_id}/{tool_name}")
@limiter.limit("20/minute")
def invoke(request:Request,plugin_id:str,tool_name:str,body:InvokeBody,
           agent_credential:Optional[str]=Header(default=None,alias="X-Agent-Principal"),
           db=Depends(get_db)):
    principal=call(gateway.resolve_principal,db,agent_credential)
    if body.approval_id:
        return call(gateway.execute_approved,db,principal,body.approval_id,plugin_id,tool_name,body.input,body.runtime_approval_id)
    return call(gateway.request_action,db,principal,plugin_id,tool_name,body.input)


@router.get("/discovery")
@limiter.limit("60/minute")
def discovery(request:Request,agent_credential:Optional[str]=Header(default=None,alias="X-Agent-Principal"),
              db=Depends(get_db)):
    principal=call(gateway.resolve_principal,db,agent_credential)
    return {"tools":call(gateway.discover_tools,db,principal)}

@router.get("/audit")
@limiter.limit("60/minute")
def gateway_audit(request:Request,limit:int=100,user=Depends(get_current_user_obj),db=Depends(get_db)):
    if not 1 <= limit <= 500: raise HTTPException(422,"limit must be between 1 and 500")
    return {"events":call(gateway.list_gateway_audit,db,user,limit)}


@router.post("/internal/{agent_name}/actions")
@limiter.limit("20/minute")
def invoke_internal_agent_action(request:Request,agent_name:str,plugin_id:str=Query(min_length=3,max_length=64,pattern=r"^[a-z][a-z0-9-]+$"),
        tool_name:str=Query(min_length=1,max_length=64,pattern=r"^[a-z][a-z0-9_]{0,63}$"),
        body:InvokeBody=Body(...),user=Depends(get_current_user_obj),db=Depends(get_db)):
    """Administrator-initiated action for a built-in specialist (or the workflow identity).

    The principal is server-built and the initiating administrator is recorded, so that
    administrator can never approve the action they caused (D4)."""
    if user.role!="admin" or not user.organization_id:
        raise HTTPException(403,"organization administrator required")
    from app.services.multi_agent import invoke_registered_agent_tool
    return call(invoke_registered_agent_tool,db,user.organization_id,agent_name,plugin_id,tool_name,
                body.input,body.approval_id,body.runtime_approval_id,user.id)
