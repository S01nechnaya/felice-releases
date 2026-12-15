"""C6/B11: exercise the exact native updater via the published Control parser.

This is an isolated PHP/PharData test. A patched updater preloaded into the
test copy is NOT evidence that the old updater can safely deliver itself.
"""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

DEV = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEV / 'scripts'))
import build_management_release as builder

ORIGINAL = DEV / 'fixtures/native_updater.php'
PATCHED = DEV / 'delivery/native_updater_hardened.php'
CONTROL = builder.staging.RELEASES / 'FELICE_CONTROL_v0_9_80_1_CATALOG_BOOTSTRAP.tar.gz'
CONTROL_SHA = 'bde95574c3be92bb661f6fac3f490f896dc45184e942e6b4ae1a9bb12ab3b81d'
OLD_SHA = 'cbe9224ee036a645fe7c94490a57b0de1b6b849b3b0428722f21ede755c93f10'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class NativeDelivery(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.original = builder.baseline(self.root / 'base')
        self.report = builder.build(self.root / 'package')
        self.package = self.root / 'package' / builder.FILENAME
        self.assertEqual(digest(ORIGINAL), OLD_SHA)
        self.assertEqual(digest(CONTROL), CONTROL_SHA)
        self.sites = self.root / 'sites'
        self.plugin = self.sites / 'crm/plugins/felice_hub'
        self.private = self.sites / 'felice_private'
        shutil.copytree(self.root / 'base/felice_hub', self.plugin)
        shutil.copytree(self.root / 'base/felice_private', self.private)
        self.updater = self.plugin / 'classes/updater.php'
        shutil.copyfile(ORIGINAL, self.updater)
        # Exact published Control PHP, not the generic installer test.
        with tarfile.open(CONTROL, 'r:gz') as archive:
            for name in ('classes/control_v0975.php',
                         'modules/control_center/actions/index.php',
                         'modules/control_center/views/index.php'):
                data = archive.extractfile('payload/felice_hub/' + name).read()
                dest = self.plugin / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
        self.last = self.private / '.felice_updater/last.json'
        self.cli = self.root / 'invoke.php'
        self.cli.write_text("""<?php
require $argv[1].'/classes/updater.php';
require_once $argv[1].'/classes/control_v0975.php';
try {
    if($argv[2]==='rollback') $result=felice_hub_updater_rollback();
    elseif($argv[2]==='current_release') $result=felice_hub_updater_current_release(felice_hub_updater_private_root());
    else {
        $candidate=felice_control_candidate_parse($argv[3]);
        if($candidate['kind']!=='hub') throw new RuntimeException('Not native HUB');
        felice_control_assert_hub_not_downgrade($candidate['release']);
        $result=felice_hub_updater_install($argv[3]);
    }
    echo json_encode(['ok'=>true,'result'=>$result]);
} catch(Throwable $e) {echo json_encode(['ok'=>false,'error'=>$e->getMessage()]);}
""", encoding='utf-8')

    def invoke(self, action='install', package=None):
        p = subprocess.run(['php', str(self.cli), str(self.plugin), action, str(package or self.package)],
                           capture_output=True, text=True, timeout=60, check=True)
        return json.loads(p.stdout)

    def target(self, name):
        if name.startswith('felice_hub/'):
            return self.plugin / name[len('felice_hub/'):]
        return self.sites / name

    def snapshot(self):
        return {name: self.target(name).read_bytes() if self.target(name).is_file() else None
                for name in set(self.original) | set(self.report['changed_files'])}

    def assert_original(self):
        self.assertEqual(self.snapshot(), {name:self.original.get(name) for name in self.snapshot()})

    def test_exact_old_route_reproduces_b11(self):
        # Show why putting a corrected installer in its own payload is too late.
        victim = builder.WORKER
        self.target(victim).write_bytes(self.original[victim] + b'\n# changed locally\n')
        response = self.invoke()
        self.assertTrue(response['ok'], response)
        self.assertEqual(digest(self.target(victim)), self.report['changed_files'][victim]['sha256'])
        first = self.last.read_bytes()
        repeat = self.invoke()
        self.assertTrue(repeat['ok'], repeat)
        self.assertEqual(repeat['result']['changed'], 0)
        self.assertNotEqual(first, self.last.read_bytes())

    def test_hardened_native_route_refuses_drift_and_preserves_rollback(self):
        shutil.copyfile(PATCHED, self.updater)
        self.assertEqual(self.invoke('current_release'), {'ok': True, 'result': '0.9.84'})
        for victim in (builder.WORKER, next(name for name in sorted(self.original)
                                            if name not in self.report['changed_files'])):
            with self.subTest(victim=victim):
                self.target(victim).write_bytes(self.original[victim] + b'\n# changed locally\n')
                before = self.snapshot()
                failure = self.invoke()
                self.assertFalse(failure['ok'], failure)
                self.assertIn(victim, failure['error'])
                self.assertEqual(before, self.snapshot())
                self.assertFalse(self.last.exists())
                self.target(victim).write_bytes(self.original[victim])
        self.assert_original()
        installed = self.invoke()
        self.assertTrue(installed['ok'], installed)
        self.assertEqual(installed['result']['changed'], len(self.report['changed_files']))
        self.assertEqual(self.invoke('current_release'), {'ok': True, 'result': '1.0.0'})
        pointer = self.last.read_bytes()
        before_downgrade = self.snapshot()
        older = builder.staging.RELEASES / 'FELICE_HUB_v0_9_84_MANAGEMENT.tar.gz'
        rejected = self.invoke(package=older)
        self.assertFalse(rejected['ok'], rejected)
        self.assertEqual(self.snapshot(), before_downgrade)
        self.assertEqual(self.last.read_bytes(), pointer)
        receipt = self.private / 'backups/updates' / installed['result']['id'] / 'receipt.json'
        receipt_before = receipt.read_bytes()
        for name, meta in self.report['changed_files'].items():
            self.assertEqual(digest(self.target(name)), meta['sha256'])
        repeated = self.invoke()
        self.assertTrue(repeated['ok'], repeated)
        self.assertEqual(repeated['result']['changed'], 0)
        self.assertEqual(self.last.read_bytes(), pointer)
        self.assertEqual(receipt.read_bytes(), receipt_before)
        restored = self.invoke('rollback')
        self.assertTrue(restored['ok'], restored)
        self.assertEqual(restored['result']['restored'], len(self.report['changed_files']))
        self.assert_original()
        self.assertEqual(self.invoke('current_release'), {'ok': True, 'result': '0.9.84'})


if __name__ == '__main__':
    unittest.main()
