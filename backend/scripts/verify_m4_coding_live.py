#!/usr/bin/env python3
"""Live HTTP smoke harness for Milestone 4 coding projects.

Requires a running API, PostgreSQL, an existing test account, and Docker.
Set LOGGUARDIAN_API, LOGGUARDIAN_USERNAME and LOGGUARDIAN_PASSWORD.
"""
import io, os, sys, zipfile
import httpx

BASE=os.getenv("LOGGUARDIAN_API","http://127.0.0.1:8000")
USER=os.getenv("LOGGUARDIAN_USERNAME"); PASSWORD=os.getenv("LOGGUARDIAN_PASSWORD")
def fail(msg): print("FAIL:",msg,file=sys.stderr); raise SystemExit(1)
if not USER or not PASSWORD: fail("Set LOGGUARDIAN_USERNAME and LOGGUARDIAN_PASSWORD")
buf=io.BytesIO()
with zipfile.ZipFile(buf,"w") as z:
    z.writestr("sample/pyproject.toml",'[project]\nname="m4-sample"\nversion="0.1.0"\n')
    z.writestr("sample/test_math.py","def test_add():\n    assert 1 + 1 == 3\n")
    z.writestr("sample/math.py","def add(a,b): return a+b\n")
with httpx.Client(base_url=BASE,timeout=60) as c:
    login=c.post("/api/auth/login",data={"username":USER,"password":PASSWORD})
    if login.status_code!=200: fail(f"login returned {login.status_code}")
    token=login.json().get("access_token")
    if not token: fail("login response has no access_token")
    c.headers["Authorization"]=f"Bearer {token}"
    imported=c.post("/api/coding/projects/import",files={"file":("m4-seeded.zip",buf.getvalue(),"application/zip")})
    if imported.status_code!=201: fail(f"project import returned {imported.status_code}: {imported.text[:500]}")
    project=imported.json()["id"]
    checks=c.get(f"/api/coding/projects/{project}/checks")
    if checks.status_code!=200: fail("checks discovery failed")
    if checks.json().get("docker")!="available": fail("Docker is NOT AVAILABLE; live sandbox verification BLOCKED")
    cp=c.post(f"/api/coding/projects/{project}/checkpoints")
    if cp.status_code!=200: fail("checkpoint creation failed")
    command=next((x["id"] for x in checks.json()["checks"] if x["id"]=="python.pytest"),None)
    if not command: fail("Python pytest check not discovered")
    run=c.post(f"/api/coding/projects/{project}/execute",json={"command_id":command})
    if run.status_code!=200: fail(f"sandbox execution failed: {run.text[:500]}")
    if run.json().get("status")!="failed": fail("seeded failing test did not fail as expected")
    print("PASS: HTTP import, analysis, checkpoint and real Docker pytest execution")
