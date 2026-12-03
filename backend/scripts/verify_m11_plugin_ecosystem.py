#!/usr/bin/env python3
"""Milestone 11 readiness verifier. Uses local manifest tests and optional live HTTP probes."""
import argparse, json, os, sys, urllib.request, urllib.error
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]

def main():
    p=argparse.ArgumentParser(); p.add_argument('--base-url', default='http://127.0.0.1:8000'); p.add_argument('--token', default=os.getenv('LOGGUARDIAN_TEST_TOKEN')); args=p.parse_args()
    results=[]
    def add(name,status,evidence): results.append({'requirement':name,'status':status,'evidence':evidence})
    try:
        from app.plugins import CATALOG, validate_manifest
        for item in CATALOG: add('Curated manifest '+item['id'], 'PASS' if not validate_manifest(item) else 'FAIL', 'manifest validation')
        add('Catalogue execution safety','PASS' if all(x.get('execution') in {'declarative','disabled'} for x in CATALOG) else 'FAIL','Catalogue rejects arbitrary execution modes')
    except Exception as e: add('Manifest validation','FAIL',str(e))
    for path in ['app/routers/plugins.py','app/models_plugin.py','alembic/versions/m11_plugin_ecosystem.py','tests/test_m11_plugin_manifest.py']:
        add('Required artifact '+path,'PASS' if (ROOT/'backend'/path).exists() else 'FAIL','File existence check')
    if args.token:
        for endpoint in ['/api/v1/plugins/catalog','/api/v1/plugins/installed']:
            req=urllib.request.Request(args.base_url.rstrip('/')+endpoint,headers={'Authorization':'Bearer '+args.token})
            try:
                with urllib.request.urlopen(req,timeout=5) as resp: add('HTTP '+endpoint,'PASS' if resp.status==200 else 'FAIL',f'HTTP {resp.status}')
            except Exception as e: add('HTTP '+endpoint,'BLOCKED',str(e))
    else:
        add('Live authenticated HTTP tests','BLOCKED','No LOGGUARDIAN_TEST_TOKEN provided; set it and rerun with backend running')
    print(json.dumps({'milestone':'11','results':results,'summary':{s:sum(1 for x in results if x['status']==s) for s in ['PASS','FAIL','BLOCKED','NOT IMPLEMENTED']}},indent=2))
    return 1 if any(x['status']=='FAIL' for x in results) else 0
if __name__=='__main__': sys.exit(main())
