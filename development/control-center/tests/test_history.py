"""Offline checks for the pinned, read-only archive inventory."""
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import build_history as history


RELEASES = history.ROOT / 'releases'
PIN = 'caf482a5127658dc015a2a06a1011fb5dc7ae5c0'


class HistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = json.loads(history.OUTPUT.read_bytes())
        cls.channels = cls.index['channels']

    def test_reproducible_snapshot(self):
        for _ in range(2):
            data = history.inventory(RELEASES, PIN)
            self.assertEqual(history.encode(data), history.OUTPUT.read_bytes())
        self.assertEqual(self.index['schema'], 'felice.control.history.v1')
        self.assertEqual({k: len(v) for k, v in self.channels.items()},
                         {'hub': 13, 'finance': 17, 'mail': 4, 'messengers': 0, 'catalog': 3})

    def test_exact_published_archive_bytes_and_feed_references(self):
        archives = set()
        for channel, rows in self.channels.items():
            versions = [tuple(map(int, row['release'].split('.'))) for row in rows]
            self.assertEqual(versions, sorted(versions, reverse=True))
            for row in rows:
                name = row['archive']
                self.assertEqual(Path(name).name, name)
                self.assertTrue(name.startswith(f'FELICE_{channel.upper()}_v'))
                self.assertNotIn(name, archives)
                archives.add(name)
                content = (RELEASES / name).read_bytes()
                self.assertEqual(row['sha256'], hashlib.sha256(content).hexdigest())
                self.assertEqual(row['size'], len(content))
                self.assertEqual(row['url'], 'https://raw.githubusercontent.com/'
                                 f'S01nechnaya/felice-releases/{PIN}/releases/{name}')
            if channel == "messengers" and not rows:
                continue
            feed = json.loads((history.ROOT / f'latest-{channel}.json').read_bytes())
            self.assertIn((feed['release'], feed['sha256'], Path(feed['download_url']).name),
                          [(r['release'], r['sha256'], r['archive']) for r in rows])
        self.assertEqual({f.name for f in RELEASES.glob('*.tar.gz')} - archives, {
            'FELICE_CONTROL_v0_9_78_1_CATALOG_CHANNEL.tar.gz',
            'FELICE_CONTROL_v0_9_80_1_CATALOG_BOOTSTRAP.tar.gz',
            'FELICE_HUB_v0_9_75_2_CONTROL_THREE_CHANNELS.tar.gz',
        })

    def test_finance_preserves_distinct_alternatives(self):
        for release, count in [('0.6.6.0', 5), ('0.6.6.1', 2), ('0.6.6.2', 2)]:
            group = [r for r in self.channels['finance'] if r['release'] == release]
            self.assertEqual(len(group), count)
            # The two SALES_PAYROLL names point to the same committed bytes.
            self.assertEqual(len({r['sha256'] for r in group}), 4 if release == '0.6.6.0' else count)
            names = [r['archive'] for r in group]
            self.assertEqual(names, sorted(names))
            if release == '0.6.6.0':
                self.assertEqual({r['base_release'] for r in group}, {'0.6.5.6.6', '0.6.5.6.7'})

    def test_unknown_packages_ignored_and_unverified_blobs_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('FELICE_SITE_v2_1_UPDATE.tar.gz', 'OTHER_v1_0_OTHER.tar.gz',
                         'FELICE_CONTROL_v2_0_UPGRADE.tar.gz', history.CONTROL_ONLY):
                (root / name).write_bytes(b'ignored')
            self.assertFalse(any(history.inventory(root, PIN)['channels'].values()))
            with self.assertRaises(ValueError):
                history.inventory(root, 'main')
            name = self.channels['mail'][0]['archive']
            with patch.object(history, 'git_archives', return_value={name: '0' * 40}):
                with self.assertRaisesRegex(ValueError, 'Missing committed'):
                    history.inventory(root, PIN, verify_git=True)
                (root / name).write_bytes((RELEASES / name).read_bytes())
                with self.assertRaisesRegex(ValueError, 'differs from pinned'):
                    history.inventory(root, PIN, verify_git=True)


def package(*, path='felice_mail/entry.php', spec=None, metadata=None, extra=None):
    content = b'payload'
    fields = {'sha256': hashlib.sha256(content).hexdigest(), 'size': len(content),
              'before_sha256': None, **(spec or {})}
    manifest = {'schema': 'felice.control.v1', 'module': 'mail', 'release': '1.0',
                'files': {path: fields}, **(metadata or {})}
    entries = [('felice-control.json', json.dumps(manifest).encode()), ('payload/' + path, content)]
    if extra:
        entries.append((extra, b'extra'))
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode='w:gz') as archive:
        for name, value in entries:
            member = tarfile.TarInfo(name)
            member.size = len(value)
            archive.addfile(member, io.BytesIO(value))
    return raw.getvalue()


class ManifestTests(unittest.TestCase):
    def test_valid_package_without_base(self):
        self.assertIsNone(history.inspect_package(package(), 'mail', '1.0'))

    def test_inconsistent_packages_rejected(self):
        cases = [
            {'spec': {'size': 0}}, {'spec': {'sha256': '0' * 64}},
            {'spec': {'before_sha256': 'wrong'}}, {'metadata': {'module': 'finance'}},
            {'metadata': {'release': '2.0'}}, {'metadata': {'base_release': 'main'}},
            {'metadata': {'component': 'control'}}, {'path': 'felice_mail/../escape'},
            {'path': 'felice_catalog/file.php'}, {'extra': 'payload/extra'},
            {'extra': 'felice-control.json'}, {'metadata': {'files': {}}},
        ]
        for options in cases:
            with self.subTest(options=options), self.assertRaises(ValueError):
                history.inspect_package(package(**options), 'mail', '1.0')

    def test_legacy_hub_control_is_not_a_module(self):
        raw = (RELEASES / history.CONTROL_ONLY).read_bytes()
        with self.assertRaisesRegex(ValueError, 'Unknown HUB component'):
            history.inspect_package(raw, 'hub', '0.9.75.2')


if __name__ == '__main__':
    unittest.main()
