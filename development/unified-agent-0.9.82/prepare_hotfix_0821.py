#!/usr/bin/env python3
"""Build a guarded 0.9.82.1 routing hotfix from *published* 0.9.82 payload.

No live server/API. Fail closed if any payload/base hash differs from publication.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tarfile

PACKAGE_SHA = 'a955cce0e8059d681c57bb1c095d50142ee691913ceb9187da3c602a012eea20'
BASE_WORKER_SHA = '4f8dd9be27a3c80bcde8354271f394dc23290138bbd6683cccf64576c935d38f'
FIXED_WORKER_SHA = '94d8c42aec0826f75c09ff0da7200711d1d4f12bb1e4f84b051ed931a2febcf0'
PUBLISHED = {
    'felice_hub/modules/agent/views/management_case.php': '4f6ce816fde0163d842c2ea377b053218c8e3cde295b15d355eb34ee73d2deb3',
    'felice_private/hub/app/agent_management.py': '29caf056c8b4d2f82d3695a2f0143e94cc1740081f9f4a6883dc7ca0ba896ffb',
    'felice_private/hub/app/agent_management_priorities.py': 'b1d82915292320884c1270578964e295e1c87689084dd48354d630d4ed06981e',
    'felice_private/hub/app/agent_release_manifest.json': 'b8029f1b19d9734dd20db60d20bed57b2a218728d1dcf265dd920b3e46e6e988',
    'felice_private/hub/app/unified_agent.py': BASE_WORKER_SHA,
    'felice_private/module_manifest.json': '616ac50c784565bd0e4bbaf7f26f801d73ab79d556fc81242f986cf6f995f662',
}
ROOT = Path(__file__).resolve().parents[2]
PATCH = Path(__file__).with_name('independent_task_routing_0821.patch')
REGRESSION = Path(__file__).with_name('test_independent_domain_routing_0821.py')


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def source_names(candidate: Path) -> list[str]:
    return [p.relative_to(candidate).as_posix()
            for folder in ('felice_hub', 'felice_private')
            for p in sorted((candidate / folder).rglob('*'))
            if p.is_file() and not p.is_symlink() and '__pycache__' not in p.parts
            and p.suffix in ('.php', '.py', '.json')]


def apply_published_base(candidate: Path, published_archive: Path):
    if sha(published_archive.read_bytes()) != PACKAGE_SHA:
        raise RuntimeError('Published 0.9.82 archive SHA mismatch')
    with tarfile.open(published_archive, 'r:gz') as archive:
        manifest = json.load(archive.extractfile('felice-update.json'))
        assert manifest['release'] == '0.9.82'
        assert manifest['base_release'] == '0.9.81'
        assert manifest['component'] == 'hub'
        if set(manifest['files']) != set(PUBLISHED):
            raise RuntimeError('Changed files of published release are not as expected')
        expected_names = {'felice-update.json'} | {'payload/' + k for k in PUBLISHED}
        if set(archive.getnames()) != expected_names:
            raise RuntimeError('Unexpected archive entries')
        for path, digest in PUBLISHED.items():
            entry = manifest['files'][path]
            member = archive.getmember('payload/' + path)
            if not member.isfile() or member.issym() or member.islnk():
                raise RuntimeError('Non-regular release file')
            raw = archive.extractfile(member).read()
            if sha(raw) != digest or sha(raw) != entry['sha256'] or len(raw) != entry['size']:
                raise RuntimeError('Published file hash mismatch: ' + path)
            dest = candidate / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(raw)
    worker = candidate / 'felice_private/hub/app/unified_agent.py'
    if sha(worker.read_bytes()) != BASE_WORKER_SHA:
        raise RuntimeError('0.9.82 worker baseline mismatch')
    # Import the 0.9.82 integrity verifier without modifying the published base.
    import sys
    sys.path.insert(0, str(candidate / 'felice_private/hub/app'))
    import release_acceptance
    checked, *_ = release_acceptance.check_integrity(str(candidate))
    if checked['status'] != 'PASSED':
        raise RuntimeError('Published base failed manifest integrity: ' + repr(checked))


def write_guarded_baseline(candidate: Path):
    files = {path: {'sha256': sha((candidate / path).read_bytes()),
                    'size': (candidate / path).stat().st_size}
             for path in source_names(candidate)}
    baseline = {'files': files,
                'module_manifest': json.loads((candidate / 'felice_private/module_manifest.json').read_text()),
                'agent_release_manifest': json.loads((candidate / 'felice_private/hub/app/agent_release_manifest.json').read_text())}
    path = candidate / 'tools/management_base_manifest.json'
    path.write_text(json.dumps(baseline, ensure_ascii=False, indent=2) + '\n')
    assert files['felice_private/hub/app/unified_agent.py']['sha256'] == BASE_WORKER_SHA


def apply_patch_and_adjust_builder(candidate: Path):
    if not PATCH.is_file() or not REGRESSION.is_file():
        raise RuntimeError('Missing fixed routing source or regression tests')
    subprocess.run(['patch', '-p1', '--fuzz=0', '--forward', '-i', str(PATCH)],
                   cwd=candidate, check=True)
    worker = candidate / 'felice_private/hub/app/unified_agent.py'
    if sha(worker.read_bytes()) != FIXED_WORKER_SHA:
        raise RuntimeError('Patched worker SHA differs from locally tested code')
    (candidate / 'tests/test_independent_domain_routing_0821.py').write_bytes(REGRESSION.read_bytes())
    builder = candidate / 'tools/build_management_release.py'
    text = builder.read_text()
    old = "VERSION = '0.9.82'\nBASE = '0.9.81'"
    if old not in text: raise RuntimeError('Unsupported release builder baseline')
    text = text.replace(old, "VERSION = '0.9.82.1'\nBASE = '0.9.82'")
    text = text.replace(
        "'0.9.82 candidate: evidence-linked business priorities for Avito, Direct/Metrica and Sales; external actions remain disabled.'",
        "'0.9.82.1: independent Direct/Metrica and Sales tasks do not request an Avito account. No external actions.'")
    architecture = "    module['architecture'] = str(module.get('architecture') or '') + ' + saved-collection-diagnostics-v1 + ordinary-status-observations-v1'"
    if architecture not in text: raise RuntimeError('Unexpected architecture builder')
    text = text.replace(architecture, "    # Retain exact architecture established by 0.9.82.")
    line = "    module['management_release_0_9_82'] = features"
    if line not in text: raise RuntimeError('Unexpected module manifest builder')
    text = text.replace(line,
        "    module['management_release_0_9_82_1'] = {'version': VERSION, 'base': BASE, "
        "'independent_task_routing': True, 'new_external_actions': False}")
    line = "release.update(release_version=VERSION, base_versions=[BASE], management_release_0_9_82=features)"
    if line not in text: raise RuntimeError('Unexpected agent manifest builder')
    text = text.replace(line,
        "release.update(release_version=VERSION, base_versions=[BASE], "
        "management_release_0_9_82_1={'version': VERSION, 'base': BASE, "
        "'independent_task_routing': True, 'new_external_actions': False})")
    text = text.replace(
        "Черновики приоритетных решений по сохранённым данным Авито, Директа и продаж, без внешнего исполнения.",
        "Исправлена маршрутизация независимых заданий Директа, Метрики и продаж без ошибочного уточнения Авито.")
    builder.write_text(text)


if __name__ == '__main__':
    arg = argparse.ArgumentParser()
    arg.add_argument('candidate', type=Path)
    arg.add_argument('published_archive', type=Path)
    a = arg.parse_args()
    candidate = a.candidate.resolve()
    apply_published_base(candidate, a.published_archive.resolve())
    write_guarded_baseline(candidate)
    apply_patch_and_adjust_builder(candidate)
    print('HUB 0.9.82.1: verified exact published base and fixed worker SHA')
