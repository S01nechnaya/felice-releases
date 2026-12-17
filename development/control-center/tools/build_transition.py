#!/usr/bin/env python3
"""Build a deterministic, self-contained FELICE transition wizard from reviewed sources.

Unpacking adds only plugins/felice_transition. New module files and legacy
route replacements are inert data until the wizard has verified the target.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import stat
from zipfile import BadZipFile, ZipFile, ZipInfo, ZIP_STORED

if __package__:
    from . import transition
else:
    import transition

DEV = Path(__file__).resolve().parents[1]
PREFIX = 'plugins/felice_transition/'
WIZARD = (
    'classes/config.php',
    'classes/engine.php',
    'modules/wizard/actions/index.php',
    'modules/wizard/views/index.php',
)
PAYLOAD = 'classes/payload.php'
MODULES = (
    'felice_control/classes/control.php',
    'felice_control/classes/generic.php',
    'felice_control/classes/health.php',
    'felice_control/classes/hub_adapter.php',
    'felice_control/classes/registry.php',
    'felice_control/classes/storage.php',
    'felice_control/classes/transport.php',
    'felice_control/history/versions.json',
    'felice_control/menu.php',
    'felice_control/module_manifest.json',
    'felice_control/modules/control_center/actions/index.php',
    'felice_control/modules/control_center/views/index.php',
    'felice_messengers/classes/inbox.php',
    'felice_messengers/menu.php',
    'felice_messengers/module_manifest.json',
    'felice_messengers/modules/inbox/actions/index.php',
    'felice_messengers/modules/inbox/views/index.php',
)
# The isolated C6 experiment must never be in a web distribution.
EXCLUDED = ('felice_control/classes/c6.php',)
PRIVATE_TEXT = re.compile(
    rb'''-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|'''
    rb'''(?:password|access_token|api_key|client_secret)['"]?\s*(?:=>|=|:)\s*['"][^'"\r\n]{6,}['"]''',
    re.I,
)


def sources(folder: Path, names: tuple[str, ...], excluded=()) -> dict[str, bytes]:
    """Fail on extra files rather than shipping a developer's working tree."""
    if folder.resolve(strict=True) != folder or not folder.is_dir():
        raise ValueError(f'Unsafe source directory: {folder.name}')
    allowed = set(names) | set(excluded)
    parents = {p.as_posix() for name in allowed for p in Path(name).parents}
    for path in folder.rglob('*'):
        rel = path.relative_to(folder).as_posix()
        if path.is_symlink() or (rel not in parents if path.is_dir() else rel not in allowed):
            raise ValueError(f'Unexpected file or link: {rel}')
    result = {}
    for rel in names:
        path = transition.regular_file(folder, rel)
        info = path.stat()
        if info.st_nlink != 1 or not 0 < info.st_size <= 2 * 1024 * 1024:
            raise ValueError(f'Unexpected source type or size: {rel}')
        data = path.read_bytes()
        if b'\0' in data or PRIVATE_TEXT.search(data):
            raise ValueError(f'Unexpected binary or private material in {rel}')
        if rel.endswith('.php') and not data.startswith(b'<?php'):
            raise ValueError(f'Unexpected PHP source: {rel}')
        if rel.endswith('.json') and not isinstance(json.loads(data), dict):
            raise ValueError(f'Unexpected JSON source: {rel}')
        result[rel] = data
    return result


def pack(data: bytes) -> dict[str, str]:
    return {'sha256': hashlib.sha256(data).hexdigest(),
            'data': base64.b64encode(data).decode('ascii')}


def payload_php(files: dict[str, bytes]) -> bytes:
    before = {name: [digest] for name, digest in transition.BEFORE.items()}
    for name, digest in transition.UPDATES_LF.items():
        before[name].append(digest)
    payload = {
        'schema': 'felice.transition.v1',
        'files': {name: pack(data) for name, data in files.items()},
        'before': before,
        'after': transition.after_hashes(),
        'replacements': {name: pack(data) for name, data in transition.REPLACEMENTS.items()},
    }
    encoded = base64.b64encode(json.dumps(payload, separators=(',', ':')).encode('ascii'))
    return b"<?php\nreturn json_decode(base64_decode('" + encoded + b"', true), true, 64, JSON_THROW_ON_ERROR);\n"


def archive_bytes(entries: dict[str, bytes]) -> bytes:
    # Stored entries give identical output across zlib versions and platforms.
    buffer = io.BytesIO()
    with ZipFile(buffer, 'w', compression=ZIP_STORED) as archive:
        for name in sorted(entries):
            member = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            member.create_system = 3
            member.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(member, entries[name])
    data = buffer.getvalue()
    with ZipFile(io.BytesIO(data)) as check:
        if check.namelist() != sorted(entries) or check.testzip() is not None:
            raise ValueError('Wizard ZIP verification failed')
        for member in check.infolist():
            if not stat.S_ISREG(member.external_attr >> 16) or check.read(member) != entries[member.filename]:
                raise ValueError(f'Wizard ZIP content mismatch: {member.filename}')
    return data


def build(output: Path) -> str:
    """Write one new ZIP or verify an identical previous build. Return SHA-256."""
    output = Path(output).absolute()
    if output.suffix.lower() != '.zip' or output.is_symlink() or output.parent.resolve(strict=True) != output.parent:
        raise ValueError('Choose a ZIP path in an existing directory without links')
    wizard_dir = DEV / 'transition' / PREFIX
    if output.is_relative_to(wizard_dir) or output.is_relative_to(DEV / 'plugins'):
        raise ValueError('Keep build output outside the source plugins')
    entries = sources(wizard_dir, WIZARD)
    entries[PAYLOAD] = payload_php(sources(DEV / 'plugins', MODULES, EXCLUDED))
    data = archive_bytes({PREFIX + name: raw for name, raw in entries.items()})
    if not output.exists():
        with output.open('xb') as stream:
            stream.write(data)
    if not output.is_file() or output.stat().st_size != len(data) or output.read_bytes() != data:
        raise ValueError('ZIP on disk differs from expected build. Use a new destination.')
    return hashlib.sha256(data).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='Path to a new transition ZIP')
    args = parser.parse_args()
    try:
        digest = build(args.output)
    except (OSError, ValueError, BadZipFile) as exc:
        parser.error(str(exc))
    print(f'{digest}  {args.output.name}')


if __name__ == '__main__':
    main()
