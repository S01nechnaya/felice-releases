#!/usr/bin/env python3
"""C6 adaptation of tools/build_management_release.py from HUB source .81.

Build a *test* HUB-only delta against reconstructed .84, not a published
release. Never writes the feed, touches a working server or installs anything.
The previous deterministic felice.update.v1 tar/gzip format is preserved.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile
import tempfile

import check_084_basis
import stage_hub1_overlay as staging

VERSION = '1.0.0'
BASE = '0.9.84'
EPOCH = 1797292800  # fixed archive metadata; not the release date
SOURCE_SHA = '6599279a26f9f317aa2b07a9cc549c451715b51e1fc551a24137b6a0d7257c27'
MODULE = 'felice_private/module_manifest.json'
AGENT = 'felice_private/hub/app/agent_release_manifest.json'
WORKER = 'felice_private/hub/app/unified_agent.py'
FILENAME = 'FELICE_HUB_v1_0_0_MANAGEMENT.tar.gz'
UPDATER = 'felice_hub/classes/updater.php'
BRIDGE_FILENAME = 'FELICE_HUB_v0_9_84_UPDATER_PREPARATION_TEST.tar.gz'
BRIDGE_CHECK = 'FELICE_HUB_v0_9_84_UPDATER_PREPARATION_TEST_CHECK.json'
OLD_UPDATER_SHA = 'cbe9224ee036a645fe7c94490a57b0de1b6b849b3b0428722f21ede755c93f10'


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def json_bytes(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def sources(root: Path) -> dict[str, bytes]:
    """Inventory the exact code-only stage. Reject rather than omit surprises."""
    result = {}
    for folder in ('felice_hub', 'felice_private'):
        for path in sorted((root / folder).rglob('*')):
            if path.is_symlink():
                raise RuntimeError(f'Symlink in staged tree: {path}')
            if path.is_dir():
                continue
            name = path.relative_to(root).as_posix()
            allowed = (name == MODULE or
                       re.fullmatch(r'felice_private/hub/app/[A-Za-z0-9_./-]+\.(?:py|json)', name) or
                       re.fullmatch(r'felice_hub/(?:classes|modules)/[A-Za-z0-9_./-]+\.php', name) or
                       name == 'felice_hub/menu.php')
            if not allowed or '..' in name or len(name) > 240:
                raise RuntimeError(f'Unexpected file in code-only stage: {name}')
            result[name] = path.read_bytes()
    if not {MODULE, AGENT, WORKER}.issubset(result):
        raise RuntimeError('Required HUB version files missing')
    return dict(sorted(result.items()))


def baseline(target: Path) -> dict[str, bytes]:
    check_084_basis.verify()
    if sha(staging.SOURCE_ZIP.read_bytes()) != SOURCE_SHA:
        raise RuntimeError('Source .81 does not match the reviewed ZIP')
    target.mkdir()
    staging._load_base(target)
    prior = '0.9.81'
    for key in staging.CHAIN:
        staging._apply_release(target, key, prior)
        prior = key.replace('_', '.')
    if prior != BASE:
        raise RuntimeError('Unexpected base version')
    return sources(target)


def record(raw: bytes) -> dict:
    return {'sha256': sha(raw), 'size': len(raw)}


def prepared_updater() -> bytes:
    """The separately delivered existing native updater, not a new installer."""
    old = (staging.DEV / 'fixtures/native_updater.php').read_bytes()
    if sha(old) != OLD_UPDATER_SHA:
        raise RuntimeError('Original native updater differs from reviewed bytes')
    raw = (staging.DEV / 'delivery/native_updater_hardened.php').read_bytes()
    if sha(raw) == OLD_UPDATER_SHA:
        raise RuntimeError('Prepared updater is not the hardened implementation')
    return raw


def manifests(files: dict[str, bytes]) -> None:
    # The prepared updater is an installed prerequisite of the candidate,
    # included in the component inventory but NOT delivered by the 1.0 delta.
    if UPDATER in files and files[UPDATER] != prepared_updater():
        raise RuntimeError('Unexpected staged updater')
    files[UPDATER] = prepared_updater()
    worker = files[WORKER]
    old = b'VERSION = "0.9.84"'
    if worker.count(old) != 1:
        raise RuntimeError('Worker version anchor changed')
    files[WORKER] = worker.replace(old, b'VERSION = "1.0.0"', 1)

    module = json.loads(files[MODULE])
    release = json.loads(files[AGENT])
    if any(module.get(k) != BASE for k in ('version', 'release', 'agent')) or release.get('release_version') != BASE:
        raise RuntimeError('Staged versions do not match exact .84')
    module.update(version=VERSION, release=VERSION, agent=VERSION,
                  requires_agent_restart=True, verified_worker_restart=False,
                  hotfix='1.0.0: approved C1-C5 integration; final release candidate requires C6 acceptance.')
    # The published .84 manifest uses the full governance architecture descriptor,
    # not the original short "unified-agent" label. Keep it byte-for-byte as a
    # value; only the native updater's recognition of this family needs repair.
    architecture = module.get('architecture')
    if not isinstance(architecture, str) or not re.fullmatch(
            r'unified-agent(?:-governance-v1(?: \+ [a-z0-9-]+)*)?', architecture):
        raise RuntimeError('Unexpected native HUB architecture')
    module['hub1_release_1_0_0'] = {
        'base_release': BASE, 'approval_is_execution': False,
        'direct_executor': 'one_exact_negative_phrase_with_separate_confirmation_and_readback',
        'other_unsupported_actions': 'manual_project_only',
        'live_server_acceptance': 'not_performed_by_build',
    }
    files[MODULE] = json_bytes(module)

    components, frontend = {}, {}
    for name in sorted(files):
        if name == AGENT:
            continue  # no self hash cycle
        if name.startswith('felice_private/'):
            components[name[len('felice_private/'):]] = record(files[name])
        else:
            frontend[name] = record(files[name])
    # Keep historical fields, but never silently discard an existing component.
    if not set(release['components']).issubset(components) or not set(release['frontend_components']).issubset(frontend):
        raise RuntimeError('Rebuilt manifest omits existing components')
    release.update(release_version=VERSION, base_versions=[BASE], production_verified=False,
                   description='FELICE HUB 1.0.0 — isolated C6 candidate, not published or installed.',
                   components=components, frontend_components=frontend)
    files[AGENT] = json_bytes(release)


def encode_archive(members: dict[str, bytes]) -> bytes:
    tar_bytes = io.BytesIO()
    with tarfile.open(fileobj=tar_bytes, mode='w', format=tarfile.USTAR_FORMAT) as archive:
        for name, raw in sorted(members.items()):
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(raw), 0o644, EPOCH
            info.uid = info.gid = 0
            info.uname = info.gname = ''
            archive.addfile(info, io.BytesIO(raw))
    payload = gzip.compress(tar_bytes.getvalue(), compresslevel=9, mtime=EPOCH)
    with tarfile.open(fileobj=io.BytesIO(payload), mode='r:gz') as archive:
        if archive.getnames() != sorted(members):
            raise RuntimeError('Archive paths differ from manifest')
        for name, raw in members.items():
            entry = archive.getmember(name)
            if not entry.isfile() or archive.extractfile(entry).read() != raw:
                raise RuntimeError(f'Archive verification failed: {name}')
    return payload


def build_bridge(destination: Path) -> dict:
    """Produce a test-only, same-version, one-file native preparation archive.

    The legacy updater verifies archive integrity and backs up the replaced
    file, but cannot enforce its own before_sha256. Do not equate this with
    a guarded first delivery; the remaining prerequisite is explicit.
    No module/worker version change, publication or production installation.
    """
    check_084_basis.verify()
    destination = destination.resolve()
    if destination == staging.ROOT or staging.ROOT in destination.parents:
        raise RuntimeError('Build destination must be outside the repository')
    if destination.exists() and any(destination.iterdir()):
        raise RuntimeError('Build destination must be empty')
    destination.mkdir(parents=True, exist_ok=True)
    raw = prepared_updater()
    manifest = {'schema': 'felice.update.v1', 'release': BASE,
                'base_release': BASE, 'component': 'hub',
                'requires_agent_restart': False,
                'description': 'Isolated updater preparation test only.',
                'files': {UPDATER: {**record(raw), 'before_sha256': OLD_UPDATER_SHA}}}
    payload = encode_archive({'felice-update.json': json_bytes(manifest),
                              'payload/' + UPDATER: raw})
    report = {'schema': 'felice.hub.updater-preparation.test.v1',
              'archive': BRIDGE_FILENAME, **record(payload),
              'release': BASE, 'changed_files': manifest['files'],
              'legacy_before_sha256_enforced': False,
              'publication_authorized': False,
              'status': 'isolated_preparation_test_not_accepted'}
    (destination / BRIDGE_FILENAME).write_bytes(payload)
    (destination / BRIDGE_CHECK).write_bytes(json_bytes(report))
    return report


def build(destination: Path) -> dict:
    destination = destination.resolve()
    if destination == staging.ROOT or staging.ROOT in destination.parents:
        raise RuntimeError('Build destination must be outside the repository')
    if destination.exists() and any(destination.iterdir()):
        raise RuntimeError('Build destination must be empty')
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='felice-hub1-build-') as tmp:
        base_files = baseline(Path(tmp) / 'base')
        target = Path(tmp) / 'stage'
        staging.stage(target)
        files = sources(target)
        if set(base_files) - set(files):
            raise RuntimeError('Stage removes previous files; delta has no removal contract')
        manifests(files)
        # Require the actually installed hardened updater before the first
        # 1.0 write. The original code-only .84 source excludes updater.php.
        if UPDATER in base_files:
            raise RuntimeError('Unexpected updater in reconstructed baseline')
        base_files[UPDATER] = prepared_updater()
    changed = {}
    for name, raw in sorted(files.items()):
        before = sha(base_files[name]) if name in base_files else None
        if sha(raw) != before:
            changed[name] = {**record(raw), 'before_sha256': before}
    manifest = {'schema': 'felice.update.v1', 'release': VERSION, 'base_release': BASE,
                'component': 'hub', 'requires_agent_restart': True,
                'description': 'FELICE HUB 1.0.0 — C6 isolated test candidate.',
                'base_files': {name: sha(raw) for name, raw in sorted(base_files.items())},
                'files': changed}
    members = {'felice-update.json': json_bytes(manifest)}
    members.update({'payload/' + name: files[name] for name in changed})
    payload = encode_archive(members)
    (destination / FILENAME).write_bytes(payload)
    report = {
        'schema': 'felice.management.package-check.v1',
        'release': VERSION, 'base_release': BASE, 'archive': FILENAME,
        **record(payload), 'changed_files': changed,
        'release_component_count': len(files) - 1,
        'archive_hashes_verified': True, 'self_hash_cycle': False,
        'live_server_installed': False, 'live_worker_restarted': False,
        'worker_sha256': sha(files[WORKER]),
        'status': 'isolated_test_candidate_not_accepted',
        'native_install_and_rollback_verified': False,
    }
    (destination / 'FELICE_HUB_v1_0_0_PACKAGE_CHECK.json').write_bytes(json_bytes(report))
    (destination / 'felice-update.json').write_bytes(json_bytes(manifest))
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--updater-preparation-test', action='store_true')
    args = parser.parse_args()
    result = build_bridge(args.output) if args.updater_preparation_test else build(args.output)
    print(json.dumps({key: value for key, value in result.items() if key != 'changed_files'}, ensure_ascii=False))
