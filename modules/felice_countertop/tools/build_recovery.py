#!/usr/bin/env python3
"""Build the two small GitHub recovery releases for installed pre-0.2.6 readers.

Do not put the full HPL release on either original feed. Those readers reserve
4 or 8 MiB per payload file; they must install these two-file bridges first.
The repaired readers use the separate V2 feeds produced by build_release.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests' / 'fixtures' / 'recovery'
RAW_ROOT = 'https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/'
PACKAGE_ROOT = RAW_ROOT + 'releases/'
LEGACY_VERSION = '0.2.4.1'
ENGINE_VERSION = '1.0.1'
CONFIG_PATH = 'system/library/felice_countertop/config.php'
LEGACY_PATH = 'system/library/felice_countertop/updater.php'
ENGINE_PATH = 'system/library/felice_countertop/site_updater.php'

# The fixtures are unchanged files from the exact published source commits.
PINNED = {
    'config-0.2.4.php': {
        'commit': '1d7cea386c3d70eea7df1bfa3cc019411f492975',
        'git_blob': 'deb766130956ac6989ae42112696d7eb84036627',
        'sha256': '79a8fd6b377c608f8c33092b4bd69b633a2b29e21c4dae0ac4336b04726fb39e',
    },
    'updater-0.2.4.php': {
        'commit': '1d7cea386c3d70eea7df1bfa3cc019411f492975',
        'git_blob': 'b808f508ace8e3eedecfb2568dc787922df0b909',
        'sha256': 'c8e2722c616fe6e9e2a2b936ebc34763e80953613e778c33b1d3aef2313c7225',
    },
    'config-0.2.5.php': {
        'commit': '11c7093f6f6b553a80a59a01359aae6d188800bc',
        'git_blob': '6c34a265488ca48fda5591ae1403165d34eba378',
        'sha256': 'b50b28f064b8544b8697bff516333fb08f5f1e13c00fd97a4aeda9f32753e1cf',
    },
    'site-updater-0.2.5.php': {
        'commit': '11c7093f6f6b553a80a59a01359aae6d188800bc',
        'git_blob': '219436ee58dbae3f8881b5ce5ba808b1aa7d44ea',
        'sha256': '51106807f6d16e867cb97826e6312e446917aefd4b507c2d5ffafccb9be5dd53',
    },
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def read_regular(path: Path) -> bytes:
    if not path.is_file() or path.is_symlink():
        raise SystemExit('Expected a regular source file: ' + str(path))
    return path.read_bytes()


def read_pinned(name: str) -> bytes:
    data = read_regular(FIXTURES / name)
    pin = PINNED[name]
    blob = hashlib.sha1(b'blob ' + str(len(data)).encode('ascii') + b'\0' + data).hexdigest()
    if sha256(data) != pin['sha256'] or blob != pin['git_blob']:
        raise SystemExit('Pinned recovery fixture has changed: ' + name)
    return data


def require_constant(source: bytes, constant: str, expected: str) -> None:
    expression = rb'\bconst\s+' + constant.encode('ascii') + rb'\s*=\s*([\'\"])([^\'\"]+)\1\s*;'
    matches = re.findall(expression, source)
    if len(matches) != 1 or matches[0][1].decode('utf-8') != expected:
        raise SystemExit('Recovery source must declare ' + constant + ' = ' + expected)


def build_archive(output: Path, name: str, payload: dict[str, bytes], manifest: dict) -> dict:
    if len(payload) != 2 or set(payload) - {CONFIG_PATH, LEGACY_PATH, ENGINE_PATH}:
        raise SystemExit('A recovery bridge must contain exactly its two approved payload files')
    if any(not data or len(data) > 1024 * 1024 for data in payload.values()):
        raise SystemExit('Unexpected recovery payload size')
    manifest['files'] = [{'path': path, 'sha256': sha256(data)} for path, data in sorted(payload.items())]
    manifest_name = ('felice-countertop-package.json' if manifest['schema'] == 'felice.countertop.package.v1'
                     else 'felice-site-package.json')
    entries = {'upload/' + path: data for path, data in payload.items()}
    entries[manifest_name] = json_bytes(manifest)
    archive = output / name
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as package:
        for path, data in sorted(entries.items()):
            info = zipfile.ZipInfo(path, date_time=(2026, 12, 15, 9, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            package.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    with zipfile.ZipFile(archive) as package:
        if package.testzip() is not None or len(package.namelist()) != 3:
            raise SystemExit('Invalid recovery archive: ' + name)
        for item in manifest['files']:
            if sha256(package.read('upload/' + item['path'])) != item['sha256']:
                raise SystemExit('Recovery archive payload hash mismatch: ' + item['path'])
    return {
        'archive': name, 'version': manifest['version'], 'payload_files': len(payload),
        'payload_bytes': sum(map(len, payload.values())), 'zip_bytes': archive.stat().st_size,
        'sha256': sha256(archive.read_bytes()), 'files': manifest['files'],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'dist')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    pinned = {name: read_pinned(name) for name in PINNED}
    legacy = read_regular(ROOT / 'upload' / LEGACY_PATH)
    engine = read_regular(ROOT / 'upload' / ENGINE_PATH)
    require_constant(legacy, 'FEED', RAW_ROOT + 'latest-countertop-v2.json')
    require_constant(engine, 'FEED', RAW_ROOT + 'latest-site-v2.json')
    require_constant(engine, 'VERSION', ENGINE_VERSION)
    old_config = pinned['config-0.2.4.php']
    require_constant(old_config, 'VERSION', '0.2.4')
    old_marker = b"const VERSION = '0.2.4';"
    if old_config.count(old_marker) != 1:
        raise SystemExit('Unexpected pinned 0.2.4 config format')
    bridge_config = old_config.replace(old_marker, b"const VERSION = '0.2.4.1';", 1)
    # This is deliberately the old config, with only its release marker changed.
    # Customer settings live outside the code and are never bundled or rewritten.
    legacy_report = build_archive(args.output, 'FELICE_COUNTERTOP_v0_2_4_1.ocmod.zip',
                                  {CONFIG_PATH: bridge_config, LEGACY_PATH: legacy}, {
        'schema': 'felice.countertop.package.v1', 'module': 'felice_countertop', 'version': LEGACY_VERSION,
    })
    site_report = build_archive(args.output, 'FELICE_SITE_UPDATER_v1_0_1.ocmod.zip',
                                {ENGINE_PATH: engine, LEGACY_PATH: legacy}, {
        'schema': 'felice.site.package.v1', 'component': 'felice_site_updater', 'version': ENGINE_VERSION,
    })
    compatibility = {'min_opencart': '3.0.0.0', 'max_opencart_exclusive': '4.0.0.0', 'min_php': '7.3.0'}
    legacy_feed = {
        'schema': 'felice.countertop.feed.v1', 'module': 'felice_countertop', 'version': LEGACY_VERSION,
        'package_url': PACKAGE_ROOT + legacy_report['archive'], 'sha256': legacy_report['sha256'],
        **compatibility,
        'notes': 'Шаг 1 из 2: исправление расхода памяти при установке обновлений. Небольшой пакет заменяет только механизм обновления и отметку его версии. После установки обновите страницу и снова проверьте обновления: следующим будет актуальный полный выпуск калькулятора. Настройки и тарифы сохраняются.',
    }
    site_release = {
        'component': 'felice_site_updater', 'name': 'Центр обновлений сайта', 'version': ENGINE_VERSION,
        'package_schema': 'felice.site.package.v1', 'package_url': PACKAGE_ROOT + site_report['archive'],
        'sha256': site_report['sha256'], **compatibility,
        'notes': 'Шаг 1 из 2: исправление расхода памяти центра обновлений сайта. После установки обновите страницу и снова проверьте обновления: следующим будет актуальный полный выпуск калькулятора. Версия калькулятора, настройки и тарифы на этом шаге не меняются.',
    }
    (args.output / 'latest-countertop.json').write_bytes(json_bytes(legacy_feed))
    (args.output / 'latest-site.json').write_bytes(json_bytes({'schema': 'felice.site.feed.v1', 'releases': [site_release]}))
    report = {
        'legacy_bridge': legacy_report, 'site_bridge': site_report,
        'original_feeds_only_offer_bridges': True, 'payload_count_per_bridge': 2,
        'legacy_config_preserved_except_version': True, 'site_bridge_changes_hpl_config': False,
        'next_feeds': ['latest-countertop-v2.json', 'latest-site-v2.json'], 'pinned_sources': PINNED,
    }
    (args.output / 'RECOVERY_CHECKS.json').write_bytes(json_bytes(report))
    (args.output / 'RECOVERY_SHA256SUMS.txt').write_text(
        ''.join(item['sha256'] + '  ' + item['archive'] + '\n' for item in (legacy_report, site_report)),
        encoding='utf-8')
    print(json.dumps({key: value for key, value in report.items() if key != 'pinned_sources'}, ensure_ascii=False))


if __name__ == '__main__':
    main()
