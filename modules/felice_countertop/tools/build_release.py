#!/usr/bin/env python3
"""Build and validate the module-scoped FELICE Countertop installer and feed."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import zipfile

VERSION = '0.2.7'
MODULE = 'felice_countertop'
ROOT = Path(__file__).resolve().parents[1]
PREFIX = 'https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/releases/'

# Native OpenCart 3.0.3.8 marketplace/install.php checks directories as well as
# files. Keep this early build guard in addition to the actual PHP installer test.
NATIVE_INSTALL_PREFIXES = (
    'admin/controller/extension/', 'admin/language/', 'admin/model/extension/',
    'admin/view/image/', 'admin/view/javascript/', 'admin/view/stylesheet/',
    'admin/view/template/extension/', 'catalog/controller/extension/',
    'catalog/language/', 'catalog/model/extension/', 'catalog/view/javascript/',
    'catalog/view/theme/', 'system/config/', 'system/library/', 'image/catalog/',
)


def native_install_path_allowed(path: str) -> bool:
    return any(
        (len(path) < len(prefix) and prefix.startswith(path))
        or (len(path) > len(prefix) and path.startswith(prefix))
        for prefix in NATIVE_INSTALL_PREFIXES
    )


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def owned(path: str) -> bool:
    p = PurePosixPath(path)
    if p.is_absolute() or '..' in p.parts or '\\' in path:
        return False
    singles = {
        'admin/controller/extension/module/felice_countertop.php',
        'admin/view/template/extension/module/felice_countertop.twig',
        'admin/view/javascript/felice_countertop_admin.js',
        'admin/view/stylesheet/felice_countertop_admin.css',
        'catalog/controller/extension/module/felice_countertop.php',
    }
    prefixes = (
        'system/library/felice_countertop/',
        'catalog/view/javascript/felice_countertop/',
        'catalog/view/stylesheet/felice_countertop/',
    )
    if path in singles or path.startswith(prefixes):
        return True
    if path.startswith(('admin/language/', 'catalog/language/')):
        return path.endswith('/extension/module/felice_countertop.php')
    if path.startswith('catalog/view/theme/default/template/extension/module/'):
        return p.name.startswith('felice_countertop') and p.suffix == '.twig'
    return False


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT / 'dist')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    payload: dict[str, bytes] = {}
    for path in sorted((ROOT / 'upload').rglob('*')):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT / 'upload').as_posix()
        if not owned(rel) or path.is_symlink():
            raise SystemExit('Not a module-owned file: ' + rel)
        payload[rel] = path.read_bytes()
    if not payload:
        raise SystemExit('No payload')
    destinations = set(payload)
    for path in payload:
        destinations.update(p.as_posix() for p in PurePosixPath(path).parents if p.as_posix() != '.')
    for destination in sorted(destinations):
        if not native_install_path_allowed(destination):
            raise SystemExit('OpenCart native installer disallows: ' + destination)
    manifest = {
        'schema': 'felice.countertop.package.v1', 'module': MODULE,
        'version': VERSION,
        'files': [{'path': p, 'sha256': sha256(b)} for p, b in payload.items()],
    }
    name = 'FELICE_COUNTERTOP_v' + VERSION.replace('.', '_') + '.ocmod.zip'
    archive = args.output / name
    entries = {'upload/' + p: b for p, b in payload.items()}
    entries['felice-countertop-package.json'] = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode()
    for file in ('install.xml', 'README_RU.md'):
        if (ROOT / file).is_file():
            entries[file] = (ROOT / file).read_bytes()
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for path, data in sorted(entries.items()):
            info = zipfile.ZipInfo(path, date_time=(2026, 12, 15, 9, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            z.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        for item in manifest['files']:
            assert sha256(z.read('upload/' + item['path'])) == item['sha256']
        assert len(z.namelist()) == len(set(z.namelist()))
    digest = sha256(archive.read_bytes())
    feed = {
        'schema': 'felice.countertop.feed.v1', 'module': MODULE,
        'version': VERSION, 'package_url': PREFIX + name, 'sha256': digest,
        'min_opencart': '3.0.0.0', 'max_opencart_exclusive': '4.0.0.0',
        'min_php': '7.3.0',
        'notes': 'Добавлены разные сочетания форматов листов с проверкой количества каждого товара в наличии; варианты под заказ показаны отдельно с недостающим количеством. Для каждой стороны детали можно выбрать черновой рез или чистовую обработку с двумя фасками. При одном соединении автоматически добавляются 2 упаковки стяжек, при двух — 3, по 660 руб. за упаковку по умолчанию. Стяжки выделены отдельной суммой. В итогах и печати указано, что расчёт приблизительный, и предложено связаться со специалистами. Сохранены загрузка PDF-прайса и исправление памяти обновлятора.',
    }
    (args.output / 'latest-countertop-v2.json').write_text(json.dumps(feed, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    site_release = {k: v for k, v in feed.items() if k not in ('schema', 'module')}
    site_release.update({'component': MODULE, 'name': 'Калькулятор столешниц', 'package_schema': 'felice.countertop.package.v1'})
    site_feed = {'schema': 'felice.site.feed.v1', 'releases': [site_release]}
    (args.output / 'latest-site-v2.json').write_text(json.dumps(site_feed, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (args.output / 'SHA256SUMS.txt').write_text(digest + '  ' + name + '\n', encoding='utf-8')
    report = {'version': VERSION, 'payload_files': len(payload), 'zip_bytes': archive.stat().st_size, 'sha256': digest, 'archive_structure': 'PASS', 'file_hashes': 'PASS', 'native_install_paths': 'PASS'}
    (args.output / 'PACKAGE_CHECKS.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
