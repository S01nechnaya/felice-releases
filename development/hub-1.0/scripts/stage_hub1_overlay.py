#!/usr/bin/env python3
"""Prepare a candidate source tree from exact 0.9.84 hashes for CI integration.

Does not publish any updates or touch server. This is NOT a deployable package.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tarfile

ROOT = Path(__file__).resolve().parents[3]
BASE = ROOT / 'releases' / 'FELICE_HUB_v0_9_84_MANAGEMENT.tar.gz'
CHECKS = ROOT / 'releases' / 'FELICE_HUB_v0_9_84_PACKAGE_CHECK.json'
DEV = ROOT / 'development' / 'hub-1.0'
HOOK = 'import agent_management_readers as readers\n'
INJECTION = ('import agent_management_readers as readers\n'
             'import hub1_direct_reader as _hub1_direct_reader\n'
             '_hub1_direct_reader.attach(readers)\n')


def stage(target: Path) -> dict:
    report = json.loads(CHECKS.read_text(encoding='utf-8'))
    expected = report['changed_files']
    if report.get('release') != '0.9.84':
        raise RuntimeError('Only 0.9.84 integration is allowed')
    if hashlib.sha256(BASE.read_bytes()).hexdigest() != report['sha256']:
        raise RuntimeError('Published archive mismatch')
    target = target.resolve()
    if target == ROOT or target == DEV or DEV in target.parents or target == Path('/'):
        raise RuntimeError('Refusing to overwrite source or repository')
    target.mkdir(parents=True, exist_ok=True)
    results = {}
    with tarfile.open(BASE, 'r:gz') as archive:
        ms = archive.getmembers()
        for member in ms:
            if member.issym() or member.islnk() or member.name.startswith('/') or '..' in Path(member.name).parts:
                raise RuntimeError('Unsafe archive member')
        for path, data in expected.items():
            selected = [m for m in ms if m.isfile() and (m.name.lstrip('./') == path or m.name.endswith('/' + path))]
            if len(selected) != 1:
                raise RuntimeError('Baseline source path not unique: ' + path)
            file = archive.extractfile(selected[0]); assert file is not None
            contents = file.read()
            if len(contents) != data['size'] or hashlib.sha256(contents).hexdigest() != data['sha256']:
                raise RuntimeError('Published source differs: ' + path)
            dest = target / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(contents)
            results[path] = 'verified_0.9.84'
    app = target / 'felice_private' / 'hub' / 'app'
    shutil.copyfile(DEV / 'core' / 'agent_evidence.py', app / 'agent_evidence.py')
    shutil.copyfile(DEV / 'overlay/felice_private/hub/app/hub1_direct_reader.py', app / 'hub1_direct_reader.py')
    management = app / 'agent_management.py'
    text = management.read_text(encoding='utf-8')
    if text.count(HOOK) != 1:
        raise RuntimeError('Cannot safely locate published reader import')
    if 'hub1_direct_reader' in text:
        raise RuntimeError('Unexpected integration already in published source')
    management.write_text(text.replace(HOOK, INJECTION, 1), encoding='utf-8')
    strategy = app / 'agent_hub1_strategy.py'
    old_strategy = strategy.read_text(encoding='utf-8')
    if '\ndef build(' not in old_strategy or 'hub1_strategy_enhance' in old_strategy:
        raise RuntimeError('Published strategy function cannot be patched safely')
    shutil.copyfile(DEV / 'overlay/felice_private/hub/app/hub1_strategy_enhance.py',
                    app / 'hub1_strategy_enhance.py')
    strategy.write_text(old_strategy + '''

# 1.0 development overlay: read-only enrichment of proven Direct contact events.
from hub1_strategy_enhance import enhance as _hub1_enhance
_hub1_legacy_build = build

def build(result, pair, steps, refs, draft):
    baseline = _hub1_legacy_build(result, pair, steps, refs, draft)
    return _hub1_enhance(baseline, result)
''', encoding='utf-8')
    res = {
        'schema': 'felice.hub.1.0.staged.v1', 'status': 'code_only_not_deployable',
        'baseline': '0.9.84', 'baseline_sha256': report['sha256'],
        'verified_baseline_files': len(results), 'patched_modules':
        ['felice_private/hub/app/agent_management.py',
         'felice_private/hub/app/agent_evidence.py',
         'felice_private/hub/app/hub1_direct_reader.py',
         'felice_private/hub/app/agent_hub1_strategy.py',
         'felice_private/hub/app/hub1_strategy_enhance.py'],
        'warning': 'Unverified external source tables are not created; no installation package or manifest',
    }
    (target / 'HUB1_STAGING_REPORT.json').write_text(json.dumps(res, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    return res


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--destination',default='/tmp/felice_hub_1_candidate')
    args=parser.parse_args()
    print(json.dumps(stage(Path(args.destination)), ensure_ascii=False))