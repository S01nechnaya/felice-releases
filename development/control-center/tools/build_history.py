#!/usr/bin/env python3
"""Read-only inventory of CRM release archives, independent of latest-*.json.

Run --write --commit <full local Git SHA> after committing new archives. The
default --check needs only the matching files, including on shallow checkouts.
Historical variants are evidence of package contents, not installation advice.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile

HERE = Path(__file__).resolve().parents[1]
ROOT = HERE.parents[1]
OUTPUT = HERE / 'plugins' / 'felice_control' / 'history' / 'versions.json'
COMMIT = 'caf482a5127658dc015a2a06a1011fb5dc7ae5c0'
RAW = 'https://raw.githubusercontent.com/S01nechnaya/felice-releases'
CHANNELS = ('hub', 'finance', 'mail', 'messengers', 'catalog')
ARCHIVE = re.compile(r'FELICE_(HUB|FINANCE|MAIL|MESSENGERS|CATALOG)_v(\d+(?:_\d+)+)_[A-Z][A-Z0-9_]*\.tar\.gz')
VERSION = re.compile(r'[0-9]+(?:\.[0-9]+)+')
HASH = re.compile(r'[a-f0-9]{64}')
# This release used a HUB filename before Control had a separate prefix.
CONTROL_ONLY = 'FELICE_HUB_v0_9_75_2_CONTROL_THREE_CHANNELS.tar.gz'
LEGACY_HUB = {'0.9.76', '0.9.77', '0.9.78'}
MAX_ARCHIVE = 30 * 1024 * 1024


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate JSON key: {key}')
        result[key] = value
    return result


def allowed_path(channel, name):
    if (len(name) > 240 or not re.fullmatch(r'[A-Za-z0-9_./-]+', name)
            or any(part in ('', '.', '..') for part in name.split('/'))):
        return False
    if channel == 'hub':
        return (name == 'felice_private/module_manifest.json'
                or name.startswith(('felice_private/hub/app/', 'felice_hub/modules/', 'felice_hub/classes/'))
                and not name.startswith(('felice_hub/modules/control_center/', 'felice_hub/classes/control_'))
                and name != 'felice_hub/classes/updater.php')
    return name.startswith(f'felice_{channel}/') or (channel == 'mail' and name == 'crm_cron/felice_mail.php')


def inspect_package(raw, channel, release):
    """Check all declared payload bytes without extracting or running PHP."""
    native = channel == 'hub'
    manifest = 'felice-update.json' if native else 'felice-control.json'
    if len(raw) > MAX_ARCHIVE:
        raise ValueError('Oversized archive')
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        members = {}
        total = 0
        for member in archive:
            total += member.size
            if (not member.isfile() or member.name in members or len(members) >= 300
                    or not 0 <= member.size <= 12 * 1024 * 1024 or total > 70 * 1024 * 1024):
                raise ValueError('Invalid or duplicate archive member')
            members[member.name] = member
        if manifest not in members:
            raise ValueError(f'Missing {manifest}')
        meta = json.load(archive.extractfile(members[manifest]), object_pairs_hook=unique_keys)
        if not isinstance(meta, dict) or meta.get('release') != release:
            raise ValueError('Version mismatch')
        if native:
            legacy = release in LEGACY_HUB and 'component' not in meta
            if (meta.get('schema') != 'felice.update.v1'
                    or not (legacy or meta.get('component') == 'hub')
                    or meta.get('module', 'hub') != 'hub'):
                raise ValueError('Unknown HUB component')
        elif (meta.get('schema') != 'felice.control.v1' or meta.get('module') != channel
              or meta.get('component', channel) != channel):
            raise ValueError('Module mismatch')
        base = meta.get('base_release')
        if base is not None and (not isinstance(base, str) or not VERSION.fullmatch(base)):
            raise ValueError('Invalid base version')
        files = meta.get('files')
        if not isinstance(files, dict) or not files or set(members) != {manifest, *('payload/' + k for k in files)}:
            raise ValueError('Archive differs from declared file list')
        for name, spec in files.items():
            if not allowed_path(channel, name) or not isinstance(spec, dict):
                raise ValueError(f'Unexpected path or metadata: {name}')
            member = members['payload/' + name]
            if type(spec.get('size')) is not int or member.size != spec['size']:
                raise ValueError(f'Payload size mismatch: {name}')
            content = archive.extractfile(member).read()
            if hashlib.sha256(content).hexdigest() != spec.get('sha256'):
                raise ValueError(f'Payload checksum mismatch: {name}')
            # The three historical HUB releases have optional audit-only hashes.
            before_key = ('before_sha256_for_audit_only' if native and release in LEGACY_HUB
                          else 'before_sha256')
            before = spec.get(before_key)
            if (before_key == 'before_sha256' and before_key not in spec) or (before is not None and
                    (not isinstance(before, str) or not HASH.fullmatch(before))):
                raise ValueError(f'Invalid pre-update metadata: {name}')
            if name in ('felice_private/module_manifest.json', 'felice_finance/module_manifest.json'):
                module = json.loads(content, object_pairs_hook=unique_keys)
                if (not isinstance(module, dict) or module.get('version') != release
                        or module.get('release', release) != release):
                    raise ValueError('Payload module version differs from release')
        return base


def git_archives(commit):
    """Require the exact committed paths and blobs before writing pinned links."""
    data = subprocess.check_output(
        ['git', '-C', str(ROOT), 'ls-tree', '-r', '-z', commit, '--', 'releases/'],
        env={**os.environ, 'GIT_NO_LAZY_FETCH': '1'})
    result = {}
    for item in data.split(b'\0'):
        if not item:
            continue
        header, path = item.decode().split('\t', 1)
        mode, kind, oid = header.split()
        name = path.removeprefix('releases/')
        if not ARCHIVE.fullmatch(name) or name == CONTROL_ONLY:
            continue
        if kind != 'blob' or mode not in ('100644', '100755'):
            raise ValueError(f'Not a regular Git file: {name}')
        result[name] = oid
    return result


def inventory(directory, commit, *, verify_git=False):
    if not re.fullmatch('[a-f0-9]{40}', commit):
        raise ValueError('Expected full commit SHA')
    snapshot = git_archives(commit) if verify_git else None
    channels = {key: [] for key in CHANNELS}
    for path in sorted(directory.glob('*.tar.gz')):
        match = ARCHIVE.fullmatch(path.name)
        if not match or path.name == CONTROL_ONLY:
            continue
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_ARCHIVE:
            raise ValueError(f'Invalid archive file: {path.name}')
        raw = path.read_bytes()
        if snapshot is not None:
            oid = hashlib.sha1(f'blob {len(raw)}\0'.encode() + raw, usedforsecurity=False).hexdigest()
            if snapshot.pop(path.name, None) != oid:
                raise ValueError(f'Archive differs from pinned commit: {path.name}')
        channel = match[1].lower()
        release = match[2].replace('_', '.')
        base = inspect_package(raw, channel, release)
        channels[channel].append({
            'release': release, 'base_release': base, 'archive': path.name,
            'sha256': hashlib.sha256(raw).hexdigest(), 'size': len(raw),
            'url': f'{RAW}/{commit}/releases/{path.name}',
        })
    if snapshot:
        raise ValueError(f'Missing committed archives: {sorted(snapshot)}')
    for records in channels.values():
        # Stable sort keeps distinct alternatives alphabetically within a version.
        records.sort(key=lambda row: tuple(map(int, row['release'].split('.'))), reverse=True)
    return {'schema': 'felice.control.history.v1', 'channels': channels}


def encode(data):
    return (json.dumps(data, ensure_ascii=False, indent=2) + '\n').encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--commit', default=COMMIT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--check', action='store_true', help='Compare snapshot to the stored index (default)')
    mode.add_argument('--write', action='store_true', help='Generate the history index from verified Git blobs')
    args = parser.parse_args()
    history = inventory(ROOT / 'releases', args.commit, verify_git=args.write)
    data = encode(history)
    if args.write:
        OUTPUT.parent.mkdir(parents=True, exist_ok=True)
        OUTPUT.write_bytes(data)
    elif OUTPUT.read_bytes() != data:
        raise SystemExit('History index does not match local archives and pinned commit')
    print({name: len(rows) for name, rows in history['channels'].items()})


if __name__ == '__main__':
    main()
