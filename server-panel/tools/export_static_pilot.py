#!/usr/bin/env python3
"""Read-only explicit-file exporter for the FELICE migration pilot test.

Does not discover sites, databases, secrets or cron jobs. Does not connect to
new server. Administrator explicitly supplies a domain, public document root,
and up to 150 relative filenames from that public root. Output is a private
zip for browser upload into the 0.7.7 isolated verification tool.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import stat
import sys
import tempfile
import zipfile

ALLOWED = {'.html', '.htm', '.css', '.js', '.jpg', '.jpeg', '.png', '.webp', '.svg', '.gif', '.ico', '.woff', '.woff2', '.txt'}
MAX_FILE = 4 << 20
MAX_TOTAL = 32 << 20
MAX_COMPRESSED = 12 << 20
MAX_FILES = 150
DOMAIN = re.compile(r'^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$')
SEGMENT = re.compile(r'^[A-Za-z0-9_.-]+$')


def valid_name(name: str) -> bool:
    if len(name) < 1 or len(name) > 160 or '\\' in name or ':' in name or '\0' in name:
        return False
    p = pathlib.PurePosixPath(name)
    if p.is_absolute() or str(p) != name or name.startswith('.'):
        return False
    segments = name.split('/')
    if len(segments) > 11 or any(not part or part in {'.', '..'} or part.startswith('.') or len(part) > 80 or not SEGMENT.fullmatch(part) for part in segments):
        return False
    return p.suffix.lower() in ALLOWED and len('public/' + name) <= 180


def build_pilot_zip(docroot: pathlib.Path, domain: str, names: list[str], output: pathlib.Path) -> dict:
    if len(domain) > 253 or not DOMAIN.fullmatch(domain) or domain.endswith('.local'):
        raise ValueError('Недопустимый домен')
    if not 1 <= len(names) <= MAX_FILES or len(set(names)) != len(names):
        raise ValueError('Нужно явно указать 1–150 уникальных файлов')
    if not docroot.is_dir() or docroot.is_symlink():
        raise ValueError('Каталог public должен существовать и не быть символической ссылкой')
    root = docroot.resolve(strict=True)
    selected: list[tuple[str, bytes]] = []
    total = 0
    for name in sorted(names):
        if not valid_name(name):
            raise ValueError(f'Недопустимый файл: {name}')
        path = root
        for segment in name.split('/'):
            path /= segment
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                raise ValueError(f'Запрещена символическая ссылка: {name}')
        if not path.is_file():
            raise ValueError(f'Нет обычного файла: {name}')
        size = path.stat().st_size
        if size > MAX_FILE:
            raise ValueError(f'Файл больше 4 МБ: {name}')
        data = path.read_bytes()
        if len(data) != size:
            raise ValueError(f'Файл изменился в момент чтения: {name}')
        total += len(data)
        if total > MAX_TOTAL:
            raise ValueError('Превышено ограничение 32 МБ для пакета')
        selected.append((name, data))
    manifest = {
        'schema': 'felice-migration-test/v1',
        'domain': domain,
        'files': [
            {'path': 'public/' + name, 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
            for name, data in selected
        ],
    }
    if output.exists():
        raise ValueError('Выходной архив уже существует; перезапись запрещена')
    temp = None
    try:
        fd, temp = tempfile.mkstemp(prefix='.felice-pilot-', suffix='.zip', dir=output.parent)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'wb') as stream, zipfile.ZipFile(stream, mode='w', compression=zipfile.ZIP_DEFLATED, compresslevel=8) as archive:
            archive.writestr('manifest.json', json.dumps(manifest, separators=(',', ':'), ensure_ascii=False))
            for name, data in selected:
                archive.writestr('payload/public/' + name, data)
        if pathlib.Path(temp).stat().st_size > MAX_COMPRESSED:
            raise ValueError('Тестовый ZIP превышает 12 МБ')
        os.rename(temp, output)
        temp = None
    finally:
        if temp is not None:
            pathlib.Path(temp).unlink(missing_ok=True)
    return {'domain': domain, 'files': len(selected), 'bytes': total, 'output': str(output), 'sha256': hashlib.sha256(output.read_bytes()).hexdigest()}


def main() -> int:
    p = argparse.ArgumentParser(description='FELICE: ручной экспорт публичных статических файлов для проверки передачи')
    p.add_argument('--domain', required=True)
    p.add_argument('--docroot', type=pathlib.Path, required=True)
    p.add_argument('--file', action='append', dest='files', required=True, help='Путь относительно docroot; укажите несколько раз')
    p.add_argument('--output', type=pathlib.Path, required=True)
    a = p.parse_args()
    try:
        print(json.dumps(build_pilot_zip(a.docroot, a.domain, a.files, a.output), ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError) as exc:
        print('Ошибка безопасного экспорта: ' + str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
