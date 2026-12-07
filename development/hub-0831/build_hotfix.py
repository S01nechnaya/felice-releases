#!/usr/bin/env python3
"""Build a guarded 0.9.83.1 HUB hotfix from exact published 0.9.83 sources.

No credentials, network requests or external business writes. Every delta is
verified against repository package checks before application.
"""
from pathlib import Path
import argparse, gzip, hashlib, io, json, shutil, tarfile, zipfile

BASE='0.9.83'
VERSION='0.9.83.1'
EPOCH=1796601600
WORKER='felice_private/hub/app/unified_agent.py'
GUARD='felice_private/hub/app/agent_cross_guard.py'
APP_MANIFEST='felice_private/hub/app/agent_release_manifest.json'
MODULE_MANIFEST='felice_private/module_manifest.json'
CHANGED=(WORKER,GUARD,APP_MANIFEST,MODULE_MANIFEST)
PRE_WORKER_SHA='6d6336bc4703606b1fb9a9783cd0c447cbc27021c96ed9c706534cebbb1e2726'
PRE_CROSS_SHA='52f4901c27148aed890d6dfdbfa77cb4e52afea363abf316aaed4c64d39fd80b'
ARCHIVE='FELICE_HUB_v0_9_83_1_MANAGEMENT.tar.gz'

def digest(raw):return hashlib.sha256(raw).hexdigest()
def load(path):return json.loads(Path(path).read_text(encoding='utf-8'))
def save(path,obj):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def apply_delta(repo,work,version,base):
    stem=f'FELICE_HUB_v{version.replace(".","_")}'
    archive=repo/'releases'/f'{stem}_MANAGEMENT.tar.gz'
    check=load(repo/'releases'/f'{stem}_PACKAGE_CHECK.json')
    assert check['release']==version and check['base_release']==base
    assert digest(archive.read_bytes())==check['sha256']
    with tarfile.open(archive,mode='r:gz') as f:
        names=f.getnames()
        assert len(set(names))==len(names)
        for entry in f:
            assert entry.isfile() and not entry.issym() and not entry.islnk()
            assert entry.name=='felice-update.json' or entry.name.startswith('payload/')
            assert not Path(entry.name).is_absolute() and '..' not in Path(entry.name).parts
        info=json.loads(f.extractfile('felice-update.json').read())
        assert info['release']==version and info['base_release']==base and info['component']=='hub'
        assert set(info['files'])==set(check['changed_files'])
        for path,metadata in sorted(info['files'].items()):
            assert not path.startswith('/') and '..' not in Path(path).parts
            target=work/path
            previous=target.read_bytes() if target.exists() else None
            before_hash=digest(previous) if previous is not None else None
            assert before_hash==metadata.get('before_sha256'), f'Wrong baseline for {path}'
            payload=f.extractfile('payload/'+path).read()
            assert digest(payload)==metadata['sha256'] and len(payload)==metadata['size']
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(payload)

def patch_worker(root):
    worker=root/WORKER
    code=worker.read_text(encoding='utf-8')
    assert code.count('VERSION = "0.9.83"')==1
    code=code.replace('VERSION = "0.9.83"','VERSION = "0.9.83.1"',1)
    imp='import agent_business_cross\n'
    assert code.count(imp)==1
    code=code.replace(imp,imp+'import agent_cross_guard\n',1)
    before="""def validate_route_before_calculation(u):
    if u.get('needs_clarification'):return {'ok':True,'checks':['clarification_before_calculation']}
    if agent_management_host.wants_management(u):
"""
    after="""def validate_route_before_calculation(u):
    if u.get('needs_clarification'):return {'ok':True,'checks':['clarification_before_calculation']}
    # A cross-source orchestrator is NOT a single-source management domain.
    # Pin all requested sources/accounts/periods before any reader runs (#166).
    if str(u.get('skill') or '') == 'business_cross':
        actor=agent_tool_adapters.actor_snapshot(u.get('actor_context'), i(u.get('user_id')))
        return agent_cross_guard.validate_route(u, actor)
    if agent_management_host.wants_management(u):
"""
    assert code.count(before)==1, 'Route preflight changed; manual review required'
    code=code.replace(before,after,1)
    before="""    if meta.get('handler')=='management_execution':
        execution=meta.get('management_execution') or {}
"""
    after="""    if str(u.get('skill') or '') == 'business_cross':
        # Independently validate the sealed multi-source result, not legacy
        # management_cycle's single-source handler identity.
        checks=agent_cross_guard.validate_publication(u,result,meta)
        base={'ok':False,'checks':list(checks)}
    elif meta.get('handler')=='management_execution':
        execution=meta.get('management_execution') or {}
"""
    assert code.count(before)==1, 'Publication validator changed; manual review required'
    worker.write_text(code.replace(before,after,1),encoding='utf-8')

def build(repo,work,out):
    repo,work,out=[Path(x).resolve() for x in (repo,work,out)]
    if work.exists():shutil.rmtree(work)
    work.mkdir(parents=True)
    with zipfile.ZipFile(repo/'development/hub-management-0.9.81-source.zip') as f:
        names=f.namelist()
        assert all(not Path(n).is_absolute() and '..' not in Path(n).parts for n in names)
        f.extractall(work)
    for version,base in [('0.9.82','0.9.81'),('0.9.82.1','0.9.82'),
                         ('0.9.82.2','0.9.82.1'),('0.9.83','0.9.82.2')]:
        apply_delta(repo,work,version,base)
    assert digest((work/WORKER).read_bytes())==PRE_WORKER_SHA
    assert digest((work/'felice_private/hub/app/agent_business_cross.py').read_bytes())==PRE_CROSS_SHA
    assert load(work/APP_MANIFEST)['release_version']==BASE
    assert load(work/MODULE_MANIFEST)['version']==BASE
    previous={p:(work/p).read_bytes() if (work/p).is_file() else None for p in CHANGED}
    patch_worker(work)
    guard=repo/'development/hub-0831/agent_cross_guard.py'
    raw=guard.read_bytes()
    assert b'def validate_route' in raw and b'def validate_publication' in raw
    (work/GUARD).write_bytes(raw)
    module=load(work/MODULE_MANIFEST)
    module.update(version=VERSION,release=VERSION,agent=VERSION,requires_agent_restart=True,
        verified_worker_restart=False,
        hotfix='0.9.83.1: cross-business route_validation and publication validation for job 166')
    module['business_cross_route_fix_0_9_83_1']={
        'scope':'route_validation_and_publish_guards_only','read_mode':'saved_only',
        'external_writes_enabled':False,'original_report':'job #166',
        'changes_to_source_readers':False, 'real_server_verified':False}
    save(work/MODULE_MANIFEST,module)
    manifest=load(work/APP_MANIFEST)
    manifest['release_version']=VERSION
    manifest['base_versions']=[BASE]
    manifest['cross_route_fix_0_9_83_1']={
        'reason':'business_cross_review was passed to unsupported single-source normalizer',
        'additional_guard':'cross publication verifies signed independent reads',
        'external_writes':False,'production_verified':False}
    for path in (WORKER,GUARD,MODULE_MANIFEST):
        key=path.removeprefix('felice_private/')
        data=(work/path).read_bytes()
        manifest['components'][key]={'sha256':digest(data),'size':len(data)}
    save(work/APP_MANIFEST,manifest)
    import sys
    sys.path.insert(0,str(work/'felice_private/hub/app'))
    import release_acceptance
    integrity,m,files=release_acceptance.check_integrity(work)
    assert integrity['status']=='PASSED',integrity
    checks=release_acceptance.check_python_and_version(work,m,files)
    assert all(x['status']=='PASSED' for x in checks),checks
    assert len(files)==74,len(files)
    out.mkdir(parents=True,exist_ok=True)
    changed={};members={}
    for path in CHANGED:
        raw=(work/path).read_bytes();prior=previous[path]
        assert prior!=raw
        changed[path]={'sha256':digest(raw),'size':len(raw),
                       'before_sha256':digest(prior) if prior is not None else None}
        members['payload/'+path]=raw
    info={'schema':'felice.update.v1','release':VERSION,'base_release':BASE,
          'component':'hub','requires_agent_restart':True,
          'description':'Исправление проверки сквозных управленческих заданий Авито, Директа и продаж; без внешних изменений.',
          'files':changed}
    members['felice-update.json']=(json.dumps(info,ensure_ascii=False,indent=2)+'\n').encode()
    source=io.BytesIO()
    with tarfile.open(fileobj=source,mode='w',format=tarfile.USTAR_FORMAT) as tar:
        for path,data in sorted(members.items()):
            item=tarfile.TarInfo(path)
            item.size=len(data);item.mode=0o644;item.mtime=1796601600
            item.uid=item.gid=0;item.uname=item.gname=''
            tar.addfile(item,io.BytesIO(data))
    compressed=gzip.compress(source.getvalue(),compresslevel=9,mtime=1796601600)
    (out/ARCHIVE).write_bytes(compressed)
    with tarfile.open(fileobj=io.BytesIO(compressed),mode='r:gz') as f:
        assert set(f.getnames())==set(members)
        assert all(f.extractfile(path).read()==data for path,data in members.items())
    check={'schema':'felice.management.package-check.v1','release':VERSION,
           'base_release':BASE,'archive':ARCHIVE,'sha256':digest(compressed),
           'size':len(compressed),'changed_files':changed,'release_component_count':len(files),
           'archive_hashes_verified':True,
           'worker_sha256':digest((work/WORKER).read_bytes()),
           'live_server_installed':False,'new_external_writes':False,'read_mode':'saved_only'}
    save(out/'FELICE_HUB_v0_9_83_1_PACKAGE_CHECK.json',check)
    save(out/'felice-update.json',info)
    print(json.dumps({k:v for k,v in check.items() if k!='changed_files'},ensure_ascii=False))
    return check

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--repo',type=Path,default=Path('.'))
    p.add_argument('--work',type=Path,default=Path('candidate_0831'))
    p.add_argument('--out',type=Path,default=Path('release_candidate_0831'))
    a=p.parse_args()
    build(a.repo,a.work,a.out)
