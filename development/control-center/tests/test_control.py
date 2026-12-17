"""Offline action, update and rollback tests. No network or CRM services.

Two extra test cases can use detached ZIP inputs. Only the exact versioned PHP
files identified by before_sha256 are read. No CRM data or code is executed.
"""
from pathlib import Path
import fcntl
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zipfile

DEV = Path(__file__).resolve().parents[1]
ROOT = DEV.parents[1]
BASE = 'https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/'
PLUGIN = 'plugins/felice_control'
ACTION = PLUGIN + '/modules/control_center/actions/index.php'
PHP = r'''
define("AVAILABLE_PLUGINS", $argv[2]);
define("CFG_2STEP_VERIFICATION_ENABLED", 1);
function url_for($route, $params="") {return "index.php?module=".$route."&".$params;}
$j = json_decode(stream_get_contents(STDIN),true);
$app_user = ["id"=>7,"group_id"=>$j["group"]];
$_SESSION = ["app_logged_users_id"=>$j["uid"], "two_step_verification_info"=>["is_checked"=>$j["checked"]],
            "felice_control_standalone"=>$j["state"]];
$_GET = ["section"=>$j["key"]];
$_SERVER["REQUEST_METHOD"]=$j["verb"];
$_POST = $j["post"];
ob_start();
register_shutdown_function(static function() {
    $out=ob_get_clean();
    echo json_encode([http_response_code() ?: 200,$_SESSION["felice_control_standalone"],$out],JSON_THROW_ON_ERROR);
});
require $argv[1];
'''
FAKE = r'''<?php
function fcc_download($url,$path,$max=31457280) {
    $src=dirname(__DIR__,4).'/github/'.basename($url);
    if (!is_file($src) || filesize($src)>$max || !copy($src,$path)) throw new RuntimeException("Offline fixture");
}
'''


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def put(target, raw):
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)


def pack(path, manifest, payload):
    entries = {'felice-control.json':json.dumps(manifest).encode()}
    entries.update({'payload/'+key:value for key,value in payload.items()})
    with tarfile.open(path,'w:gz',format=tarfile.USTAR_FORMAT) as tar:
        for name,value in entries.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(value)
            tar.addfile(entry,io.BytesIO(value))


class Control(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.site = Path(temp.name)
        self.crm = self.site/'crm'
        self.plugins = self.crm/'plugins'
        self.work = self.site/'felice_private/.felice_updater/control'
        self.github = self.site/'github'
        self.github.mkdir()
        shutil.copytree(DEV/'plugins', self.plugins)
        (self.crm/PLUGIN/'classes/transport.php').write_text(FAKE)
        self.enabled = 'felice_control,felice_finance,felice_messengers,felice_mail,felice_catalog'
        self.state = None
        self.key = 'messengers'
        self.action()
        self.before = self.files()

    def files(self):
        return {p.relative_to(self.plugins).as_posix():p.read_bytes()
                for p in self.plugins.rglob('*') if p.is_file()}

    def action(self, operation=None, *, status=None, ok=True, group=0, uid=7, checked=True, **extra):
        post = {'operation':operation, 'channel':self.key, 'csrf':(self.state or {}).get('csrf'), **extra}
        request = {'verb':'POST' if operation else 'GET', 'key':self.key, 'post':post, 'state':self.state,
                   'group':group, 'uid':uid, 'checked':checked}
        run = subprocess.run(['php','-r',PHP,str(self.crm/ACTION),self.enabled],capture_output=True,
                             text=True,input=json.dumps(request),check=True)
        self.assertEqual(run.stderr, '')
        code,self.state,out = json.loads(run.stdout)
        self.assertEqual(code, status or (303 if operation else 200),out)
        if code == 303:
            kind, text = self.state['flash'][self.key]
            self.assertEqual(kind, 'ok' if ok else 'error', text)
            return text

    def synthetic(self, *, outside=False):
        self.key = 'messengers'
        name = 'felice_messengers/module_manifest.json'
        release = '1.0.0'
        payload = {name:json.dumps({'module':self.key,'release':release}).encode(),
                   ('felice_control/menu.php' if outside else 'felice_messengers/classes/extra.php'):b'<?php // test'}
        manifest = {'schema':'felice.control.v1','module':self.key,'base_release':'1.0.0-dev.1',
                    'release':release,'files':{k:{'size':len(v),'sha256':sha(v),
                     'before_sha256':sha(self.before[k]) if k in self.before else None} for k,v in payload.items()}}
        archive = self.github/'sample.tar.gz'
        pack(archive, manifest, payload)
        self.feed_file = self.github/'latest-messengers.json'
        self.feed = {'schema':'felice.control.feed.v1','module':self.key,'release':release,
                     'download_url':BASE+'releases/'+archive.name,'sha256':sha(archive.read_bytes())}
        self.feed_file.write_text(json.dumps(self.feed))
        self.action('save_feed',feed=BASE+self.feed_file.name)

    def check(self):
        self.action('check')
        return self.state['packages'][self.key]['id']

    def last(self):
        return json.loads((self.work/('last_'+self.key+'.json')).read_text())['id']

    def install(self):
        self.action('install',candidate=self.check(),confirm='yes')
        return self.last()

    def rollback(self, receipt, ok=True):
        self.action('rollback',receipt=receipt,confirm='yes',ok=ok)

    def test_auth_csrf_scoping_and_no_get_mutation(self):
        for args in [{'group':3},{'uid':8},{'checked':False}]:
            self.action(status=403,**args)
        self.action('save_feed',csrf='bad',ok=False)
        self.action('save_feed',channel='mail',ok=False)
        self.action('check',ok=False)
        self.key='other'
        self.action('save_feed',ok=False)
        self.key='invalid'
        self.action(status=404)
        self.assertFalse(self.work.exists())

    def test_reject_untrusted_urls_and_malformed_feeds(self):
        for url in ['http://localhost/latest-messengers.json',BASE+'latest-finance.json',
                    BASE+'../latest-messengers.json', BASE+'latest-messengers.json?token=x',
                    BASE.replace('S01nechnaya','other')+'latest-messengers.json']:
            self.action('save_feed',feed=url,ok=False)
        self.synthetic()
        for change in [{'sha256':None},{'sha256':'0'*64},{'release':'1.0.1'},{'module':'mail'},
                       {'download_url':'https://example.com/sample.tar.gz'}]:
            self.feed_file.write_text(json.dumps({**self.feed,**change}))
            self.action('check',ok=False)
            self.assertFalse(list(self.work.glob('*.tar.gz')))
        self.synthetic(outside=True)
        self.action('check',ok=False)
        self.assertEqual(self.files(),self.before)

    def test_confirmation_expiry_lock_and_candidate_integrity(self):
        self.synthetic()
        old = self.check()
        new = self.check()
        self.assertNotEqual(old,new)
        self.action('install',candidate=old,confirm='yes',ok=False)
        self.action('install',candidate=new,ok=False)
        with (self.work.parent/'lock').open('w') as fp:
            fcntl.flock(fp, fcntl.LOCK_EX)
            self.action('install',candidate=new,confirm='yes',ok=False)
        self.state['packages'][self.key]['at'] = 1
        self.action('install',candidate=new,confirm='yes',ok=False)
        new = self.check()
        (self.work/(new+'.tar.gz')).write_bytes(b'changed')
        self.action('install',candidate=new,confirm='yes',ok=False)
        self.action('cancel',candidate=new)
        self.assertEqual(self.before,self.files())

    def test_messengers_receipt_and_sibling_isolation(self):
        self.synthetic()
        identifier = self.install()
        self.assertEqual(self.install(),identifier)
        self.assertNotEqual(self.files(),self.before)
        self.rollback('stale',False)
        self.action('rollback',receipt=identifier,ok=False)
        self.key = 'mail'
        self.rollback(identifier,False)
        self.key = 'messengers'
        self.rollback(identifier)
        self.assertEqual(self.files(),self.before)
        self.rollback(identifier,False)

    def test_damaged_original_or_changed_target_prevents_any_rollback(self):
        self.synthetic()
        identifier = self.install()
        path = self.work/'backups'/identifier/'originals/felice_messengers/module_manifest.json'
        old = path.read_bytes()
        path.write_bytes(b'corrupt')
        installed = self.files()
        self.rollback(identifier,False)
        self.assertEqual(installed,self.files())
        path.write_bytes(old)
        (self.plugins/'felice_messengers/classes/extra.php').write_bytes(b'locally modified')
        installed = self.files()
        self.rollback(identifier,False)
        self.assertEqual(installed,self.files())

    def test_legacy_feed_and_receipt(self):
        self.synthetic()
        old = self.work/'feed.json'
        old.write_text(json.dumps({'url':BASE+'latest-finance.json'}))
        saved = self.work/'feeds_v2.json'
        saved.write_text(json.dumps({'mail':BASE+'latest-mail.json'}))
        self.action('save_feed',feed=BASE+'latest-messengers.json')
        self.assertEqual(json.loads(saved.read_text())['mail'],BASE+'latest-mail.json')
        self.assertTrue(old.exists())
        identifier = self.install()
        (self.work/'last_messengers.json').rename(self.work/'last_generic.json')
        self.rollback(identifier)
        self.rollback(identifier,False)
        self.assertEqual(self.files(),self.before)

    def test_altered_base_and_symlinks_refused_before_write(self):
        self.synthetic()
        identifier = self.check()
        path = self.plugins/'felice_messengers/classes/extra.php'
        path.write_bytes(b'local')
        before = self.files()
        self.action('install',candidate=identifier,confirm='yes',ok=False)
        self.assertEqual(self.files(),before)
        path.unlink()
        path.symlink_to(self.plugins/'felice_control/menu.php')
        self.action('install',candidate=identifier,confirm='yes',ok=False)
        self.assertEqual((self.plugins/'felice_control/menu.php').read_bytes(),self.before['felice_control/menu.php'])
        self.assertFalse((self.work/'last_messengers.json').exists())

    def real(self, key, supplement=None):
        self.key=key
        filename='latest-'+key+'.json'
        shutil.copyfile(ROOT/filename,self.github/filename)
        feed=json.loads((ROOT/filename).read_text())
        archive = ROOT/'releases'/Path(feed['download_url']).name
        shutil.copyfile(archive,self.github/archive.name)
        self.assertEqual(sha(archive.read_bytes()),feed['sha256'])
        with tarfile.open(archive) as tar:
            meta=json.load(tar.extractfile('felice-control.json'))
        # Reconstruct only files touched by this exact update, identified by SHA-256.
        missing = {name:spec['before_sha256'] for name,spec in meta['files'].items() if spec['before_sha256']}
        def match(name,data):
            for value in (data,data.replace(b'\r\n',b'\n'),data.replace(b'\r\n',b'\n').replace(b'\n',b'\r\n')):
                if sha(value)==missing[name]:
                    put(self.plugins/name,value)
                    del missing[name]
                    break
        for other in (ROOT/'releases').glob('FELICE_'+key.upper()+'_*.tar.gz'):
            with tarfile.open(other) as src:
                for name in list(missing):
                    if 'payload/'+name in src.getnames():
                        match(name,src.extractfile('payload/'+name).read())
        if supplement:
            with zipfile.ZipFile(supplement) as src:
                for name in list(missing):
                    match(name,src.read(next(f for f in src.namelist() if f==name or f=='plugins/'+name)))
        self.assertEqual(missing,{})
        service = {'finance':'dashboard','catalog':'catalog','mail':'mail'}[key]
        put(self.plugins/f'felice_{key}/modules/{service}/actions/index.php',b'<?php exit(1);')
        baseline = self.files()
        identifier = self.install()
        for name,spec in meta['files'].items():
            self.assertEqual(sha((self.plugins/name).read_bytes()),spec['sha256'])
        self.assertEqual(self.install(),identifier)
        self.rollback(identifier)
        self.assertEqual(self.files(),baseline)

    def test_published_mail(self):
        self.real('mail')

    @unittest.skipUnless(os.getenv('FCC_FINANCE_BASE_ZIP'), 'needs additional Finance base files')
    def test_published_finance(self):
        self.real('finance',os.environ['FCC_FINANCE_BASE_ZIP'])

    @unittest.skipUnless(os.getenv('FCC_CATALOG_BASE_ZIP'), 'needs additional Catalog base files')
    def test_published_catalog(self):
        self.real('catalog',os.environ['FCC_CATALOG_BASE_ZIP'])


if __name__ == '__main__':
    unittest.main()
