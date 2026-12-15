"""C6/B11: exercise the exact native updater via the published Control parser.

This is an isolated PHP/PharData test. A patched updater preloaded into the
test copy is NOT evidence that the old updater can safely deliver itself.
"""
import hashlib
import io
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
        # .81 management source ZIP does not carry the unchanged CRM menu.
        # The real updater checks only its existence and never includes it.
        # Supply a clearly labelled presence fixture outside the delta, not
        # a replacement production menu or evidence of its original bytes.
        self.menu = self.plugin / 'menu.php'
        if not self.menu.exists():
            self.menu.write_bytes(b'<?php // isolated CRM menu presence fixture; never included\n')
        self.menu_before = digest(self.menu)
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
        self.post_script = self.root / 'control_post.php'
        # Only the transport and CRM actor/session are replaced. Include the
        # exact published POST controller, with its CSRF, candidate, digest,
        # age, channel, downgrade and native dispatch checks intact.
        self.post_script.write_text("""<?php
$plugin=$argv[1];$action=$argv[2];$archive=$argv[3];$mode=$argv[4];
require_once $plugin.'/classes/control_v0975.php';
$app_user=['id'=>1,'group_id'=>($mode==='role'?1:0)];
function url_for($path){return '/test-control';}
$_SERVER['REQUEST_METHOD']='POST';
$_SESSION=['felice_control_csrf'=>str_repeat('a',48),'felice_control_candidates'=>[]];
if($action==='install'){
    $parsed=felice_control_candidate_parse($archive);
    $id=bin2hex(random_bytes(12));
    $file=felice_control_work().'/'.$id.'.tar.gz';
    if(!copy($archive,$file))throw new RuntimeException('fixture copy failed');
    $_SESSION['felice_control_candidates']['hub']=['id'=>$id,'kind'=>'hub',
        'release'=>$parsed['release'],'count'=>$parsed['count'],
        'created'=>time()-($mode==='expired'?3601:0),'sha256'=>hash_file('sha256',$file)];
    if($mode==='tamper')file_put_contents($file,'changed',FILE_APPEND);
}
$_POST=['fc_action'=>$action,'fc_channel'=>'hub',
    'fc_csrf'=>str_repeat($mode==='csrf'?'b':'a',48)];
ob_start();
register_shutdown_function(function(){
    $body=ob_get_clean();
    echo json_encode(['flash'=>$_SESSION['felice_control_flash']??null,
        'body'=>$body,'http'=>http_response_code()],JSON_UNESCAPED_UNICODE);
});
require $plugin.'/modules/control_center/actions/index.php';
""", encoding='utf-8')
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

    def post(self, action='install', package=None, mode='valid'):
        proc = subprocess.run(
            ['php', str(self.post_script), str(self.plugin), action,
             str(package or self.package), mode],
            capture_output=True, text=True, timeout=60, check=True)
        return json.loads(proc.stdout)

    def post_ok(self, action='install', package=None, changed=None):
        response = self.post(action, package)
        self.assertIn('ok', response['flash'] or {}, response)
        if changed is not None:
            prefix = 'восстановлено файлов: ' if action == 'rollback_hub' else 'файлов изменено: '
            self.assertIn(prefix + str(changed) + '.', response['flash']['ok'])
        return response

    def post_denied(self, action='install', package=None, mode='valid'):
        response = self.post(action, package, mode)
        self.assertNotIn('ok', response['flash'] or {}, response)
        if mode == 'role':
            self.assertEqual(response['http'], 403)
        else:
            self.assertIn('error', response['flash'] or {}, response)
        return response

    def target(self, name):
        if name.startswith('felice_hub/'):
            return self.plugin / name[len('felice_hub/'):]
        return self.sites / name

    def snapshot(self):
        return {name: digest(self.target(name)) if self.target(name).is_file() else None
                for name in set(self.original) | set(self.report['changed_files'])}

    def assert_original(self):
        self.assertEqual(self.snapshot(),
                         {name:builder.sha(self.original[name]) if name in self.original else None
                          for name in self.snapshot()})
        self.assertEqual(digest(self.menu), self.menu_before)

    def test_exact_old_route_reproduces_b11(self):
        # Show why putting a corrected installer in its own payload is too late.
        victim = builder.WORKER
        self.target(victim).write_bytes(self.original[victim] + b'\n# changed locally\n')
        self.post_ok(changed=len(self.report['changed_files']))
        self.assertEqual(digest(self.target(victim)), self.report['changed_files'][victim]['sha256'])
        first = self.last.read_bytes()
        self.post_ok(changed=0)
        self.assertNotEqual(first, self.last.read_bytes())

    def test_hardened_native_route_refuses_drift_and_preserves_rollback(self):
        shutil.copyfile(PATCHED, self.updater)
        self.assertEqual(self.invoke('current_release'), {'ok': True, 'result': '0.9.84'})
        initial = self.snapshot()
        for mode in ('role', 'csrf', 'expired', 'tamper'):
            with self.subTest(mode=mode):
                self.post_denied(mode=mode)
                self.assertEqual(initial, self.snapshot())
                self.assertFalse(self.last.exists())
        for victim in (builder.WORKER, next(name for name in sorted(self.original)
                                            if name not in self.report['changed_files'])):
            with self.subTest(victim=victim):
                self.target(victim).write_bytes(self.original[victim] + b'\n# changed locally\n')
                try:
                    before = self.snapshot()
                    failure = self.post_denied()
                    self.assertIn(victim, failure['flash']['error'])
                    self.assertEqual(before, self.snapshot())
                    self.assertFalse(self.last.exists())
                finally:
                    self.target(victim).write_bytes(self.original[victim])
        self.assert_original()
        self.post_ok(changed=len(self.report['changed_files']))
        self.assertEqual(self.invoke('current_release'), {'ok': True, 'result': '1.0.0'})
        pointer = self.last.read_bytes()
        before_downgrade = self.snapshot()
        older = builder.staging.RELEASES / 'FELICE_HUB_v0_9_84_MANAGEMENT.tar.gz'
        self.post_denied(package=older)
        self.assertEqual(self.snapshot(), before_downgrade)
        self.assertEqual(self.last.read_bytes(), pointer)
        receipt = self.private / 'backups/updates' / json.loads(pointer)['id'] / 'receipt.json'
        receipt_before = receipt.read_bytes()
        for name, meta in self.report['changed_files'].items():
            self.assertEqual(digest(self.target(name)), meta['sha256'])
        self.post_ok(changed=0)
        self.assertEqual(self.last.read_bytes(), pointer)
        self.assertEqual(receipt.read_bytes(), receipt_before)
        self.post_ok('rollback_hub', changed=len(self.report['changed_files']))
        self.assert_original()
        self.assertEqual(self.invoke('current_release'), {'ok': True, 'result': '0.9.84'})


    def test_self_update_cannot_supply_a_pre_write_guard(self):
        # This is deliberately a disposable fixture, not a bootstrap release.
        # Show whether even a one-file updater delta can reject its own stale
        # base via the actual .80.1 Control POST and unmodified old updater.
        rel = 'felice_hub/classes/updater.php'
        raw = PATCHED.read_bytes()
        manifest = {'schema': 'felice.update.v1', 'release': '0.9.84',
                    'base_release': '0.9.84', 'component': 'hub',
                    'files': {rel: {**builder.record(raw), 'before_sha256': OLD_SHA}}}
        package = self.root / 'self_update_fixture.tar.gz'
        with tarfile.open(package, 'w:gz') as archive:
            for path, content in [('felice-update.json', builder.json_bytes(manifest)),
                                  ('payload/' + rel, raw)]:
                info = tarfile.TarInfo(path)
                info.size = len(content)
                archive.addfile(info, io.BytesIO(content))
        self.updater.write_bytes(ORIGINAL.read_bytes() + b'\n// local modification\n')
        self.assertNotEqual(digest(self.updater), OLD_SHA)
        before = self.snapshot()
        self.post_ok(package=package, changed=1)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(digest(self.updater), builder.sha(raw))
        self.assertEqual(self.invoke('current_release'), {'ok': True, 'result': '0.9.84'})


if __name__ == '__main__':
    unittest.main()
