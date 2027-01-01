"""Verify C6 package bytes against independently reconstructed published .84.

This is the package gate only, not a native installer/rollback test.
"""
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import build_management_release as builder


class PackageGate(unittest.TestCase):
    def test_exact_delta_reproducibility_and_manifest_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first, second = root / 'a', root / 'b'
            result = builder.build(first)
            self.assertEqual(result, builder.build(second))
            archive_bytes = (first / builder.FILENAME).read_bytes()
            self.assertEqual(archive_bytes, (second / builder.FILENAME).read_bytes())
            self.assertEqual(builder.sha(archive_bytes), result['sha256'])
            self.assertEqual(result['status'], 'isolated_test_candidate_not_accepted')
            self.assertFalse(result['native_install_and_rollback_verified'])
            self.assertFalse(result['live_server_installed'])

            original = builder.baseline(root / 'base')
            original[builder.UPDATER] = builder.prepared_updater()
            staged = root / 'staged'
            builder.staging.stage(staged)
            expected = builder.sources(staged)
            builder.manifests(expected)
            applied = dict(original)
            with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode='r:gz') as archive:
                manifest = json.load(archive.extractfile('felice-update.json'))
                self.assertEqual(manifest['schema'], 'felice.update.v1')
                self.assertEqual(manifest['release'], '1.0.0')
                self.assertEqual(manifest['base_release'], '0.9.84')
                self.assertEqual(manifest['component'], 'hub')
                self.assertNotIn(builder.UPDATER, manifest['files'])
                self.assertEqual(manifest['base_files'][builder.UPDATER],
                                 builder.sha(builder.prepared_updater()))
                self.assertEqual(len(archive.getnames()), 1 + len(manifest['files']))
                self.assertEqual(set(archive.getnames()), {'felice-update.json'} |
                                 {'payload/' + k for k in manifest['files']})
                self.assertEqual(manifest['files'], result['changed_files'])
                for name, spec in manifest['files'].items():
                    self.assertEqual(spec['before_sha256'],
                                     builder.sha(original[name]) if name in original else None)
                    raw = archive.extractfile('payload/' + name).read()
                    self.assertEqual(builder.record(raw), {k: spec[k] for k in ('sha256', 'size')})
                    applied[name] = raw
            self.assertEqual(expected, applied)
            self.assertEqual(set(manifest['files']),
                             {k for k in applied if applied[k] != original.get(k)})
            self.assertTrue(any(v['before_sha256'] is None for v in manifest['files'].values()))
            self.assertTrue(any(v['before_sha256'] is not None for v in manifest['files'].values()))
            module = json.loads(applied[builder.MODULE])
            agent = json.loads(applied[builder.AGENT])
            self.assertEqual([module[k] for k in ('version', 'release', 'agent')], ['1.0.0'] * 3)
            base_module = json.loads(original[builder.MODULE])
            self.assertTrue(base_module['architecture'].startswith('unified-agent-governance-v1 + '))
            self.assertEqual(module['architecture'], base_module['architecture'])
            self.assertEqual(manifest['base_files'],
                             {name: builder.sha(raw) for name, raw in sorted(original.items())})
            self.assertEqual(agent['release_version'], '1.0.0')
            self.assertEqual(agent['base_versions'], ['0.9.84'])
            self.assertIn(b'VERSION = "1.0.0"', applied[builder.WORKER])
            self.assertEqual(result['worker_sha256'], builder.sha(applied[builder.WORKER]))
            manifest_paths = {'felice_private/' + key: v for key, v in agent['components'].items()}
            manifest_paths.update(agent['frontend_components'])
            self.assertEqual(set(manifest_paths), set(applied) - {builder.AGENT})
            for name, spec in manifest_paths.items():
                self.assertEqual(spec, builder.record(applied[name]))
            self.assertEqual(len(manifest_paths), result['release_component_count'])
            self.assertNotIn('HUB1_STAGING_REPORT.json', applied)

    def test_preparation_archive_is_reproducible_and_one_file_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            first, second = root / 'a', root / 'b'
            report = builder.build_bridge(first)
            self.assertEqual(report, builder.build_bridge(second))
            raw = (first / builder.BRIDGE_FILENAME).read_bytes()
            self.assertEqual(raw, (second / builder.BRIDGE_FILENAME).read_bytes())
            self.assertEqual(builder.sha(raw), report['sha256'])
            self.assertFalse(report['legacy_before_sha256_enforced'])
            self.assertFalse(report['publication_authorized'])
            with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
                manifest = json.load(archive.extractfile('felice-update.json'))
                self.assertEqual(manifest['release'], '0.9.84')
                self.assertEqual(manifest['base_release'], '0.9.84')
                self.assertEqual(set(manifest['files']), {builder.UPDATER})
                self.assertEqual(set(archive.getnames()), {'felice-update.json', 'payload/' + builder.UPDATER})
                self.assertEqual(manifest['files'][builder.UPDATER],
                                 {**builder.record(builder.prepared_updater()),
                                  'before_sha256': builder.OLD_UPDATER_SHA})
                self.assertEqual(archive.extractfile('payload/' + builder.UPDATER).read(),
                                 builder.prepared_updater())

    def test_destination_and_unexpected_file_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'sentinel').write_text('must not change')
            with self.assertRaises(RuntimeError):
                builder.build(root)
            self.assertEqual((root / 'sentinel').read_text(), 'must not change')
            base = root / 'base'
            builder.baseline(base)
            bad = base / 'felice_private/hub/app/runtime.ini'
            bad.write_text('fixture only')
            with self.assertRaisesRegex(RuntimeError, 'Unexpected file'):
                builder.sources(base)
            bad.unlink()
            bad.symlink_to(base / builder.WORKER)
            with self.assertRaisesRegex(RuntimeError, 'Symlink'):
                builder.sources(base)


if __name__ == '__main__':
    unittest.main()
