"""Exercise the actual ZIP in disposable PHP CRM trees. No runtime test hooks ship."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

DEV = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(DEV/'tools'))
import build_transition as pkg
import transition as tx

# Only this generated configuration and fixture functions are executed.
HARNESS = r'''
$req=json_decode(stream_get_contents(STDIN),true);
require 'config/server.php';
define('DIR_FS_CATALOG',getcwd().'/');
define('CFG_2STEP_VERIFICATION_ENABLED',1);
define('CFG_ENABLE_GUEST_LOGIN',1);
define('CFG_GUEST_LOGIN_USER',99);
$app_user=['id'=>42,'group_id'=>0];
function url_for($route,$params='',$hide=false) {
    return 'index.php?module='.$route;
}
$_GET=['module'=>'felice_transition/wizard/index']+($req['query']??[]);
$_POST=$req['post'];
$_SESSION=['app_logged_users_id'=>42,'two_step_verification_info'=>['is_checked'=>true]];
if ($req['session']) $_SESSION['felice_transition_v1']=$req['session'];
$_SERVER['DOCUMENT_ROOT']=getcwd();
$_SERVER['REQUEST_METHOD']=$req['verb'];
ob_start();
register_shutdown_function(static function() {
    global $fctPage;
    $out=ob_get_clean();
    echo json_encode([http_response_code() ?: 200,$_SESSION['felice_transition_v1']??[], $fctPage??null,$out],
        JSON_UNESCAPED_UNICODE|JSON_THROW_ON_ERROR);
});
require 'plugins/felice_transition/modules/wizard/actions/index.php';
'''


def snapshot(root):
    return {f.relative_to(root).as_posix():(tx.sha(f.read_bytes()),stat.S_IMODE(f.stat().st_mode))
            for f in root.rglob('*') if f.is_file()}


@unittest.skipUnless(os.getenv('FELICE_TRANSITION_PLUGINS'),'needs legacy code snapshot')
class TransitionWizard(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.crm=self.root/'crm'
        self.plugins=self.crm/'plugins'
        self.private=self.root/'felice_private'
        self.updater=self.private/'.felice_updater'
        self.updater.mkdir(parents=True)
        (self.updater/'last.json').write_bytes(b'{"changed":23}')
        (self.private/'module_manifest.json').write_bytes(b'{"release":"0.9.84"}')
        self.originals=tx.check(Path(os.environ['FELICE_TRANSITION_PLUGINS']),'before')
        for rel,data in self.originals.items():
            dest=self.plugins/rel
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(data)
        self.settings=self.crm/'config/server.php'
        self.settings.parent.mkdir()
        self.settings.write_bytes(b"<?php\r\n// local-only-placeholder\r\ndefine('AVAILABLE_PLUGINS', 'ext,felice_hub,felice_mail,');\r\n")
        self.settings.chmod(0o640)
        self.package=self.root/'transition.zip'
        pkg.build(self.package)
        with ZipFile(self.package) as z:
            z.extractall(self.crm)
        self.engine=self.crm/pkg.PREFIX/'classes/engine.php'
        self.session={}
        self.initial=snapshot(self.crm)

    def call(self,verb='GET',post=None,*,query=None,status=200,stop=False):
        req={'verb':verb,'post':post or {},'session':self.session,'query':query or {}}
        result=subprocess.run(['php','-d','allow_url_fopen=0','-r',HARNESS],cwd=self.crm,
            input=json.dumps(req),text=True,capture_output=True,timeout=10)
        self.assertEqual(result.returncode,87 if stop else 0,result.stderr+result.stdout[:350])
        self.assertEqual(result.stderr,'')
        if stop:
            return
        code,self.session,page,body=json.loads(result.stdout)
        self.assertEqual(code,status,body)
        self.assertNotIn('local-only-placeholder',result.stdout)
        return page

    def page(self,expected,**kwargs):
        result=self.call(**kwargs)
        self.assertEqual(result['status'],expected,result['message'])
        return result

    def form(self):
        return {key:self.session['form'][key] for key in ('operation','csrf','ticket')}

    def submit(self,**kwargs):
        self.call('POST',{**self.form(),'confirm':'yes'},status=303,**kwargs)

    def apply(self):
        self.page('ready')
        self.submit()
        result=self.page('applied')
        self.assertTrue(result['flash']['ok'])
        return result

    def test_exact_restore_and_retry(self):
        self.apply()
        self.assertEqual(self.settings.stat().st_mode&0o777,0o640)
        self.assertEqual((self.updater/'last.json').read_bytes(),b'{"changed":23}')
        tx.check(self.plugins,'after')
        self.submit()
        self.page('restored')
        self.assertEqual(self.initial,snapshot(self.crm))
        self.page('ready',query={'retry':'1'})
        self.submit()
        self.page('applied')
        self.submit()
        self.assertEqual(self.initial,snapshot(self.crm))

    def test_actual_lf_routes(self):
        for rel in tx.UPDATES_LF:
            f=self.plugins/rel
            f.write_bytes(f.read_bytes().replace(b'\r\n',b'\n'))
        before=snapshot(self.crm)
        self.apply()
        self.submit()
        self.assertEqual(before,snapshot(self.crm))

    @unittest.skipUnless(os.getenv('FCC_CRM_SNAPSHOT_ZIP'),'needs early CRM code snapshot')
    def test_early_without_control(self):
        with ZipFile(os.environ['FCC_CRM_SNAPSHOT_ZIP']) as z:
            for rel in (tx.MENU,tx.TOP,tx.UPDATES):
                (self.plugins/rel).write_bytes(z.read('plugins/'+rel))
        (self.plugins/'felice_hub/classes/control_v0975.php').unlink()
        shutil.rmtree(self.plugins/'felice_hub/modules/control_center')
        before=snapshot(self.crm)
        self.apply()
        self.assertFalse((self.plugins/tx.CONTROL).exists())
        self.assertEqual((self.plugins/tx.UPDATES).read_bytes(),tx.REDIRECT)
        self.submit()
        self.page('restored')
        self.assertEqual(before,snapshot(self.crm))

    def test_form_expiry_replay_and_confirmation(self):
        self.page('ready')
        post=self.form()
        for bad in [{'csrf':'bad'},{'ticket':'bad'},{'operation':'restore'},{'action':'go'},{'operation':'unknown'}]:
            self.call('POST',{**post,**bad},status=403)
        self.session['form']['expiry']=1
        self.call('POST',post,status=403)
        self.call('PUT',status=405)
        self.assertEqual(self.initial,snapshot(self.crm))
        self.page('ready')
        post=self.form()
        self.submit()
        self.call('POST',post,status=403)
        self.page('applied')
        current=snapshot(self.crm)
        self.call('POST',self.form(),status=403)
        self.assertEqual(current,snapshot(self.crm))

    def test_existing_directory_and_conflicting_links(self):
        folder=self.plugins/'felice_messengers'
        folder.mkdir()
        self.page('blocked')
        folder.rmdir()
        folder.symlink_to(self.private)
        self.page('blocked')
        folder.unlink()
        (self.updater/'control.lock').symlink_to(self.settings)
        self.page('blocked')
        self.assertEqual(self.initial,snapshot(self.crm))

    def test_deferred_change_and_busy_lock(self):
        for lock in ('control.lock','lock'):
            self.page('ready')
            with (self.updater/lock).open('a') as held:
                fcntl.flock(held,fcntl.LOCK_EX)
                self.submit()
            self.assertIn('обновление',self.session['flash']['message'])
            self.assertEqual(snapshot(self.crm),self.initial)
        self.page('ready')
        self.settings.write_bytes(self.settings.read_bytes()+b'// other session')
        latest=snapshot(self.crm)
        self.submit()
        self.assertFalse(self.session['flash']['ok'])
        self.assertEqual(snapshot(self.crm),latest)
        self.assertFalse(list(self.updater.glob('transition-*/state.json')))

    def test_mismatch_and_third_party_files_refuse_restore(self):
        self.apply()
        extra=self.plugins/'felice_control/user-note.txt'
        extra.write_bytes(b'unrelated file')
        before=snapshot(self.crm)
        self.submit()
        self.assertFalse(self.session['flash']['ok'])
        self.assertEqual(before,snapshot(self.crm))
        self.page('blocked')
        extra.unlink()
        self.page('applied')
        journal,=self.updater.glob('transition-*/state.json')
        record=json.loads(journal.read_text())
        backup=journal.parent/record['id']/'original/config/server.php'
        self.assertEqual(backup.stat().st_mode&0o777,0o600)
        backup.write_bytes(backup.read_bytes()+b'//changed')
        before=snapshot(self.crm)
        self.submit()
        self.page('blocked')
        self.assertEqual(before,snapshot(self.crm))

    def test_corrupt_wrapper_never_loaded(self):
        wrapper=self.engine.with_name('payload.php')
        wrapper.write_bytes(b'<?php exit(88);')
        self.page('blocked')

    def test_opcache_rejection_before_changes(self):
        # Emulate an inaccessible cache API only inside this detached fixture.
        raw=self.engine.read_text()
        start=raw.index('        return filter_var(')
        end=raw.index('    }',start)
        self.engine.write_text((raw[:start]+'        return true;\n'+raw[end:]).replace('opcache_invalidate','fake_cache_invalidate'))
        before=snapshot(self.crm)
        hook='function fake_cache_invalidate($path,$force) {return false;}'
        from unittest.mock import patch
        with patch(__name__+'.HARNESS',hook+HARNESS):
            self.page('ready')
            self.submit()
            self.assertFalse(self.session['flash']['ok'])
        self.assertEqual(before,snapshot(self.crm))

    def test_partial_install_auto_restore(self):
        # Inject a failure into a disposable copy immediately after the config swap.
        mark="            }\n            self::cacheCheck(array_map("
        raw=self.engine.read_text()
        self.assertEqual(raw.count(mark),1)
        self.engine.write_text(raw.replace(mark,"                throw new RuntimeException('fixture');\n"+mark))
        before=snapshot(self.crm)
        self.page('ready')
        self.submit()
        result=self.page('restored')
        self.assertIn('автоматически',result['flash']['message'])
        self.assertEqual(before,snapshot(self.crm))

    def test_stopped_php_recovery(self):
        raw=self.engine.read_text()
        mark="            $row['stage']='applied';"
        self.assertEqual(raw.count(mark),1)
        self.engine.write_text(raw.replace(mark,'            exit(87);\n'+mark))
        self.page('ready')
        self.submit(stop=True)
        self.engine.write_text(raw)
        self.page('interrupted')
        self.submit()
        self.page('restored')
        self.assertEqual(self.initial,snapshot(self.crm))

    def test_wrong_legacy_file_or_php_rejected(self):
        path=self.plugins/tx.CONTROL
        path.write_bytes(b'<?php exit(42);')
        before=snapshot(self.crm)
        self.page('blocked')
        self.assertEqual(before,snapshot(self.crm))


if __name__=='__main__':
    unittest.main()
