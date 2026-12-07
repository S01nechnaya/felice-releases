#!/usr/bin/env python3
"""Reconstruct the exact audited production HUB 0.9.83.1 from immutable published deltas."""
from pathlib import Path
import hashlib, json, zipfile, tarfile, shutil, sys

RELEASES = ['0.9.82','0.9.82.1','0.9.82.2','0.9.83','0.9.83.1']
PREVIOUS = ['0.9.81'] + RELEASES[:-1]
EXPECTED_WORKER = '47ff6d6c34a794e8a62bf3d5cb16fcc66e5571739ce7458a121a3af29ea4c826'

def sha(data):
    return hashlib.sha256(data).hexdigest()

def rebuild(repo, out):
    out.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(repo/'development/hub-management-0.9.81-source.zip') as zipin:
        for i in zipin.infolist():
            assert not Path(i.filename).is_absolute() and '..' not in Path(i.filename).parts
            assert not i.is_dir() or i.filename.endswith('/')
        zipin.extractall(out)
    for version, prior in zip(RELEASES,PREVIOUS):
        suffix='_'.join(version.split('.'))
        name=f'FELICE_HUB_v{suffix}_MANAGEMENT.tar.gz'
        check=json.loads((repo/'releases'/name.replace('_MANAGEMENT.tar.gz','_PACKAGE_CHECK.json')).read_text())
        archive=(repo/'releases'/name).read_bytes()
        assert check['release']==version and check['base_release']==prior and sha(archive)==check['sha256']
        with tarfile.open(fileobj=__import__('io').BytesIO(archive),mode='r:gz') as tar:
            names=tar.getnames()
            assert len(names)==len(set(names))
            assert all(p=='felice-update.json' or p.startswith('payload/') for p in names)
            assert all(not Path(p).is_absolute() and '..' not in Path(p).parts for p in names)
            info=json.loads(tar.extractfile('felice-update.json').read())
            assert info['base_release']==prior and info['release']==version and info['component']=='hub'
            assert set(info['files'])==set(check['changed_files'])
            for path, meta in sorted(info['files'].items()):
                assert not Path(path).is_absolute() and '..' not in Path(path).parts
                target=out/path
                old=target.read_bytes() if target.exists() else None
                assert (sha(old) if old is not None else None)==meta.get('before_sha256'), (version,path,'preimage')
                new=tar.extractfile('payload/'+path).read()
                assert sha(new)==meta['sha256'] and len(new)==meta['size'],(version,path,'payload')
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(new)
        print('VERIFIED',prior,'->',version,check['sha256'])
    worker=out/'felice_private/hub/app/unified_agent.py'
    assert sha(worker.read_bytes())==EXPECTED_WORKER
    import importlib.util
    sys.path.insert(0,str(out/'felice_private/hub/app'))
    import release_acceptance
    integrity,manifest,files=release_acceptance.check_integrity(str(out))
    assert integrity['status']=='PASSED',integrity
    checks=release_acceptance.check_python_and_version(str(out),manifest,files)
    assert all(c['status']=='PASSED' for c in checks),checks
    print('HUB_0831_RECONSTRUCTION_PASSED',integrity['checked_files'],EXPECTED_WORKER)

if __name__=='__main__':
    rebuild(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
