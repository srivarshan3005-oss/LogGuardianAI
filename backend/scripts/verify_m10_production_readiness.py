#!/usr/bin/env python3
"""Non-destructive Milestone 10 readiness checks. Reports evidence; never mutates production."""
from __future__ import annotations
import json, os, shutil, subprocess, sys, time, urllib.request, urllib.error
from pathlib import Path

results=[]
def add(name,status,evidence,command='manual / environment-dependent'):
    results.append({'requirement':name,'status':status,'evidence':evidence,'verification_command':command,'remaining_work': '' if status=='PASS' else evidence})
def run(cmd, timeout=20):
    try:
        r=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=timeout)
        return r.returncode, r.stdout[-4000:]
    except Exception as e: return 127, type(e).__name__+': '+str(e)
# local configuration
for key in ('JWT_SECRET','AI_KEY_ENCRYPTION_SECRET'):
    value=os.getenv(key,'')
    ok=len(value)>=32 and value not in ('CHANGE_ME_INSECURE_DEV_SECRET','CHANGE_ME_INSECURE_ENCRYPTION_SECRET')
    add('Production secret: '+key,'PASS' if ok else 'BLOCKED', 'Set to a unique >=32-character secret' if ok else 'Missing, placeholder, or too short (environment not loaded into this verifier)',f'python -c "import os; print(len(os.getenv(\'{key}\',\'\')))"')
add('Environment template available','PASS' if Path('backend/.env.example').exists() else 'FAIL','backend/.env.example exists' if Path('backend/.env.example').exists() else 'Missing backend template','test -f backend/.env.example')
add('Docker Compose CLI','PASS' if shutil.which('docker') else 'BLOCKED','Docker CLI detected' if shutil.which('docker') else 'Docker CLI unavailable in this environment','docker compose version')
if shutil.which('docker'):
    code,out=run(['docker','compose','config','--quiet'])
    add('Compose syntax/config validation','PASS' if code==0 else 'FAIL',out or 'docker compose config --quiet completed','docker compose config --quiet')
else: add('Compose syntax/config validation','BLOCKED','Cannot validate without Docker CLI','docker compose config --quiet')
# HTTP live checks (only when URL provided; otherwise exact blocker)
base=os.getenv('LOGGUARDIAN_BASE_URL','').rstrip('/')
if base:
  for endpoint in ('/api/health','/api/health/ready'):
    try:
      start=time.perf_counter(); req=urllib.request.Request(base+endpoint,method='GET')
      with urllib.request.urlopen(req,timeout=8) as res: code=res.status; body=res.read(1000).decode('utf-8','replace')
      add('Live HTTP '+endpoint,'PASS' if code==200 else 'FAIL',f'HTTP {code}; {round((time.perf_counter()-start)*1000,1)}ms; body prefix={body[:300]!r}',f'curl -i {base+endpoint}')
    except Exception as e: add('Live HTTP '+endpoint,'FAIL',type(e).__name__+': '+str(e),f'curl -i {base+endpoint}')
else:
  add('Live HTTP liveness','BLOCKED','Set LOGGUARDIAN_BASE_URL to a running instance to test real HTTP endpoints','LOGGUARDIAN_BASE_URL=https://your-instance python backend/scripts/verify_m10_production_readiness.py')
  add('Live HTTP readiness','BLOCKED','No running instance URL was supplied','LOGGUARDIAN_BASE_URL=https://your-instance python backend/scripts/verify_m10_production_readiness.py')
# DB probe when available, no migration/write action
url=os.getenv('DATABASE_URL','')
if url:
 try:
  from sqlalchemy import create_engine, text
  eng=create_engine(url,pool_pre_ping=True)
  with eng.connect() as c: c.execute(text('SELECT 1'))
  add('Database connectivity','PASS','SELECT 1 succeeded against configured database','DATABASE_URL=... python backend/scripts/verify_m10_production_readiness.py')
 except Exception as e: add('Database connectivity','FAIL',type(e).__name__+': '+str(e),'SELECT 1 via SQLAlchemy')
else: add('Database connectivity','BLOCKED','DATABASE_URL not set for this verifier; no database probe performed','DATABASE_URL=... python backend/scripts/verify_m10_production_readiness.py')
# required backup tooling check, not a backup/restore claim
add('Backup tool availability','PASS' if shutil.which('pg_dump') and shutil.which('pg_restore') else 'BLOCKED','pg_dump and pg_restore available' if shutil.which('pg_dump') and shutil.which('pg_restore') else 'PostgreSQL backup tools missing','pg_dump --version && pg_restore --version')
# dependency audit tool presence
add('Python dependency audit tool','PASS' if shutil.which('pip-audit') else 'BLOCKED','pip-audit detected' if shutil.which('pip-audit') else 'pip-audit not installed; scan not run','pip-audit -r backend/requirements.txt')
add('Node dependency audit','PASS' if shutil.which('npm') else 'BLOCKED','npm detected' if shutil.which('npm') else 'npm unavailable','cd frontend && npm audit --audit-level=high')
# M10 features not asserted merely from docs; explicit status
for name,detail in [
 ('Alert delivery and incident workflow','No independently verified end-to-end alert/notification delivery test in this release verifier'),
 ('Autonomous maintenance approvals','Production maintenance action approval workflow requires manual code/security review; this verifier does not exercise agent actions'),
 ('AI evaluation corpus/results','No live-provider evaluation run performed; provider keys and reviewer process are environment-dependent'),
 ('Backup and restore drill','Requires a separate disposable PostgreSQL target; not executed to avoid destructive/unsafe assumptions'),
 ('Load/capacity test','No load test executed; specify test environment and workload before measuring'),
 ('External provider checks','No external provider credentials or calls are made by this verifier'),
 ('User export/deletion and retention','Requires authenticated tenant-scoped live test accounts and policy review; not exercised here')]: add(name,'BLOCKED',detail,'See MILESTONE_10_REPORT.md and relevant operational guide')
summary={'generated_at_utc':time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime()),'results':results,'counts':{s:sum(x['status']==s for x in results) for s in ('PASS','FAIL','BLOCKED','NOT IMPLEMENTED')}}
print(json.dumps(summary,indent=2)); sys.exit(1 if any(x['status']=='FAIL' for x in results) else 0)
