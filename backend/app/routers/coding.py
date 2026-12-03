import hashlib, json, os, re, shutil, tempfile, uuid
from datetime import datetime
from pathlib import Path, PurePosixPath
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Body, Request
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import (CodingProject,CodingProjectVersion,CodingCheckpoint,CodingFinding,CodingExecution,CodingPatch,CodingRepair,AuditLog,gen_id)
from app.security import get_current_user_obj
from app.config import settings
from app.rate_limit import limiter
from app.services import coding_projects as svc

router=APIRouter(prefix="/api/coding/projects",tags=["coding assistant"])
BASE=Path(settings.upload_dir).resolve().parent/"coding_projects"
ARCHIVES=BASE/"archives"; WORKSPACES=BASE/"workspaces"
def _paths(project):
    return WORKSPACES/project.workspace_name, ARCHIVES/project.original_archive
def _get(db,pid,user):
    p=db.query(CodingProject).filter(CodingProject.id==pid,CodingProject.organization_id==user.organization_id).first()
    if not p: raise HTTPException(404,"Project not found")
    return p
def _manifest(root):
    return svc.index_project(root)
def _audit(db,user,action,pid,details=None):
    db.add(AuditLog(organization_id=user.organization_id,actor_user_id=user.id,action=action,entity_type="coding_project",entity_id=pid,details=details or {}))
def _dto(p):
    return {"id":p.id,"name":p.name,"current_version":p.current_version,"analysis":p.analysis,"created_at":p.created_at.isoformat() if p.created_at else None}

@router.post("/import",status_code=201)
@limiter.limit(settings.rate_limit_upload)
async def import_zip(request:Request,file:UploadFile=File(...),name:str|None=Form(None),db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    if not file.filename or not file.filename.lower().endswith(".zip"): raise HTTPException(415,"Upload a ZIP project archive")
    data=await file.read(settings.coding_max_project_bytes+1)
    project_id=gen_id("PRJ"); workspace_name=uuid.uuid4().hex; archive_name=uuid.uuid4().hex+".zip"
    ARCHIVES.mkdir(parents=True,exist_ok=True); WORKSPACES.mkdir(parents=True,exist_ok=True)
    archive=ARCHIVES/archive_name; archive.write_bytes(data)
    root=WORKSPACES/workspace_name
    try: analysis=svc.extract_zip(data,root)
    except Exception as e:
        archive.unlink(missing_ok=True)
        raise HTTPException(422,str(e))
    p=CodingProject(id=project_id,organization_id=user.organization_id,owner_user_id=user.id,name=(name or Path(file.filename).stem)[:255],
        original_archive=archive_name,workspace_name=workspace_name,current_version=1,analysis=analysis)
    db.add(p); db.flush()
    db.add(CodingProjectVersion(project_id=p.id,version=1,workspace_name=workspace_name,manifest=analysis["files"],created_by=user.id,reason="import"))
    for f in analysis["findings"]:
        db.add(CodingFinding(project_id=p.id,organization_id=user.organization_id,**f))
    _audit(db,user,"coding.project.import",p.id,{"file_count":analysis["file_count"]})
    db.commit(); return _dto(p)

@router.get("")
def list_projects(db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    return [_dto(p) for p in db.query(CodingProject).filter(CodingProject.organization_id==user.organization_id).order_by(CodingProject.created_at.desc()).all()]

@router.get("/{pid}")
def project_detail(pid:str,db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    p=_get(db,pid,user); return _dto(p)

@router.get("/{pid}/tree")
def project_tree(pid:str,db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    p=_get(db,pid,user); return p.analysis.get("files",[])

@router.get("/{pid}/files")
def project_file(pid:str,path:str,db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    p=_get(db,pid,user)
    pp=PurePosixPath(path)
    if pp.is_absolute() or ".." in pp.parts or "\\" in path: raise HTTPException(400,"Invalid project-relative path")
    root,_=_paths(p); target=(root/Path(*pp.parts)).resolve()
    if root.resolve() not in target.parents or not target.is_file() or target.is_symlink(): raise HTTPException(404,"File not found")
    if target.stat().st_size>1024*1024: raise HTTPException(413,"File too large to display")
    return {"path":path,"content":target.read_text("utf-8",errors="replace")}

@router.get("/{pid}/analysis")
def project_analysis(pid:str,db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    return _get(db,pid,user).analysis

@router.get("/{pid}/findings")
def findings(pid:str,db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    _get(db,pid,user); return [dict(id=f.id,file_path=f.file_path,line_number=f.line_number,category=f.category,severity=f.severity,description=f.description,root_cause=f.root_cause,evidence=f.evidence,suggested_fix=f.suggested_fix,verification_status=f.verification_status,confirmed=f.confirmed) for f in db.query(CodingFinding).filter(CodingFinding.project_id==pid).all()]

@router.get("/{pid}/checks")
def checks(pid:str,db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    p=_get(db,pid,user)
    return {"docker":"available" if shutil.which("docker") else "NOT AVAILABLE","checks":p.analysis.get("checks",[]),"note":"Docker daemon is checked again at execution time."}

@router.post("/{pid}/execute")
@limiter.limit(settings.rate_limit_chat)
def execute(request:Request,pid:str,command_id:str=Body(embed=True),db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    p=_get(db,pid,user); root,_=_paths(p)
    if command_id not in {x["id"] for x in p.analysis.get("checks",[])}: raise HTTPException(403,"Check is not approved for this project ecosystem")
    result=svc.run_docker(root,command_id)
    row=CodingExecution(project_id=pid,organization_id=user.organization_id,version=p.current_version,command_id=command_id,
        ecosystem=next((x["ecosystem"] for x in p.analysis["checks"] if x["id"]==command_id),"unknown"),
        status=result["status"],exit_code=result.get("exit_code"),stdout=result.get("stdout",""),stderr=result.get("stderr",result.get("diagnostic","")),
        output_truncated=result.get("output_truncated",False),duration_ms=result.get("duration_ms"),sandbox_config=result.get("sandbox_config",{}))
    db.add(row); _audit(db,user,"coding.execution",pid,{"execution_id":row.id,"command_id":command_id,"status":row.status})
    db.commit()
    return {"id":row.id,"status":row.status,"exit_code":row.exit_code,"stdout":row.stdout,"stderr":row.stderr,"output_truncated":row.output_truncated,"duration_ms":row.duration_ms}

@router.get("/{pid}/executions")
def executions(pid:str,db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    _get(db,pid,user)
    return [{"id":x.id,"version":x.version,"command_id":x.command_id,"status":x.status,"exit_code":x.exit_code,"stdout":x.stdout,"stderr":x.stderr,"output_truncated":x.output_truncated,"duration_ms":x.duration_ms} for x in db.query(CodingExecution).filter(CodingExecution.project_id==pid).order_by(CodingExecution.started_at.desc()).limit(100).all()]

@router.post("/{pid}/checkpoints")
def checkpoint(pid:str,db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    p=_get(db,pid,user); root,_=_paths(p); manifest=_manifest(root)["files"]
    cp=CodingCheckpoint(project_id=pid,version=p.current_version,manifest=manifest,created_by=user.id,test_results={})
    db.add(cp); _audit(db,user,"coding.checkpoint.create",pid,{"version":p.current_version}); db.commit()
    return {"id":cp.id,"version":cp.version,"created_at":cp.created_at.isoformat()}

@router.get("/{pid}/checkpoints")
def checkpoints(pid:str,db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    _get(db,pid,user)
    return [{"id":c.id,"version":c.version,"created_at":c.created_at.isoformat()} for c in db.query(CodingCheckpoint).filter(CodingCheckpoint.project_id==pid).order_by(CodingCheckpoint.created_at.desc()).all()]

@router.post("/{pid}/patches")
@limiter.limit(settings.rate_limit_chat)
def propose_patch(request:Request,pid:str,unified_diff:str=Body(embed=True),db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    p=_get(db,pid,user)
    if not unified_diff or len(unified_diff)>100000: raise HTTPException(422,"Patch is empty or exceeds 100 KB")
    lines=unified_diff.splitlines()
    if len(lines)>5000 or any(x in unified_diff for x in ("GIT binary patch","Binary files ","new file mode 120000","old mode 120000","new mode 160000")):
        raise HTTPException(422,"Binary, symlink, submodule, or oversized patches are not supported")
    if any(line.startswith(("rename from ","rename to ","copy from ","copy to ")) for line in lines):
        raise HTTPException(422,"Rename and copy patches are not supported")
    paths=[]
    for line in lines:
        if line.startswith(("+++ ","--- ")):
            raw=line[4:].split("\t")[0]
            if raw in ("/dev/null",): continue
            if raw.startswith(("a/","b/")): raw=raw[2:]
            pp=PurePosixPath(raw)
            allowed_ext={".py",".java",".js",".jsx",".ts",".tsx",".c",".h",".cc",".cpp",".hpp",".cs",".go",".rs",".php",".sql",".html",".css",".json",".toml",".yaml",".yml",".xml",".md",".txt",".ini",".cfg",".properties",".gradle",".sh"}
            if pp.is_absolute() or ".." in pp.parts or ".git" in pp.parts or "\\" in raw or '"' in raw:
                raise HTTPException(422,"Patch contains an unsafe path")
            if not pp.parts or len(raw)>1024 or (Path(raw).suffix.lower() not in allowed_ext and Path(raw).name not in {"Dockerfile","Makefile","requirements.txt","Pipfile","Gemfile"}):
                raise HTTPException(422,"Unsupported or invalid patch target")
            paths.append(raw)
    if not paths or len(set(paths))>10: raise HTTPException(422,"Patch must target 1-10 project files")
    patch=CodingPatch(project_id=pid,organization_id=user.organization_id,base_version=p.current_version,unified_diff=unified_diff,status="proposed",validation={"paths":sorted(set(paths))})
    db.add(patch); _audit(db,user,"coding.patch.propose",pid,{"patch_id":patch.id,"files":len(set(paths))}); db.commit()
    return {"id":patch.id,"status":"proposed","files":sorted(set(paths)),"approval_required":True}

@router.get("/{pid}/patches")
def patches(pid:str,db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    _get(db,pid,user)
    return [{"id":x.id,"status":x.status,"base_version":x.base_version,"diff":x.unified_diff,"validation":x.validation} for x in db.query(CodingPatch).filter(CodingPatch.project_id==pid).all()]

@router.post("/{pid}/patches/{patch_id}/approve")
@limiter.limit(settings.rate_limit_chat)
def approve_patch(request:Request,pid:str,patch_id:str,approved:bool=Body(embed=True),db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    p=_get(db,pid,user); patch=db.query(CodingPatch).filter(CodingPatch.id==patch_id,CodingPatch.project_id==pid,CodingPatch.organization_id==user.organization_id).first()
    if not patch: raise HTTPException(404,"Patch not found")
    if patch.status!="proposed": raise HTTPException(409,"Patch decision already recorded")
    if not approved:
        patch.status="denied"; _audit(db,user,"coding.patch.deny",pid,{"patch_id":patch.id}); db.commit(); return {"status":"denied"}
    if patch.base_version!=p.current_version: raise HTTPException(409,"Project version changed; regenerate patch")
    root,_=_paths(p)
    # Validate and apply only in a fresh isolated copy; git apply never runs project code.
    with tempfile.TemporaryDirectory(prefix="lg-patch-") as td:
        copy=Path(td)/"project"; shutil.copytree(root,copy)
        diff=Path(td)/"change.diff"; diff.write_text(patch.unified_diff,encoding="utf-8")
        check=__import__("subprocess").run(["git","apply","--check","--",str(diff)],cwd=copy,capture_output=True,text=True)
        if check.returncode: raise HTTPException(422,"Patch does not apply cleanly to this project version")
        apply=__import__("subprocess").run(["git","apply","--",str(diff)],cwd=copy,capture_output=True,text=True)
        if apply.returncode: raise HTTPException(422,"Patch application failed validation")
        new_version=p.current_version+1
        version_root=WORKSPACES/(p.workspace_name+"-v"+str(new_version))
        shutil.copytree(copy,version_root)
        manifest=_manifest(version_root)["files"]
        p.workspace_name=version_root.name; p.current_version=new_version
        db.add(CodingProjectVersion(project_id=pid,version=new_version,workspace_name=version_root.name,manifest=manifest,created_by=user.id,reason="approved patch"))
    patch.status="applied"; patch.approved_by=user.id
    repair=CodingRepair(project_id=pid,organization_id=user.organization_id,patch_id=patch.id,status="applied_unverified",summary="Approved patch applied; verification pending",created_by=user.id)
    db.add(repair); _audit(db,user,"coding.patch.apply",pid,{"patch_id":patch.id,"version":new_version}); db.commit()
    return {"status":"applied_unverified","version":new_version,"repair_id":repair.id,"verification_required":True}

@router.get("/{pid}/repairs")
def repairs(pid:str,db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    _get(db,pid,user)
    return [{"id":r.id,"status":r.status,"summary":r.summary,"created_at":r.created_at.isoformat()} for r in db.query(CodingRepair).filter(CodingRepair.project_id==pid).order_by(CodingRepair.created_at.desc()).all()]

@router.post("/{pid}/rollback/{checkpoint_id}")
def rollback(pid:str,checkpoint_id:str,db:Session=Depends(get_db),user=Depends(get_current_user_obj)):
    p=_get(db,pid,user)
    cp=db.query(CodingCheckpoint).filter(CodingCheckpoint.id==checkpoint_id,CodingCheckpoint.project_id==pid).first()
    if not cp: raise HTTPException(404,"Checkpoint not found")
    snapshot=db.query(CodingProjectVersion).filter(CodingProjectVersion.project_id==pid,CodingProjectVersion.version==cp.version).first()
    if not snapshot: raise HTTPException(409,"Checkpoint snapshot is no longer retained")
    source=WORKSPACES/snapshot.workspace_name
    if not source.is_dir(): raise HTTPException(409,"Checkpoint snapshot files are unavailable")
    restore=WORKSPACES/(p.workspace_name+"-rollback-"+uuid.uuid4().hex[:8])
    shutil.copytree(source,restore)
    new_version=p.current_version+1
    p.workspace_name=restore.name; p.current_version=new_version
    manifest=_manifest(restore)["files"]
    db.add(CodingProjectVersion(project_id=pid,version=new_version,workspace_name=restore.name,manifest=manifest,created_by=user.id,reason="rollback"))
    _audit(db,user,"coding.rollback",pid,{"checkpoint_id":checkpoint_id,"new_version":new_version})
    db.commit()
    return {"status":"rolled_back","version":new_version,"checkpoint_id":checkpoint_id}
