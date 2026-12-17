"""Offline checks for the wizard archive. Never run the installed plugins."""
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

DEV = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEV / 'tools'))
import build_transition as b
import transition as t


class WizardBundle(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.project = self.root / 'dev'
        self.output = self.root / 'transition.zip'
        self.wizard = self.project / 'transition' / b.PREFIX
        self.plugins = self.project / 'plugins'
        shutil.copytree(DEV / 'plugins', self.plugins)
        actual = DEV / 'transition' / b.PREFIX
        shutil.copytree(actual, self.wizard)
        mock_root = patch.object(b, 'DEV', self.project)
        mock_root.start()
        self.addCleanup(mock_root.stop)

    def test_exact_files_and_php_payload(self):
        digest = b.build(self.output)
        self.assertEqual(digest, hashlib.sha256(self.output.read_bytes()).hexdigest())
        target = self.root / 'isolated'
        with ZipFile(self.output) as zip_file:
            known = {b.PREFIX + name for name in (*b.WIZARD, b.PAYLOAD)}
            self.assertEqual(sorted(known), zip_file.namelist())
            self.assertEqual(len(known), 5)
            self.assertIsNone(zip_file.testzip())
            for info in zip_file.infolist():
                self.assertEqual(info.external_attr >> 16, stat.S_IFREG | 0o644)
            zip_file.extractall(target)
        for name in b.WIZARD:
            self.assertEqual((self.wizard / name).read_bytes(), (target / b.PREFIX / name).read_bytes())
        payload = target / b.PREFIX / b.PAYLOAD
        # The only executable operation is decoding the generated constant data.
        result = subprocess.run(
            ['php', '-d', 'open_basedir=' + str(target), '-d', 'allow_url_fopen=0',
             '-r', 'echo json_encode(require $argv[1], JSON_THROW_ON_ERROR);', payload],
            cwd=target, capture_output=True, check=True, timeout=15)
        self.assertFalse(result.stderr)
        content = json.loads(result.stdout)
        self.assertEqual(set(content), {'schema', 'files', 'before', 'after', 'replacements'})
        self.assertEqual(content['schema'], 'felice.transition.v1')
        self.assertEqual(set(content['before']), set(t.BEFORE))
        for name, digest in t.BEFORE.items():
            hashes = [digest] + ([t.UPDATES_LF[name]] if name in t.UPDATES_LF else [])
            self.assertEqual(content['before'][name], hashes)
        self.assertEqual(content['after'], t.after_hashes())
        self.assertEqual(set(content['replacements']), set(t.REPLACEMENTS))
        self.assertEqual(len(content['files']), 17)
        self.assertNotIn('felice_control/classes/c6.php', content['files'])
        self.assertEqual(set(content['files']), set(b.MODULES))
        for group in ('files', 'replacements'):
            for name, record in content[group].items():
                expected = t.REPLACEMENTS[name] if group == 'replacements' else (self.plugins / name).read_bytes()
                self.assertEqual(set(record), {'sha256', 'data'})
                self.assertEqual(base64.b64decode(record['data'], validate=True), expected)
                self.assertEqual(record['sha256'], hashlib.sha256(expected).hexdigest())

    def test_deterministic_without_timestamps_or_experiment(self):
        digest = b.build(self.output)
        self.assertEqual(b.build(self.output), digest)
        for source in (self.wizard / b.WIZARD[0], self.plugins / b.MODULES[0]):
            os.utime(source, (946684800, 946684800))
            source.chmod(0o600)
        (self.plugins / 'felice_control/classes/c6.php').write_bytes(b'<?php exit(1);')
        second = self.root / 'again.zip'
        self.assertEqual(b.build(second), digest)
        self.assertEqual(second.read_bytes(), self.output.read_bytes())

    def test_no_unknown_files_links_or_secret_material(self):
        source = self.plugins / b.MODULES[0]
        for extra in (self.plugins / 'felice_control/.env', self.wizard / 'classes/server.php'):
            extra.write_bytes(b'ignored')
            with self.assertRaises(ValueError):
                b.build(self.output)
            extra.unlink()
        for example in (b'<?php $password = "only-a-test";', b'<?php // -----BEGIN PRIVATE KEY-----'):
            source.write_bytes(example)
            with self.assertRaises(ValueError):
                b.build(self.output)
        source.unlink()
        source.symlink_to(self.wizard / b.WIZARD[0])
        with self.assertRaises(ValueError):
            b.build(self.output)
        self.assertFalse(self.output.exists())

    def test_preserve_existing_output_and_sources(self):
        self.output.write_bytes(b'previous')
        with self.assertRaises(ValueError):
            b.build(self.output)
        self.assertEqual(self.output.read_bytes(), b'previous')
        for path in (self.plugins / 'bad.zip', self.wizard / 'bad.zip', self.root / 'bad.php'):
            with self.assertRaises(ValueError):
                b.build(path)
            self.assertFalse(path.exists())
        alias = self.root / 'link.zip'
        alias.symlink_to(self.output)
        with self.assertRaises(ValueError):
            b.build(alias)
        self.assertEqual(self.output.read_bytes(), b'previous')


if __name__ == '__main__':
    unittest.main()
