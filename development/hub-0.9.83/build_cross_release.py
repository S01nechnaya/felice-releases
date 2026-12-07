#!/usr/bin/env python3
"""Deterministic FELICE HUB 0.9.83 delta builder from exact official 0.9.82.2.

This builder neither reads an API nor changes the active update feed. It refuses
changed preimages. Only the five listed code/manifest files may be installed.
"""
from __future__ import annotations
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tarfile

VERSION='0.9.83'
BASE='0.9.82.2'
EPOCH=1796601600
WORKER='felice_private/hub/app/unified_agent.py'
HOST='felice_private/hub/app/agent_management_host.py'
CROSS='felice_private/hub/app/agent_business_cross.py'
APP_MANIFEST='felice_private/hub/app/agent_release_manifest.json'
MODULE_MANIFEST='felice_private/module_manifest.json'
CHANGED=(WORKER,HOST,CROSS,APP_MANIFEST,MODULE_MANIFEST)
EXPECTED_BASE={
 WORKER:'ab34ff6600cd9460ca2f05a2cbd49768b63a3f4ccbd484ac38ac0479f16629df',
 HOST:'62da0e63548c00ff2bd5e93bd3e5fb4a72b177da3cbb79cc4be8f20761739c81',
}
EXPECTED_PATCHED={
 WORKER:'6d6336bc4703606b1fb9a9783cd0c447cbc27021c96ed9c706534cebbb1e2726',
 HOST:'ace74deaff8aa8a5b4e3e408e5f0f72ce5add3e3109b41f57f01a7527ab1be36',
}

def sha(raw):return hashlib.sha256(raw).hexdigest()

def as_json(path):return json.loads(Path(path).read_text(encoding='utf-8'))

def save_json(path,val):
 path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
 path.write_text(json.dumps(val,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')

def build(base:Path,dev:Path,work:Path,out:Path):
 base,dev,work,out=[p.resolve() for p in (base,dev,work,out)]
 assert as_json(base/APP_MANIFEST)['release_version']==BASE
 assert as_json(base/MODULE_MANIFEST)['version']==BASE
 for name,dig in EXPECTED_BASE.items():
  assert sha((base/name).read_bytes())==dig, f'Unexpected baseline {name}'
 if work.exists():shutil.rmtree(work)
 shutil.copytree(base,work)
 previous={p:(work/p).read_bytes() if (work/p).exists() else None for p in CHANGED}
 patch=(dev/'route_integration_083.patch').read_text(encoding='utf-8')
 subprocess.run(['patch','-p0','--fuzz=0','--batch','--forward'],cwd=work,input=patch,text=True,
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True)
 for name,dig in EXPECTED_PATCHED.items():
  assert sha((work/name).read_bytes())==dig, f'Unexpected patched {name}'
 cross_payload=(dev/'agent_business_cross.py').read_bytes()
 (work/CROSS).write_bytes(cross_payload)
 module=as_json(work/MODULE_MANIFEST)
 module.update(version=VERSION,release=VERSION,agent=VERSION,requires_agent_restart=True,
               verified_worker_restart=False,
               hotfix='0.9.83: one authorized saved-only cross-source management review across Avito, Direct/Metrika and sales.')
 module['management_cross_source_0_9_83']={
    'mode':'saved_only', 'readers':'existing per-domain verified management readers',
    'source_selection':'explicit independent accounts and dataset',
    'source_account_acl':'checked separately before reading',
    'sales_dataset':'crm_hardware_materials; no confirmed kitchens funnel or DDS reader',
    'external_writes_enabled':False, 'paid_changes_enabled':False,
    'multi_source_attribution':'not_inferred', 'new_api_methods':False,
    'requires_human_approval_for_external_actions':True,
    'max_projects':3, 'production_acceptance':'not_performed_by_build'}
 save_json(work/MODULE_MANIFEST,module)
 app=as_json(work/APP_MANIFEST)
 app.update(release_version=VERSION,base_versions=[BASE],management_cross_source_0_9_83={
    'schema':'felice.business.cross.v1','domains':['avito','direct','sales'],
    'saved_only':True,'new_api_methods':False,'external_writes':False,
    'standalone_account_pinning':True,'readers_reused':True,'production_runtime_verified':False})
 for name in (WORKER,HOST,CROSS,MODULE_MANIFEST):
  key=name.removeprefix('felice_private/')
  raw=(work/name).read_bytes()
  app['components'][key]={'sha256':sha(raw),'size':len(raw)}
 save_json(work/APP_MANIFEST,app)
 import sys
 sys.path.insert(0,str(work/'felice_private/hub/app'))
 import release_acceptance
 integrity,manifest,files=release_acceptance.check_integrity(work)
 assert integrity['status']=='PASSED',integrity
 syntax,versions=release_acceptance.check_python_and_version(work,manifest,files)
 assert syntax['status']=='PASSED' and versions['status']=='PASSED',(syntax,versions)
 assert len(files)==73,len(files)
 out.mkdir(parents=True,exist_ok=True)
 changed={}
 members={}
 for name in CHANGED:
  new=(work/name).read_bytes();prior=previous[name]
  assert prior!=new,name
  changed[name]={'sha256':sha(new),'size':len(new),
                 'before_sha256':sha(prior) if prior is not None else None}
  members['payload/'+name]=new
 info={'schema':'felice.update.v1','release':VERSION,'base_release':BASE,
       'component':'hub','requires_agent_restart':True,
       'description':'Сквозной управленческий анализ Авито, Директа и продаж на сохранённых данных с независимой проверкой прав и без внешних изменений.',
       'files':changed}
 members['felice-update.json']=(json.dumps(info,ensure_ascii=False,indent=2)+'\n').encode()
 source=io.BytesIO()
 with tarfile.open(fileobj=source,mode='w',format=tarfile.USTAR_FORMAT) as tar:
  for name,raw in sorted(members.items()):
   t=tarfile.TarInfo(name);t.size=len(raw);t.mode=0o644;t.mtime=EPOCH;t.uid=t.gid=0;t.uname=t.gname=''
   tar.addfile(t,io.BytesIO(raw))
 archive=gzip.compress(source.getvalue(),compresslevel=9,mtime=EPOCH)
 archive_name='FELICE_HUB_v0_9_83_MANAGEMENT.tar.gz'
 (out/archive_name).write_bytes(archive)
 with tarfile.open(fileobj=io.BytesIO(archive),mode='r:gz') as f:
  assert set(f.getnames())==set(members)
  assert all(f.extractfile(path).read()==raw for path,raw in members.items())
 check={'schema':'felice.management.package-check.v1','release':VERSION,
        'base_release':BASE,'archive':archive_name,'sha256':sha(archive),
        'size':len(archive),'changed_files':changed,'release_component_count':len(files),
        'archive_hashes_verified':True,'source_manifest_integrity':integrity['status'],
        'worker_sha256':sha((work/WORKER).read_bytes()),'live_server_installed':False,
        'new_external_writes':False,'read_mode':'saved_only'}
 save_json(out/'FELICE_HUB_v0_9_83_PACKAGE_CHECK.json',check)
 save_json(out/'felice-update.json',info)
 print(json.dumps({k:v for k,v in check.items() if k!='changed_files'},ensure_ascii=False))
 return check

if __name__=='__main__':
 p=argparse.ArgumentParser()
 p.add_argument('--base',type=Path,required=True)
 p.add_argument('--dev',type=Path,required=True)
 p.add_argument('--work',type=Path,required=True)
 p.add_argument('--out',type=Path,required=True)
 args=p.parse_args()
 build(args.base,args.dev,args.work,args.out)
