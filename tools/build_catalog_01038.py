#!/usr/bin/env python3
"""Build a guarded Catalog 0.10.38 update from verified Catalog 0.10.37."""
import hashlib,io,json,tarfile,zipfile
from pathlib import Path
src=Path('development/catalog-0.10.36-source/felice_catalog')
base=Path('releases/FELICE_CATALOG_v0_10_37_INVENTORY_SNAPSHOT_FULL.zip')
target=Path('releases')
version='0.10.38'
changed=[
 'includes/catalog.php',
 'includes/inventory.php',
 'modules/catalog/actions/api.php',
 'modules/catalog/actions/setup.php',
 'modules/catalog/views/inventory.php',
 'modules/catalog/views/setup.php',
 'README_INVENTORY_0.10.38.txt',
 'VERIFY_0.10.38.json',
]
checks={
 'version':'0.10.38',
 'base_release':'0.10.37',
 'feature':'Recover emptied unposted native revision lines from immutable prepared inventory results',
 'schema_change':False,
 'new_tables':False,
 'movement_on_unchecked_products':False,
 'revision_action_change':False,
 'php_lint':'passed (CI)',
 'snapshot_regression':'passed (CI, no live CRM)',
 'revision_reissue_regression':'passed (CI, synthetic CRM with rollback simulation)',
 'production_tested':False,
 'files':changed
}
(src/'VERIFY_0.10.38.json').write_text(json.dumps(checks,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
target.mkdir(parents=True,exist_ok=True)
manifest={
 'schema':'felice.control.v1',
 'module':'catalog',
 'release':version,
 'base_release':'0.10.37',
 'description':'Safe reconstruction of missing native revision lines from approved inventory facts with original unit_cost, without changes to addresses, weights or stock.',
 'files':{}
}
with zipfile.ZipFile(base,'r') as original:
    assert hashlib.sha256(base.read_bytes()).hexdigest()=='5b9e75a627b7419885736809c168ba0467eb386c975f5b7b72886bad2a7a9a17'
    for name in changed:
        current=(src/name).read_bytes()
        assert current, name
        before=original.read('felice_catalog/'+name) if 'felice_catalog/'+name in original.namelist() else None
        if before is not None:assert current!=before, f'unchanged listed file: {name}'
        manifest['files']['felice_catalog/'+name]={
            'size':len(current),
            'sha256':hashlib.sha256(current).hexdigest(),
            'before_sha256':hashlib.sha256(before).hexdigest() if before is not None else None
        }
tar_path=target/'FELICE_CATALOG_v0_10_38_REVISION_REISSUE.tar.gz'
with tarfile.open(tar_path,'w:gz') as f:
    data=(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n').encode()
    ti=tarfile.TarInfo('felice-control.json');ti.size=len(data);ti.mode=0o644
    f.addfile(ti,io.BytesIO(data))
    for name in changed:
        content=(src/name).read_bytes()
        ti=tarfile.TarInfo('payload/felice_catalog/'+name);ti.size=len(content);ti.mode=0o644
        f.addfile(ti,io.BytesIO(content))
zip_path=target/'FELICE_CATALOG_v0_10_38_REVISION_REISSUE_FULL.zip'
with zipfile.ZipFile(zip_path,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as f:
    for p in sorted(src.rglob('*')):
        if p.is_file():f.write(p,arcname=p.relative_to(src.parent).as_posix())
with tarfile.open(tar_path) as f:
    actual=json.load(f.extractfile('felice-control.json'))
    assert actual==manifest
    for name,meta in manifest['files'].items():
        content=f.extractfile('payload/'+name).read()
        assert len(content)==meta['size'] and hashlib.sha256(content).hexdigest()==meta['sha256']
with zipfile.ZipFile(zip_path) as f:
    assert f.read('felice_catalog/includes/catalog.php').find(b"const VERSION = '0.10.38'")>=0
    assert len(f.namelist())>=35
checks['artifacts']={p.name:{'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'size':p.stat().st_size} for p in [tar_path,zip_path]}
(target/'FELICE_CATALOG_v0_10_38_CHECKS.json').write_text(json.dumps(checks,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(checks['artifacts'],indent=2))
