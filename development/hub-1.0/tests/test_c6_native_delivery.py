"""C6/B11: exercise the exact native updater via the published Control parser.

This is an isolated PHP/PharData test. A patched updater preloaded into the
test copy is NOT evidence that the old updater can safely deliver itself.
"""
import argparse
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
        # Run the published Control source unchanged. The CLI disables the
        # real DNS/cURL entrypoints before this test-only shim defines them,
        # so a missed fixture URL cannot reach an external service. Control
        # still performs its real URL checks, feed parsing, SHA verification,
        # native candidate parsing and separate install confirmation.
        self.post_script.write_text(r"""<?php
$plugin=$argv[1];$action=$argv[2];$archive=$argv[3];$mode=$argv[4];$sessionFile=$argv[5];
const FIXTURE_FEED='https://fixture.example/latest-hub.json';
const FIXTURE_ARCHIVE='https://fixture.example/package.tar.gz';
const FIXTURE_IP='93.184.216.34';
$fixtureCalls=[];
function gethostbynamel($host){
    if($host!=='fixture.example')throw new RuntimeException('Unexpected fixture DNS: '.$host);
    return [FIXTURE_IP];
}
foreach(['CURLOPT_FOLLOWLOCATION','CURLOPT_RETURNTRANSFER','CURLOPT_SSL_VERIFYPEER',
    'CURLOPT_SSL_VERIFYHOST','CURLOPT_CONNECTTIMEOUT','CURLOPT_TIMEOUT','CURLOPT_HTTPGET',
    'CURLOPT_USERAGENT','CURLOPT_PROXY','CURLOPT_RESOLVE','CURLOPT_PROTOCOLS',
    'CURLOPT_HEADERFUNCTION','CURLOPT_WRITEFUNCTION','CURLPROTO_HTTPS','CURLINFO_RESPONSE_CODE']
    as $i=>$name){if(!defined($name))define($name,90000+$i);}
function curl_init($url){
    if(!in_array($url,[FIXTURE_FEED,FIXTURE_ARCHIVE],true))throw new RuntimeException('Unexpected fixture URL: '.$url);
    return (object)['url'=>$url,'options'=>[],'status'=>200];
}
function curl_setopt_array($c,$opts){$c->options=$opts;return true;}
function curl_exec($c){
    global $archive,$mode,$fixtureCalls;
    $o=$c->options;
    if(($o[CURLOPT_SSL_VERIFYPEER]??null)!==true || ($o[CURLOPT_SSL_VERIFYHOST]??null)!==2
        || ($o[CURLOPT_RESOLVE]??null)!==['fixture.example:443:'.FIXTURE_IP]
        || ($o[CURLOPT_PROTOCOLS]??null)!==CURLPROTO_HTTPS
        || ($o[CURLOPT_FOLLOWLOCATION]??null)!==false || ($o[CURLOPT_PROXY]??null)!==''){
        throw new RuntimeException('Control transport safety options changed');
    }
    $fixtureCalls[]=$c->url;
    if($mode==='transport_failure')return false;
    if($c->url===FIXTURE_FEED){
        $body=json_encode(['schema'=>$mode==='feed_schema'?'invalid':'felice.control.feed.v1',
            'module'=>$mode==='feed_module'?'mail':'hub','download_url'=>FIXTURE_ARCHIVE,
            'sha256'=>$mode==='feed_sha'?str_repeat('0',64):hash_file('sha256',$archive)]);
    }else{
        $body=file_get_contents($archive);
        if($mode==='download_tamper')$body.='changed';
    }
    ($o[CURLOPT_HEADERFUNCTION])($c,"HTTP/1.1 200 OK\r\n");
    foreach(str_split($body,16384) as $part){
        if(($o[CURLOPT_WRITEFUNCTION])($c,$part)!==strlen($part))return false;
    }
    return true;
}
function curl_getinfo($c,$option){return $c->status;}
function curl_error($c){return 'isolated transport failure';}
function curl_close($c){}
require_once $plugin.'/classes/control_v0975.php';
$app_user=['id'=>1,'group_id'=>($mode==='role'?1:0)];
function url_for($path){return '/test-control';}
$_SERVER['REQUEST_METHOD']='POST';
$_SESSION=is_file($sessionFile)?json_decode(file_get_contents($sessionFile),true):
    ['felice_control_csrf'=>str_repeat('a',48),'felice_control_candidates'=>[]];
if($action==='install' && in_array($mode,['expired','tamper'],true)){
    $candidate=&$_SESSION['felice_control_candidates']['hub'];
    if($mode==='expired')$candidate['created']=time()-3601;
    else file_put_contents(felice_control_work().'/'.$candidate['id'].'.tar.gz','changed',FILE_APPEND);
    unset($candidate);
}
$_POST=['fc_action'=>$action,'fc_channel'=>'hub','fc_feed_url'=>FIXTURE_FEED,
    'fc_csrf'=>$mode==='csrf'?str_repeat('b',48):$_SESSION['felice_control_csrf']];
ob_start();
register_shutdown_function(function()use($sessionFile){
    global $fixtureCalls;
    $body=ob_get_clean();
    $flash=$_SESSION['felice_control_flash']??null;
    // The redirected GET would consume this flash; preserve candidates and CSRF.
    unset($_SESSION['felice_control_flash']);
    file_put_contents($sessionFile,json_encode($_SESSION));
    echo json_encode(['flash'=>$flash,'body'=>$body,'http'=>http_response_code(),
        'calls'=>$fixtureCalls,'candidates'=>$_SESSION['felice_control_candidates']??[]],
        JSON_UNESCAPED_UNICODE);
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

    def channel_request(self, action, package, mode, session):
        disabled = ('gethostbynamel,curl_init,curl_setopt_array,curl_exec,'
                    'curl_getinfo,curl_error,curl_close')
        proc = subprocess.run(
            ['php', '-d', 'disable_functions=' + disabled, str(self.post_script),
             str(self.plugin), action, str(package or self.package), mode, str(session)],
            capture_output=True, text=True, timeout=60, check=True)
        return json.loads(proc.stdout)

    def channel_session(self, package=None):
        session = Path(tempfile.mkdtemp(dir=self.root)) / 'session.json'
        saved = self.channel_request('save_channel_feed', package, 'valid', session)
        self.assertIn('ok', saved['flash'] or {}, saved)
        self.assertEqual(saved['calls'], [])
        return session

    def post(self, action='install', package=None, mode='valid'):
        if action in ('install', 'check_channel'):
            session = self.channel_session(package)
            checked = self.channel_request('check_channel', package,
                                           mode if action == 'check_channel' else 'valid', session)
            if action == 'check_channel' or 'ok' not in (checked['flash'] or {}):
                return checked
            self.assertEqual(checked['calls'], ['https://fixture.example/latest-hub.json',
                                                'https://fixture.example/package.tar.gz'])
            self.assertEqual(checked['candidates']['hub']['sha256'], digest(package or self.package))
        else:
            session = Path(tempfile.mkdtemp(dir=self.root)) / 'session.json'
        response = self.channel_request(action, package, mode, session)
        self.assertEqual(response['calls'], [])
        return response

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

    def assert_installed(self):
        # Include every reconstructed component, not only changed payloads.
        expected = {name: builder.sha(raw) for name, raw in self.original.items()}
        expected.update({name: spec['sha256']
                         for name, spec in self.report['changed_files'].items()})
        self.assertEqual(self.snapshot(), expected)
        self.assertEqual(digest(self.menu), self.menu_before)
        self.assertEqual(digest(self.updater), digest(PATCHED))
        expected[builder.UPDATER] = digest(PATCHED)
        self.assertEqual(self.invoke('current_release'), {'ok': True, 'result': '1.0.0'})
        agent = json.loads(self.target(builder.AGENT).read_bytes())
        records = {'felice_private/' + key: spec
                   for key, spec in agent['components'].items()}
        records.update(agent['frontend_components'])
        self.assertEqual(set(records), set(expected) - {builder.AGENT})
        for name, spec in records.items():
            self.assertEqual(builder.record(self.target(name).read_bytes()), spec, name)
        return expected

    def export_installed(self, destination, package_destination=None):
        """Export actual installed component bytes for the existing CI suite.

        Only the disposable fixture is installed, via the same Control POST
        used above. Never stage overlay directly into the regression target.
        Deliver the one-file preparation through the native Control check_channel
        and a separate install POST, starting with the original updater. The legacy updater cannot verify
        its own before_sha256; do not mark the first-delivery gate closed.
        """
        destination = destination.resolve()
        if (destination == Path('/') or destination == builder.staging.ROOT
                or builder.staging.ROOT in destination.parents
                or (destination.exists() and any(destination.iterdir()))):
            raise RuntimeError('Regression destination must be empty and outside repository')
        if package_destination is not None:
            package_destination = package_destination.resolve()
            if (package_destination == Path('/') or package_destination == builder.staging.ROOT
                    or builder.staging.ROOT in package_destination.parents
                    or package_destination == destination
                    or package_destination in destination.parents
                    or destination in package_destination.parents
                    or package_destination.exists()):
                raise RuntimeError('Package evidence destination must be new, separate and outside repository')
        preparation_dir = self.root / 'export_preparation'
        preparation_report = builder.build_bridge(preparation_dir)
        preparation = preparation_dir / builder.BRIDGE_FILENAME
        self.assertEqual(digest(self.updater), OLD_SHA)
        self.post_ok(package=preparation, changed=1)
        preparation_pointer = self.last.read_bytes()
        self.assertEqual(digest(self.updater), digest(PATCHED))
        self.post_ok(package=preparation, changed=0)
        self.assertEqual(self.last.read_bytes(), preparation_pointer)
        self.post_ok(changed=len(self.report['changed_files']))
        expected = self.assert_installed()
        pointer = self.last.read_bytes()
        self.post_ok(changed=0)
        self.assertEqual(pointer, self.last.read_bytes())
        self.assert_installed()
        # Copy the actual installed files, including the test-only Control
        # and updater/menu fixtures. Do not copy runtime journals or backups.
        destination.mkdir(parents=True, exist_ok=True)
        shutil.copytree(self.plugin, destination / 'felice_hub')
        shutil.copytree(self.private, destination / 'felice_private',
                        ignore=lambda path, names: {n for n in names
                            if Path(path) == self.private and n in ('.felice_updater', 'backups')})
        for name, sha256 in expected.items():
            self.assertEqual(digest(destination / name), sha256, name)
        # Exercise rollback of the exact archive from which regression bytes
        # were copied; retain the independent exported installed tree.
        self.post_ok('rollback_hub', changed=len(self.report['changed_files']))
        self.assert_original()
        self.assertEqual(digest(self.updater), digest(PATCHED))
        self.assertEqual(json.loads(self.last.read_bytes()), json.loads(preparation_pointer))
        self.post_ok('rollback_hub', changed=1)
        self.assertEqual(digest(self.updater), OLD_SHA)
        self.assert_original()
        evidence = {
            'status': 'isolated_native_install_reinstall_rollback_for_regression',
            'archive_sha256': digest(self.package),
            'component_count_including_agent_manifest': len(expected),
            'hardened_updater_preloaded_fixture': False,
            'native_preparation_install_reinstall_rollback_verified': True,
            'native_check_channel_and_separate_install_verified': True,
            'control_transport_only_replaced': True,
            'preparation_archive_sha256': digest(preparation),
            'legacy_preparation_before_sha256_enforced': False,
            'safe_first_delivery_verified': False,
            'control_archive_sha256': CONTROL_SHA,
            'installed_component_sha256': expected,
        }
        (destination / 'HUB1_INSTALLED_TEST_REPORT.json').write_bytes(builder.json_bytes(evidence))
        if package_destination is not None:
            # Retain exactly the archive passed to the native POST, rather
            # than a fresh untested build. Independently rebuild and compare.
            repeated = self.root / 'repeat_package'
            repeated_report = builder.build(repeated)
            for name in (builder.FILENAME, 'FELICE_HUB_v1_0_0_PACKAGE_CHECK.json', 'felice-update.json'):
                self.assertEqual((self.package.parent / name).read_bytes(),
                                 (repeated / name).read_bytes(), name)
            self.assertEqual(repeated_report, self.report)
            repeated_preparation = self.root / 'repeat_preparation'
            self.assertEqual(builder.build_bridge(repeated_preparation), preparation_report)
            for name in (builder.BRIDGE_FILENAME, builder.BRIDGE_CHECK):
                self.assertEqual((preparation_dir / name).read_bytes(), (repeated_preparation / name).read_bytes())
            self.assertEqual(evidence['archive_sha256'], self.report['sha256'])
            evidence['byte_identical_independent_rebuild'] = True
            evidence['publication_authorized'] = False
            (destination / 'HUB1_INSTALLED_TEST_REPORT.json').write_bytes(builder.json_bytes(evidence))
            package_destination.mkdir(parents=True, exist_ok=False)
            for name in (builder.FILENAME, 'FELICE_HUB_v1_0_0_PACKAGE_CHECK.json', 'felice-update.json'):
                shutil.copyfile(self.package.parent / name, package_destination / name)
            for name in (builder.BRIDGE_FILENAME, builder.BRIDGE_CHECK):
                shutil.copyfile(preparation_dir / name, package_destination / name)
            shutil.copyfile(destination / 'HUB1_INSTALLED_TEST_REPORT.json',
                            package_destination / 'HUB1_INSTALLED_TEST_REPORT.json')
            (package_destination / 'SHA256SUMS').write_text(
                ''.join(f'{digest(path)}  {path.name}\n'
                        for path in sorted(package_destination.iterdir())), encoding='ascii')
            self.assertEqual(digest(package_destination / builder.FILENAME), evidence['archive_sha256'])
        print('C6 native Control install → verified installed bytes → no-op reinstall → rollback: OK; '
              'first-delivery gate remains open; archive SHA-256 ' + evidence['archive_sha256'])

    def test_native_channel_confirmation_and_feed_rejection(self):
        bridge_dir = self.root / 'channel_preparation'
        builder.build_bridge(bridge_dir)
        bridge = bridge_dir / builder.BRIDGE_FILENAME
        before = self.snapshot()
        for mode in ('feed_schema', 'feed_module', 'feed_sha',
                     'download_tamper', 'transport_failure', 'csrf', 'role'):
            with self.subTest(mode=mode):
                rejected = self.post('check_channel', bridge, mode)
                self.assertNotIn('ok', rejected['flash'] or {}, rejected)
                self.assertFalse(rejected['candidates'])
                self.assertEqual(self.snapshot(), before)
                self.assertEqual(digest(self.updater), OLD_SHA)
                self.assertFalse(self.last.exists())
        session = self.channel_session(bridge)
        checked = self.channel_request('check_channel', bridge, 'valid', session)
        self.assertIn('ok', checked['flash'] or {}, checked)
        self.assertEqual(checked['http'], 303)
        self.assertEqual(checked['calls'], ['https://fixture.example/latest-hub.json',
                                            'https://fixture.example/package.tar.gz'])
        candidate = checked['candidates']['hub']
        self.assertEqual(candidate['release'], '0.9.84')
        self.assertEqual(candidate['count'], 1)
        self.assertEqual(candidate['sha256'], digest(bridge))
        downloaded = self.private / '.felice_updater/control' / (candidate['id'] + '.tar.gz')
        self.assertEqual(downloaded.read_bytes(), bridge.read_bytes())
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(digest(self.updater), OLD_SHA)
        self.assertFalse(self.last.exists())
        confirmed = self.channel_request('install', bridge, 'valid', session)
        self.assertIn('ok', confirmed['flash'] or {}, confirmed)
        self.assertFalse(confirmed['candidates'])
        self.assertEqual(confirmed['calls'], [])
        self.assertFalse(downloaded.exists())
        self.assertEqual(digest(self.updater), digest(PATCHED))
        self.assertEqual(self.snapshot(), before)
        self.post_ok('rollback_hub', changed=1)
        self.assertEqual(digest(self.updater), OLD_SHA)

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
        # Correct bytes alone are insufficient for a first transition.
        before = self.snapshot()
        failure = self.post_denied()
        self.assertIn('квитанции подготовки HUB', failure['flash']['error'])
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.last.exists())
        self.assertEqual(digest(self.updater), digest(PATCHED))
        # Continue via the exact native preparation, not the preload.
        shutil.copyfile(ORIGINAL, self.updater)
        bridge_dir = self.root / 'guard_preparation'
        builder.build_bridge(bridge_dir)
        self.post_ok(package=bridge_dir / builder.BRIDGE_FILENAME, changed=1)
        self.post_ok(changed=len(self.report['changed_files']))
        self.assert_installed()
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


    def test_native_preparation_then_candidate(self):
        # Start with the unmodified published updater, never preload its fix.
        bridge_dir = self.root / 'preparation'
        bridge_report = builder.build_bridge(bridge_dir)
        bridge = bridge_dir / builder.BRIDGE_FILENAME
        self.assertEqual(digest(self.updater), OLD_SHA)
        before = self.snapshot()
        control_files = [self.plugin / name for name in
                         ('classes/control_v0975.php',
                          'modules/control_center/actions/index.php',
                          'modules/control_center/views/index.php')]
        control_before = [digest(path) for path in control_files]
        sentinel = self.private / 'hub' / 'runtime_test_sentinel.txt'
        sentinel.write_bytes(b'isolated runtime data, not a component')
        for mode in ('role', 'csrf', 'expired', 'tamper'):
            self.post_denied(package=bridge, mode=mode)
            self.assertEqual(digest(self.updater), OLD_SHA)
            self.assertEqual(before, self.snapshot())
            self.assertFalse(self.last.exists())

        self.post_ok(package=bridge, changed=1)
        self.assertEqual(digest(self.updater), bridge_report['changed_files'][builder.UPDATER]['sha256'])
        self.assert_original()
        self.assertEqual(self.invoke('current_release'), {'ok': True, 'result': '0.9.84'})
        pointer = self.last.read_bytes()
        backup = self.private / 'backups/updates' / json.loads(pointer)['id']
        receipt = backup / 'receipt.json'
        receipt_before = receipt.read_bytes()
        self.assertEqual([item['rel'] for item in json.loads(receipt_before)['files']], [builder.UPDATER])
        self.assertEqual(digest(backup / 'originals' / builder.UPDATER), OLD_SHA)
        self.post_ok(package=bridge, changed=0)
        self.assertEqual(self.last.read_bytes(), pointer)
        self.assertEqual(receipt.read_bytes(), receipt_before)

        # Prove the preparation rollback independently; then use the same
        # actual Control POST a second time to prepare the candidate.
        self.post_ok('rollback_hub', changed=1)
        self.assertEqual(digest(self.updater), OLD_SHA)
        self.assert_original()
        self.post_ok(package=bridge, changed=1)
        self.assertEqual(digest(self.updater), digest(PATCHED))
        bridge_pointer = self.last.read_bytes()

        # No missing, unrelated or damaged preparation receipt may authorize
        # the transition, even when every executable byte matches its base.
        backup = self.private / 'backups/updates' / json.loads(bridge_pointer)['id']
        bridge_receipt = backup / 'receipt.json'
        old_copy = backup / 'originals' / builder.UPDATER
        valid_receipt = bridge_receipt.read_bytes()
        valid_original = old_copy.read_bytes()
        before = self.snapshot()
        backups = set(backup.parent.iterdir())
        for mode in ('missing_pointer', 'unrelated_pointer', 'missing_receipt',
                     'unrelated_receipt', 'changed_original'):
            with self.subTest(preparation=mode):
                if mode == 'missing_pointer':
                    self.last.unlink()
                elif mode == 'unrelated_pointer':
                    self.last.write_text(json.dumps({**json.loads(bridge_pointer), 'changed': 2}))
                elif mode == 'missing_receipt':
                    bridge_receipt.unlink()
                elif mode == 'unrelated_receipt':
                    receipt_data = json.loads(valid_receipt)
                    receipt_data['files'][0]['rel'] = builder.WORKER
                    bridge_receipt.write_text(json.dumps(receipt_data))
                else:
                    old_copy.write_bytes(valid_original + b'\n// changed backup\n')
                pointer_before = self.last.read_bytes() if self.last.exists() else None
                receipt_before = bridge_receipt.read_bytes() if bridge_receipt.exists() else None
                copy_before = old_copy.read_bytes()
                try:
                    denied = self.post_denied()
                    self.assertIn('подготовки HUB', denied['flash']['error'])
                    self.assertEqual(self.snapshot(), before)
                    self.assertEqual(digest(self.updater), digest(PATCHED))
                    self.assertEqual(self.last.read_bytes() if self.last.exists() else None, pointer_before)
                    self.assertEqual(bridge_receipt.read_bytes() if bridge_receipt.exists() else None, receipt_before)
                    self.assertEqual(old_copy.read_bytes(), copy_before)
                    self.assertEqual(set(backup.parent.iterdir()), backups)
                finally:
                    self.last.write_bytes(bridge_pointer)
                    bridge_receipt.write_bytes(valid_receipt)
                    old_copy.write_bytes(valid_original)

        # The strict candidate validates both ordinary baseline files and the
        # installed preparatory updater itself, without replacing either on
        # a failed preflight.
        for victim in (builder.WORKER, builder.UPDATER):
            with self.subTest(victim=victim):
                target = self.target(victim)
                original = target.read_bytes()
                suffix = b'\n// isolated drift\n' if victim == builder.UPDATER else b'\n# isolated drift\n'
                target.write_bytes(original + suffix)
                try:
                    snapshot = self.snapshot()
                    updater_hash = digest(self.updater)
                    failure = self.post_denied()
                    self.assertIn(victim, failure['flash']['error'])
                    self.assertEqual(snapshot, self.snapshot())
                    self.assertEqual(digest(self.updater), updater_hash)
                    self.assertEqual(bridge_pointer, self.last.read_bytes())
                finally:
                    target.write_bytes(original)
        self.post_ok(changed=len(self.report['changed_files']))
        self.assert_installed()
        candidate_pointer = self.last.read_bytes()
        self.post_ok(changed=0)
        self.assertEqual(self.last.read_bytes(), candidate_pointer)
        bridge_receipt = self.private / 'backups/updates' / json.loads(bridge_pointer)['id'] / 'receipt.json'
        saved_receipt = bridge_receipt.read_bytes()
        installed = self.snapshot()
        bridge_receipt.write_bytes(saved_receipt + b' ')
        try:
            self.post_denied('rollback_hub')
            self.assertEqual(self.snapshot(), installed)
            self.assertEqual(self.last.read_bytes(), candidate_pointer)
        finally:
            bridge_receipt.write_bytes(saved_receipt)
        self.post_ok('rollback_hub', changed=len(self.report['changed_files']))
        self.assert_original()
        self.assertEqual(digest(self.updater), digest(PATCHED))
        self.assertEqual(self.invoke('current_release'), {'ok': True, 'result': '0.9.84'})
        self.assertEqual(json.loads(self.last.read_bytes()), json.loads(bridge_pointer))
        self.post_ok('rollback_hub', changed=1)
        self.assertEqual(digest(self.updater), OLD_SHA)
        self.assert_original()
        self.assertEqual([digest(path) for path in control_files], control_before)
        self.assertEqual(sentinel.read_bytes(), b'isolated runtime data, not a component')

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
        # The old installer did replace a stale base. The exact predecessor
        # guard must stop 1.0 before any of its components are changed.
        pointer = self.last.read_bytes()
        backup = self.private / 'backups/updates' / json.loads(pointer)['id']
        backups = set(backup.parent.iterdir())
        old_copy = backup / 'originals' / builder.UPDATER
        stale = old_copy.read_bytes()
        self.assertEqual(stale, ORIGINAL.read_bytes() + b'\n// local modification\n')
        failure = self.post_denied()
        self.assertIn('подготовки HUB', failure['flash']['error'])
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.last.read_bytes(), pointer)
        self.assertEqual(set(backup.parent.iterdir()), backups)
        self.assertEqual(old_copy.read_bytes(), stale)
        self.assertEqual(digest(self.updater), digest(PATCHED))
        # The separate native preparation rollback remains available.
        self.post_ok('rollback_hub', changed=1)
        self.assertEqual(self.updater.read_bytes(), stale)
        self.assertEqual(before, self.snapshot())


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--export-installed':
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument('--export-installed', type=Path, required=True)
        parser.add_argument('--export-package', type=Path)
        args = parser.parse_args()
        case = NativeDelivery()
        try:
            case.setUp()
            case.export_installed(args.export_installed, args.export_package)
        finally:
            case.doCleanups()
    else:
        unittest.main()
