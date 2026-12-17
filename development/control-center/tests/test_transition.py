"""Reversible HUB routing transition on a temporary, offline plugins tree."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE / 'tools'))
import transition as t


BOOTSTRAP = HERE.parents[1] / 'releases/FELICE_CONTROL_v0_9_80_1_CATALOG_BOOTSTRAP.tar.gz'
TARGETS = {t.MENU, t.TOP, t.CONTROL, t.UPDATES}
# The old menu package and CRM snapshot are external. Exercise their interfaces
# with small fixtures and separately check real input if provided.
MENU = b"""<?php
$admin = in_array($app_user['group_id'], [0, '0'], true);
$sub = ['dashboard'];
    if($admin)$sub[]='updates';
    if($admin)$sub[]='control';
"""
TRAP = b"<?php throw new Exception('Old or target plugin code executed');\r\n"
PHP = """
[$file, $method, $app_user, $registered] = json_decode($argv[1], true);
if ($registered !== null) define('AVAILABLE_PLUGINS', $registered);
$_SERVER['REQUEST_METHOD'] = $method;
$_POST = ['confirmed'=>'yes', 'update_action'=>'rollback', 'felice_hub_update_csrf'=>'token'];
$_SESSION = ['felice_hub_update_csrf'=>'token'];
$destination = null;
function url_for($route, $query) {
    global $destination;
    return $destination = $route.'?'.$query;
}
ob_start();
register_shutdown_function(function() {
    global $destination, $sub;
    ob_end_clean();
    echo json_encode([http_response_code(), $destination, $_SESSION, $sub ?? []]);
});
if (str_ends_with($file, '/updates/actions/index.php')) require dirname($file, 2).'/module_top.php';
require $file;
"""


def snapshot(root):
    return {f.relative_to(root).as_posix(): f.read_bytes() for f in root.rglob('*') if f.is_file()}


class TransitionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plugins = self.root / 'plugins'
        self.out = self.root / 'result'
        self.entry = self.plugins / t.ENTRY
        self.entry.parent.mkdir(parents=True)
        self.entry.write_bytes(TRAP)
        self.assertEqual(hashlib.sha256(BOOTSTRAP.read_bytes()).hexdigest(),
                         'bde95574c3be92bb661f6fac3f490f896dc45184e942e6b4ae1a9bb12ab3b81d')
        with tarfile.open(BOOTSTRAP) as archive:
            for name in set(t.BEFORE) - {t.MENU, t.TOP, t.UPDATES}:
                path = self.plugins / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(archive.extractfile('payload/' + name).read())
                self.assertEqual(t.sha(path.read_bytes()), t.BEFORE[name])
        external = {t.MENU: MENU, t.TOP: TRAP, t.UPDATES: TRAP + b'// legacy action'}
        for name, data in external.items():
            path = self.plugins / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        for mock in (patch.dict(t.BEFORE, {p: t.sha(v) for p, v in external.items()}),
                     patch.object(t, 'AFTER_MENU', t.sha(t.patch_menu(MENU)))):
            mock.start()
            self.addCleanup(mock.stop)
        (self.plugins / 'felice_hub/classes/updater.php').write_bytes(TRAP)
        (self.plugins / 'secret.conf').write_bytes(b'do not copy')
        (self.plugins / 'receipt.json').write_bytes(b'do not copy')

    def test_roundtrip_is_exact_deterministic_and_narrow(self):
        original = snapshot(self.plugins)
        t.build(self.plugins, self.out)
        other = self.root / 'again'
        t.build(self.plugins, other)
        self.assertEqual(snapshot(self.out), snapshot(other))
        self.assertEqual(snapshot(self.plugins), original)
        self.assertEqual(set(snapshot(self.out)), {'README.txt', 'checksums.json'} |
                         {f'{folder}/{name}' for folder in ('forward', 'restore') for name in TARGETS})
        checksums = json.loads((self.out / 'checksums.json').read_bytes())
        for folder, state in [('forward', 'after'), ('restore', 'before')]:
            shutil.copytree(self.out / folder, self.plugins, dirs_exist_ok=True)
            files = t.check(self.plugins, state)
            self.assertEqual({name: t.sha(data) for name, data in files.items()}, checksums[state])
        self.assertEqual(snapshot(self.plugins), original)

    def test_rejects_modified_sources_links_and_unsafe_output(self):
        for name in t.BEFORE:
            path = self.plugins / name
            original = path.read_bytes()
            path.write_bytes(original + b' ')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                t.build(self.plugins, self.out)
            self.assertFalse(self.out.exists())
            path.write_bytes(original)
        for output in (self.plugins / 'out', self.root):
            with self.assertRaises((ValueError, FileExistsError)):
                t.build(self.plugins, output)
        self.assertFalse((self.plugins / 'out').exists())
        path = self.plugins / t.MENU
        path.rename(self.root / 'menu.php')
        path.symlink_to(self.root / 'menu.php')
        with self.assertRaisesRegex(ValueError, 'links'):
            t.build(self.plugins, self.out)
        self.assertFalse(self.out.exists())

    def run_php(self, name, method='GET', user=(7, '0'), registered='felice_hub,felice_control'):
        request = [str(self.plugins / name), method, {'id': user[0], 'group_id': user[1]}, registered]
        result = subprocess.run(['php', '-r', PHP, json.dumps(request)], text=True,
                                capture_output=True, check=True, timeout=10)
        status, dest, session, menu = json.loads(result.stdout)
        self.assertEqual(session, {'felice_hub_update_csrf': 'token'})
        return status, dest, menu

    def test_actions_redirect_only_authenticated_admin_get(self):
        t.build(self.plugins, self.out)
        shutil.copytree(self.out / 'forward', self.plugins, dirs_exist_ok=True)
        original = snapshot(self.plugins)
        for action in (t.CONTROL, t.UPDATES):
            for user in [(7, '0'), ('8', 0)]:
                self.assertEqual(self.run_php(action, user=user),
                                 (302, 'felice_control/control_center/index?section=hub', []))
            for invalid in [(0, 0), ('x', '0'), (2, 1), (2, False), (2, None)]:
                self.assertEqual(self.run_php(action, user=invalid), (403, None, []))
            for method in ('POST', 'PUT', 'DELETE'):
                self.assertEqual(self.run_php(action, method), (405, None, []))
        self.assertEqual(snapshot(self.plugins), original)

    def test_menu_and_actions_require_exact_registration_and_entry(self):
        t.build(self.plugins, self.out)
        shutil.copytree(self.out / 'forward', self.plugins, dirs_exist_ok=True)
        self.assertEqual(self.run_php(t.MENU)[2], ['dashboard'])
        for registered in [None, 'felice_hub', 'felice_control_old', 'felice_hub,felice_control']:
            if registered == 'felice_hub,felice_control':
                self.entry.unlink()
                with self.assertRaises(FileNotFoundError):
                    t.check(self.plugins, 'after')
            self.assertEqual(self.run_php(t.MENU, registered=registered)[2],
                             ['dashboard', 'updates', 'control'])
            self.assertEqual(self.run_php(t.MENU, registered=registered, user=(1, 2))[2], ['dashboard'])
            for action in (t.CONTROL, t.UPDATES):
                self.assertEqual(self.run_php(action, registered=registered), (503, None, []))
                self.assertEqual(self.run_php(action, 'POST', registered=registered), (405, None, []))


class RealSnapshotTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get('FELICE_TRANSITION_PLUGINS'), 'detached plugin snapshot not provided')
    def test_exact_external_sources(self):
        plugins = Path(os.environ['FELICE_TRANSITION_PLUGINS'])
        original = t.check(plugins, 'before')
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / 'transition'
            t.build(plugins, output)
            self.assertEqual(snapshot(output / 'restore'), {n: original[n] for n in TARGETS})
            for name in TARGETS:
                subprocess.run(['php', '-l', output / 'forward' / name], capture_output=True, check=True)
            self.assertEqual(t.check(plugins, 'before'), original)


if __name__ == '__main__':
    unittest.main()
