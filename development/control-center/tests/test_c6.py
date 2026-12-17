"""Integration with the exact two native updaters on isolated files, through the Control action."""
import fcntl
import select
import json
import unittest.mock
import shutil
import subprocess
import sys
import unittest

import test_control as ctl
import test_hub_adapter as hub


@unittest.skipUnless((hub.C6/'scripts/build_management_release.py').is_file(), 'needs C6 source checkout')
class NativeC6(unittest.TestCase):
    def setUp(self):
        self.case = ctl.Control()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.case.enabled += ',felice_hub'
        self.case.key = 'hub'
        self.root = self.case.site
        self.private = self.root/'felice_private'
        self.updater = self.case.plugins/hub.UPDATER
        self.last = self.private/'.felice_updater/last.json'
        self.backups = self.private/'backups/updates'
        for name,value in hub.published_0831().items():
            ctl.put((self.case.plugins if name.startswith('felice_hub/') else self.root)/name, value)
        ctl.put(self.case.plugins/'felice_hub/menu.php',b'<?php // fixture')
        ctl.put(self.case.plugins/'felice_hub/modules/dashboard/actions/index.php',b'<?php // fixture')
        ctl.put(self.updater,(hub.C6/'fixtures/native_updater.php').read_bytes())
        self.original = self.updater.read_bytes()
        self.prepared = (hub.C6/'delivery/native_updater_hardened.php').read_bytes()
        # A published HUB update is also exercised through the CRM action.
        github = self.case.github
        self.feed = github/'latest-hub.json'
        shutil.copyfile(ctl.ROOT/'latest-hub.json',self.feed)
        shutil.copyfile(hub.DELTA,github/hub.DELTA.name)
        self.case.action('install',candidate=self.case.check(),confirm='yes')
        self.assertEqual(self.version(),'0.9.84')
        self.base = self.snapshot()
        self.bridge = self.build('prepare','--updater-preparation-test')
        self.candidate = self.build('candidate')

    def version(self):
        return json.loads((self.private/'module_manifest.json').read_text())['release']

    def build(self, folder, *options):
        dest=self.root/folder
        subprocess.run([sys.executable,'-B',str(hub.C6/'scripts/build_management_release.py'),
                        '--output',str(dest),*options],capture_output=True,check=True,timeout=120)
        archive, = dest.glob('*.tar.gz')
        return archive

    def snapshot(self):
        return {p.relative_to(self.root).as_posix():hub.sha(p.read_bytes())
                for folder in (self.private,self.case.plugins) for p in folder.rglob('*') if p.is_file()
                and '.felice_updater' not in p.parts and 'backups' not in p.parts}

    def publish_to_fixture(self,archive):
        meta,_=hub.read_archive(archive)
        shutil.copyfile(archive,self.case.github/archive.name)
        self.feed.write_text(json.dumps({'module':'hub','schema':'felice.control.feed.v1','release':meta['release'],
            'sha256':hub.sha(archive.read_bytes()),'download_url':ctl.BASE+'releases/'+archive.name}))
        return self.case.check()

    def test_control_exclusion_across_native_handoff(self):
        # A separate process holds the actual outer gate after preflight.
        # Neither the ordinary writer nor another native handoff may enter.
        token = self.publish_to_fixture(self.bridge)
        script = """
        require $argv[1];
        $private = fcc_store_private_root();
        fcc_store_exclusive($private, function () use ($private,$argv) {
            [$meta] = fcc_hub_archive_contents($argv[2]);
            fcc_hub_preflight_base($meta,$private,fcc_hub_plugin_root());
            echo "ready"; fflush(STDOUT);
            fgets(STDIN);
        });
        """
        library = self.case.plugins/'felice_control/classes/control.php'
        with subprocess.Popen(['php','-r',script,library,self.bridge], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as held:
            try:
                self.assertTrue(select.select([held.stdout],[],[],10)[0])
                self.assertEqual(held.stdout.read(5),b'ready')
                last = self.last.read_bytes()
                with unittest.mock.patch.object(ctl,'PHP',"define('FCC_ISOLATED_C6',true);"+ctl.PHP):
                    self.assertIn('выполняется',self.case.action('install',candidate=token,confirm='yes',ok=False))
                self.assertIn('выполняется',self.case.action('rollback',receipt=json.loads(last)['id'],
                                                          confirm='yes',ok=False))
                self.assertEqual(last,self.last.read_bytes())
                self.assertEqual(self.base,self.snapshot())
            finally:
                _,errors=held.communicate(b'end',timeout=10)
                self.assertEqual(errors,b'')
                self.assertEqual(held.returncode,0)

    def test_isolated_native_control_roundtrip(self):
        # The regular CRM action cannot use the experimental handoff.
        token=self.publish_to_fixture(self.bridge)
        self.assertIn('стенде',self.case.action('install',candidate=token,confirm='yes',ok=False))
        with unittest.mock.patch.object(ctl,'PHP',"define('FCC_ISOLATED_C6',true);\n"+ctl.PHP):
            previous=self.last.read_bytes()
            # A modified PHP file must not even be included, let alone replaced.
            self.updater.write_bytes(b'<?php exit(88);')
            changed=self.snapshot()
            self.assertIn('изменён',self.case.action('install',candidate=token,confirm='yes',ok=False))
            self.assertEqual(changed,self.snapshot())
            self.updater.write_bytes(self.original)
            for name in ['control.lock','lock']:
                with (self.last.parent/name).open('a') as other:
                    fcntl.flock(other,fcntl.LOCK_EX)
                    self.assertIn('выполняется',self.case.action('install',candidate=token,confirm='yes',ok=False))
            self.assertEqual(self.base,self.snapshot())
            self.assertEqual(self.last.read_bytes(),previous)
            self.assertEqual(len(list(self.backups.iterdir())),1)
            self.case.action('install',candidate=token,confirm='yes')
            self.assertEqual(self.updater.read_bytes(),self.prepared)
            prepared=self.last.read_bytes()
            receipt=json.loads((self.backups/json.loads(prepared)['id']/'receipt.json').read_bytes())
            self.assertEqual([x['rel'] for x in receipt['files']],[hub.UPDATER])
            # Original .84 receipts (as opposed to the separate adapter) lack this key.
            self.assertNotIn('before_sha256',receipt['files'][0])
            self.case.action('install',candidate=self.case.check(),confirm='yes')
            self.assertEqual(prepared,self.last.read_bytes())
            self.case.action('install',candidate=self.publish_to_fixture(self.candidate),confirm='yes')
            self.assertEqual(self.version(),'1.0.0')
            candidate=self.last.read_bytes()
            self.case.action('install',candidate=self.case.check(),confirm='yes')
            self.assertEqual(candidate,self.last.read_bytes())
            self.case.rollback(json.loads(candidate)['id'])
            self.assertEqual(self.version(),'0.9.84')
            self.assertEqual(json.loads(prepared),json.loads(self.last.read_bytes()))
            self.case.rollback(json.loads(prepared)['id'])
            self.assertEqual(self.updater.read_bytes(),self.original)
            self.assertEqual(self.base,self.snapshot())


if __name__ == '__main__':
    unittest.main()
