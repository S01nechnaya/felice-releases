#!/usr/bin/env python3
"""Deterministic HUB 0.9.84 delta, only over exact 0.9.83.1.

No live APIs, no business transactions, no publication to main.
"""
from pathlib import Path
import gzip, hashlib, io, json, tarfile, sys

VERSION='0.9.84'
BASE='0.9.83.1'
EPOCH=1796601600
NAME='FELICE_HUB_v0_9_84_MANAGEMENT.tar.gz'

def digest(raw):return hashlib.sha256(raw).hexdigest()

def write_json(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def files(root):
    paths={}
    for folder in ('felice_hub','felice_private'):
        for p in (root/folder).rglob('*'):
            if p.is_file() and not p.is_symlink() and '__pycache__' not in p.parts and p.suffix in ('.php','.py','.json'):
                paths[p.relative_to(root).as_posix()]=p
    return paths

def build(base,modified,out):
    base_files=files(base)
    current=files(modified)
    assert set(base_files).issubset(current), 'Source tree unexpectedly lost original components'
    module=json.loads((modified/'felice_private/module_manifest.json').read_text())
    manifest=json.loads((modified/'felice_private/hub/app/agent_release_manifest.json').read_text())
    assert module['version']==module['release']==module['agent']==manifest['release_version']==VERSION
    changed={}
    for name,p in sorted(current.items()):
        blob=p.read_bytes()
        before=base_files[name].read_bytes() if name in base_files else None
        if before!=blob:
            changed[name]={'sha256':digest(blob),'size':len(blob),
                           'before_sha256':digest(before) if before is not None else None}
    required={'felice_private/hub/app/agent_hub1_strategy.py','felice_private/hub/app/agent_management_priorities.py',
        'felice_private/hub/app/agent_management.py','felice_private/hub/app/agent_management_readers.py',
        'felice_private/hub/app/agent_business_cross.py','felice_private/hub/app/agent_cross_guard.py','felice_private/hub/app/unified_agent.py',
        'felice_private/hub/app/agent_release_manifest.json','felice_private/module_manifest.json'}
    assert set(changed)==required, ('Unexpected changed files',set(changed)^required)
    info={'schema':'felice.update.v1','component':'hub','release':VERSION,'base_release':BASE,
          'requires_agent_restart':True,
          'description':'FELICE HUB 1.0: обращения Авито и Директа как маркетинговый KPI; товарные сигналы и проекты закупок без FINANCE',
          'files':changed}
    members={'felice-update.json':(json.dumps(info,ensure_ascii=False,indent=2)+'\n').encode()}
    members.update({'payload/'+name:current[name].read_bytes() for name in changed})
    stream=io.BytesIO()
    with tarfile.open(fileobj=stream,mode='w',format=tarfile.USTAR_FORMAT) as tar:
        for name,value in sorted(members.items()):
            item=tarfile.TarInfo(name);item.size=len(value);item.mode=0o644;item.mtime=EPOCH
            item.uid=item.gid=0;item.uname=item.gname=''
            tar.addfile(item,io.BytesIO(value))
    compressed=gzip.compress(stream.getvalue(),compresslevel=9,mtime=EPOCH)
    out.mkdir(parents=True,exist_ok=True)
    (out/NAME).write_bytes(compressed)
    with tarfile.open(fileobj=io.BytesIO(compressed),mode='r:gz') as tar:
        assert set(tar.getnames())==set(members)
        for k,v in members.items():assert tar.extractfile(k).read()==v
    worker=modified/'felice_private/hub/app/unified_agent.py'
    checks={'schema':'felice.management.package-check.v1','release':VERSION,'base_release':BASE,
            'archive':NAME,'sha256':digest(compressed),'size':len(compressed),
            'worker_sha256':digest(worker.read_bytes()),'changed_files':changed,
            'release_component_count':len(manifest['components'])+len(manifest['frontend_components']),
            'archive_hashes_verified':True,'live_server_installed':False,
            'external_writes_included':False,'new_live_api_reads':False,
            'scope':'approved marketing contacts and inventory signals, draft only'}
    write_json(out/'FELICE_HUB_v0_9_84_PACKAGE_CHECK.json',checks)
    print(json.dumps({k:v for k,v in checks.items() if k!='changed_files'},ensure_ascii=False))

if __name__=='__main__':
    build(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),Path(sys.argv[3]).resolve())
