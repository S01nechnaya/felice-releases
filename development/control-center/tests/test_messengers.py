"""Offline Rukovoditel route tests. Real shipping ACL fingerprint, no CRM data or network."""
import html
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
HUB_SOURCE = ROOT.parent / 'hub-management-0.9.81-source.zip'
RUN = r"""
define('DIR_FS_CATALOG', __DIR__);
define('AVAILABLE_PLUGINS', 'felice_messengers,felice_notifications,felice_wamm,felice_hub');
define('CFG_2STEP_VERIFICATION_ENABLED', 1);
define('CFG_ENABLE_GUEST_LOGIN', 1);
define('CFG_GUEST_LOGIN_USER', 29);
$scenario = $argv[1];
$app_user = ['id'=>17,'group_id'=>$scenario==='admin' ? 0 : 7];
$_SESSION = ['app_logged_users_id'=>'17','two_step_verification_info'=>['is_checked'=>true]];
$_SERVER['REQUEST_METHOD'] = $scenario==='post' ? 'POST' : 'GET';
if ($scenario==='guest') { $app_user['id']=29; $_SESSION['app_logged_users_id']=29; }
if ($scenario==='bad-session') $_SESSION['app_logged_users_id'] = '17x';
if ($scenario==='wrong-session') $_SESSION['app_logged_users_id'] = '3';
if ($scenario==='pending') $_SESSION['two_step_verification_info']['is_checked']=false;
if ($scenario==='bad-group') $app_user['group_id']='0x';
if ($scenario==='missing-session') unset($_SESSION['app_logged_users_id']);
if ($scenario==='forged-action') $app_module_action='send';
$_GET = ['order_id'=>999, 'avito_account'=>222, 'phone'=>'private-fixture'];
function url_for($route,$params='',$hide=false) {
    if (!$hide) throw new Exception('Do not add the session ID');
    return 'index.php?module='.$route.($params!==''?'&'.$params:'');
}
class FeliceWamm {
    static function fullAuth(){return $GLOBALS['scenario']!=='native-denied';}
    static function isAdmin(){return $GLOBALS['app_user']['group_id']===0;}
}
class FeliceNotifications {
    static function fullAuth(){return $GLOBALS['scenario']!=='native-denied';}
}
class FeliceNotificationsSettings {
    static function bool_value($name,$default) {
        if ($name!=='chat_button_enabled') throw new Exception('No secret settings');
        return $GLOBALS['scenario']!=='chat-off';
    }
}
require 'felice_messengers/menu.php';
register_shutdown_function(function() {
    echo "\nSTATUS:".(http_response_code()?:200).":".count($GLOBALS['app_plugin_menu']['menu']??[]);
});
if ($scenario!=='direct-view') require 'felice_messengers/modules/inbox/actions/index.php';
require 'felice_messengers/modules/inbox/views/index.php';
"""

DB = r"""<?php
class FeliceHub080Db {
    public static function connect() { return new self(); }
    private $rows=[];
    public function prepare($sql) {
        if (!str_contains($sql, 'SELECT scope_type') || !str_contains($sql, 'acl_enabled')
            || !str_contains($sql,'avito_view_messenger') || !str_contains($sql, 'layer_avito')) exit('BAD_ACL');
        return $this;
    }
    public function bind_param($types, $id, $group) {return $types==='ii' && $id===17 && $group===7;}
    public function execute() {return true;}
    public function get_result() {
        $mode = $GLOBALS['scenario'];
        if ($mode==='matrix-off') return $this;
        if ($mode!=='missing-layer') $this->rows[]=['scope_type'=>'group','permission_code'=>'layer_avito','allowed'=>1];
        if ($mode!=='missing-inbox') $this->rows[]=['scope_type'=>'group','permission_code'=>'avito_view_messenger','allowed'=>1];
        if ($mode==='override') $this->rows[]=['scope_type'=>'user','permission_code'=>'avito_view_messenger','allowed'=>0];
        return $this;
    }
    public function query($sql) {
        if (in_array($GLOBALS['scenario'], ['matrix-off','missing-layer','missing-inbox','override'],true)) exit('ACL_BYPASS');
        foreach (['SELECT a.id', 'a.enabled=1', "a.source_code='avito'", "c.connector_type='avito_live_api'",
                  'avito_user_id', 'JSON_VALID', 'account_role'] as $test) if (!str_contains($sql, $test)) exit('UNSAFE_QUERY');
        if ($GLOBALS['scenario']==='db-unavailable') throw new Exception('private-fixture');
        $this->rows=[['id'=>71,'label'=>'factory'],['id'=>72,'label'=>'pro'],['id'=>74,'label'=>'sandbox'],
            ['id'=>75,'label'=>'private-fixture'],['id'=>'222&evil','label'=>'factory']];
        return $this;
    }
    public function fetch_assoc(){return array_shift($this->rows);}
    public function close(){}
}
"""


class Messengers(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        shutil.copytree(ROOT / 'plugins/felice_messengers', self.root / 'felice_messengers')

    def routes(self, plugin, modules):
        for module in modules:
            for folder in ('actions','views'):
                dest = self.root / f'felice_{plugin}/modules/{module}/{folder}/index.php'
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text("<?php exit('TARGET_MUST_NOT_EXECUTE');")

    def services(self):
        self.routes('notifications', ['profile', 'chat'])
        self.routes('wamm', ['profile', 'admin'])

    def hub(self):
        self.routes('hub', ['marketing_center'])
        access = self.root / 'felice_hub/classes/hub_v086/access.php'
        access.parent.mkdir(parents=True)
        with zipfile.ZipFile(HUB_SOURCE) as z:
            access.write_bytes(z.read('felice_hub/classes/hub_v086/access.php'))
        db = self.root / 'felice_hub/classes/hub_v080/db.php'
        db.parent.mkdir(parents=True)
        db.write_text(DB)
        return access

    def render(self, scenario='member', status=200, menu=1):
        p = subprocess.run(['php','-d','allow_url_fopen=0','-d','display_errors=1',
                            '-d','disable_functions=curl_exec,curl_multi_exec,fsockopen,stream_socket_client',
                            '-r',RUN,scenario], cwd=self.root, capture_output=True, text=True, check=True)
        self.assertEqual(p.stderr, '')
        self.assertTrue(p.stdout.endswith(f'STATUS:{status}:{menu}'), p.stdout[-180:])
        self.assertNotIn('private-fixture', p.stdout)
        self.assertNotIn('TARGET_MUST_NOT_EXECUTE', p.stdout)
        self.assertNotIn('avito_account=222', p.stdout)
        return p.stdout.rsplit('STATUS:',1)[0]

    def test_authentication(self):
        self.services()
        self.hub()
        for case in ('bad-session','wrong-session','missing-session','pending','guest','bad-group'):
            self.assertNotIn('fm-inbox', self.render(case,403,0))
        for case in ('post','forged-action'):
            self.render(case,405)
        self.render('direct-view',403)

    def test_independent_inbox(self):
        manifest = json.loads((self.root / 'felice_messengers/module_manifest.json').read_text())
        self.assertEqual((manifest['module'],manifest['release']),('messengers','1.0.0-dev.1'))
        self.assertIn('Чаты пока недоступны', self.render())
        self.services()
        page = self.render()
        self.assertIn('felice_notifications/chat/index', page)
        self.assertIn('felice_notifications/profile/index', page)
        self.assertIn('felice_wamm/profile/index', page)
        self.assertNotIn('felice_wamm/admin/index', page)
        self.assertIn('felice_wamm/admin/index', self.render('admin'))
        self.assertNotIn('felice_notifications/chat/index', self.render('chat-off'))
        self.assertNotIn('felice_notifications/', self.render('native-denied'))
        self.assertNotIn('felice_wamm/', self.render('native-denied'))

    def test_access_and_scoped_links(self):
        access = self.hub()
        page = html.unescape(self.render())
        for account in (71,72,74,75):
            self.assertIn('felice_hub/marketing_center/index&tab=avito&avito_view=messages&avito_queue=all'
                          '&messenger_screen=list&avito_account='+str(account), page)
        self.assertEqual(page.count('avito_account='),4)
        self.assertIn('Тестовый аккаунт · №74', page)
        self.assertIn('Аккаунт · №75', page)
        self.assertIn('ФеличеПРО',self.render('admin'))
        for case in ('matrix-off','missing-layer','missing-inbox','override','db-unavailable'):
            self.assertNotIn('avito_account=',self.render(case))
        access.write_text('<?php exit("UNREVIEWED_ACL");')
        self.assertNotIn('avito_account=',self.render())
        self.assertNotIn('avito_account=',self.render('admin'))

    def test_no_symlinked_entry(self):
        self.services()
        original = self.root / 'felice_notifications/modules/chat'
        original.rename(self.root / 'redirected')
        original.symlink_to(self.root / 'redirected',target_is_directory=True)
        page = self.render()
        self.assertNotIn('felice_notifications/chat/index',page)
        self.assertIn('felice_notifications/profile/index',page)


if __name__ == '__main__':
    unittest.main()
