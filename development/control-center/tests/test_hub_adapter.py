"""Offline exercises of the HUB adapter. No code from the target plugins runs.

Set FELICE_HUB_C6_DIR to the reviewed C6 checkout's development/hub-1.0
directory to additionally build and exercise the real unpublished candidate.
"""
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile


CONTROL = Path(__file__).resolve().parents[1]
REPO = CONTROL.parents[1]
ADAPTER = CONTROL / "plugins/felice_control/classes/hub_adapter.php"
RELEASES = REPO / "releases"
DELTA = RELEASES / "FELICE_HUB_v0_9_84_MANAGEMENT.tar.gz"
MODULE = "felice_private/module_manifest.json"
UPDATER = "felice_hub/classes/updater.php"
C6 = Path(os.environ.get("FELICE_HUB_C6_DIR", REPO / "development/hub-1.0"))
PHP = """
require $argv[1];
try {
    $result = $argv[2] === 'rollback' ? fcc_hub_rollback($argv[3] ?? null) : fcc_hub_install($argv[2]);
    echo json_encode($result, JSON_THROW_ON_ERROR);
} catch (Throwable $e) {
    fwrite(STDERR, $e->getMessage());
    exit(1);
}
"""


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def read_archive(path):
    with tarfile.open(path, "r:gz") as archive:
        manifest = json.load(archive.extractfile("felice-update.json"))
        contents = {name: archive.extractfile("payload/" + name).read() for name in manifest["files"]}
    return manifest, contents


def repack(path, manifest, payload):
    entries = {"felice-update.json": json.dumps(manifest).encode()}
    entries.update({"payload/" + name: raw for name, raw in payload.items()})
    with tarfile.open(path, "w:gz", format=tarfile.USTAR_FORMAT) as archive:
        for name, raw in entries.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(raw)
            archive.addfile(entry, io.BytesIO(raw))
    return path


def published_0831():
    # Build from the repository's published deltas without extracting members.
    with zipfile.ZipFile(REPO / "development/hub-management-0.9.81-source.zip") as archive:
        files = {f.filename: archive.read(f) for f in archive.infolist()
                 if not f.is_dir() and f.filename.startswith(("felice_hub/", "felice_private/"))}
    for release in ("82", "82_1", "82_2", "83", "83_1"):
        manifest, payload = read_archive(RELEASES / f"FELICE_HUB_v0_9_{release}_MANAGEMENT.tar.gz")
        for name, spec in manifest["files"].items():
            before = sha(files[name]) if name in files else None
            if before != spec["before_sha256"] or sha(payload[name]) != spec["sha256"]:
                raise ValueError(f"Broken published HUB delta at {release} / {name}")
        files.update(payload)
    return files


class HubAdapter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = published_0831()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="fcc-hub-test-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plugins = self.root / "crm/plugins"
        self.private = self.root / "felice_private"
        self.adapter = self.plugins / "felice_control/classes/hub_adapter.php"
        self.adapter.parent.mkdir(parents=True)
        shutil.copyfile(ADAPTER, self.adapter)
        shutil.copyfile(ADAPTER.with_name("storage.php"), self.adapter.with_name("storage.php"))
        self.last = self.private / ".felice_updater/last.json"
        self.backups = self.private / "backups/updates"
        self.put("felice_hub/menu.php", b"<?php throw new Exception('target menu executed');")
        self.put(UPDATER, b"<?php throw new Exception('target updater executed');")
        for name, raw in self.base.items():
            self.put(name, raw)
        self.assertEqual(self.version(), "0.9.83.1")

    def target(self, name):
        self.assertTrue(name.startswith(("felice_hub/", "felice_private/")))
        self.assertNotIn("..", Path(name).parts)
        return (self.plugins if name.startswith("felice_hub/") else self.root) / name

    def put(self, name, raw):
        path = self.target(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)

    def version(self):
        return json.loads(self.target(MODULE).read_bytes())["release"]

    def invoke(self, action, error=None, expected_id=None):
        args = ["php", "-r", PHP, str(self.adapter), str(action)]
        if expected_id is not None:
            args.append(expected_id)
        process = subprocess.run(args, text=True, capture_output=True, timeout=60)
        self.assertEqual(self.adapter.read_bytes(), ADAPTER.read_bytes())
        if error is not None:
            self.assertEqual(process.returncode, 1, process.stdout + process.stderr)
            self.assertIn(error, process.stderr)
            return
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertEqual(process.stderr, "")
        return json.loads(process.stdout)

    def test_published_delta_repeat_and_rollback(self):
        manifest, payload = read_archive(DELTA)
        result = self.invoke(DELTA)
        self.assertEqual(result["changed"], len(payload))
        self.assertEqual(result["release"], "0.9.84")
        for name, raw in payload.items():
            self.assertEqual(self.target(name).read_bytes(), raw)
        pointer = self.last.read_bytes()
        self.assertEqual(self.invoke(DELTA)["changed"], 0)
        self.invoke("rollback", "Последнее обновление", expected_id="20000101-000000-00000000")
        self.assertEqual(self.last.read_bytes(), pointer)
        self.assertEqual(self.version(), "0.9.84")
        self.assertEqual(self.invoke("rollback", expected_id=result["id"])["restored"], len(payload))
        for name, spec in manifest["files"].items():
            path = self.target(name)
            self.assertEqual(sha(path.read_bytes()) if path.exists() else None, spec["before_sha256"])
        self.assertEqual(self.version(), "0.9.83.1")

    def test_shared_nonblocking_lock(self):
        self.last.parent.mkdir()
        with (self.last.parent / "lock").open("w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.invoke(DELTA, "Другое обновление")
            self.invoke("rollback", "Другое обновление")
        self.assertFalse(self.backups.exists())
        self.assertFalse(self.last.exists())

    def test_source_drift_and_missing_hash_stop_before_backup(self):
        manifest, payload = read_archive(DELTA)
        del manifest["files"][MODULE]["before_sha256"]
        self.invoke(repack(self.root / "missing.tar.gz", manifest, payload), "контрольная сумма")
        self.put(MODULE, self.target(MODULE).read_bytes() + b"\n")
        self.invoke(DELTA, "отличается")
        self.assertFalse(self.backups.exists())
        self.assertFalse(self.last.exists())
        for name in set(payload) - {MODULE}:
            path = self.target(name)
            self.assertEqual(path.read_bytes() if path.exists() else None, self.base.get(name))

    def test_deny_other_plugins_legacy_control_and_unreviewed_updater(self):
        self.invoke(RELEASES / "FELICE_HUB_v0_9_75_2_CONTROL_THREE_CHANNELS.tar.gz", "запрещённый путь")
        attempts = {
            "felice_control/classes/hub_adapter.php": "запрещённый путь",
            "felice_finance/menu.php": "запрещённый путь",
            "felice_hub/modules/control_center/actions/index.php": "запрещённый путь",
            "felice_hub/modules/updates/actions/index.php": "запрещённый путь",
            "felice_hub/menu.php": "запрещённый путь",
            "felice_hub/classes/control_center.php": "запрещённый путь",
            "felice_hub/classes/Updater.php": "запрещённый путь",
            UPDATER: "проверенная подготовка",
        }
        for index, (name, reason) in enumerate(attempts.items()):
            with self.subTest(path=name):
                manifest, payload = read_archive(DELTA)
                raw = b"<?php /* unexpected */"
                payload[name] = raw
                manifest["files"][name] = {"size": len(raw), "sha256": sha(raw), "before_sha256": None}
                self.invoke(repack(self.root / f"bad{index}.tar.gz", manifest, payload), reason)
        self.assertFalse(self.backups.exists())
        self.assertFalse(self.last.exists())

    def test_inconsistent_target_version_rejected_before_backup(self):
        manifest, payload = read_archive(DELTA)
        manifest["release"] = "0.9.85"
        self.invoke(repack(self.root / "wrong-version.tar.gz", manifest, payload), "архитектура модуля")
        self.assertFalse(self.backups.exists())
        self.assertFalse(self.last.exists())

    def test_preexisting_native_receipt_without_before_hash(self):
        result = self.invoke(DELTA)
        path = self.backups / result["id"] / "receipt.json"
        native = json.loads(path.read_bytes())
        for action in native["files"]:
            del action["before_sha256"]
        path.write_text(json.dumps(native), encoding="utf-8")
        self.assertEqual(self.invoke("rollback")["restored"], len(native["files"]))
        self.assertEqual(self.version(), "0.9.83.1")

    def test_symlink_and_corrupt_backup_stop_before_writes(self):
        module = self.target(MODULE)
        saved = self.root / "elsewhere.json"
        module.rename(saved)
        module.symlink_to(saved)
        self.invoke(DELTA, "ссылк")
        self.assertFalse(self.backups.exists())
        module.unlink()
        saved.rename(module)
        result = self.invoke(DELTA)
        (self.backups / result["id"] / "originals" / MODULE).write_bytes(b"corrupt")
        self.invoke("rollback", "Резервная копия изменена")
        for name, raw in read_archive(DELTA)[1].items():
            self.assertEqual(self.target(name).read_bytes(), raw)

    @unittest.skipUnless((C6 / "scripts/build_management_release.py").is_file(),
                         "Set FELICE_HUB_C6_DIR for the isolated C6 build and rollback test")
    def test_real_c6_guarded_preparation_install_and_two_rollbacks(self):
        def build(folder, *options):
            out = self.root / folder
            subprocess.run([sys.executable, "-B", str(C6 / "scripts/build_management_release.py"),
                            "--output", str(out), *options], check=True, stdout=subprocess.PIPE, timeout=120)
            archive, = out.glob("*.tar.gz")
            return archive

        bridge = build("bridge", "--updater-preparation-test")
        candidate = build("candidate")
        self.invoke(DELTA)
        prior = self.last.read_bytes()
        original = (C6 / "fixtures/native_updater.php").read_bytes()
        prepared = (C6 / "delivery/native_updater_hardened.php").read_bytes()

        # An unknown source, forged hash or manually copied updater cannot enable the upgrade.
        self.invoke(bridge, "Исходный установщик")
        manifest, payload = read_archive(bridge)
        manifest["files"][UPDATER]["before_sha256"] = sha(self.target(UPDATER).read_bytes())
        self.invoke(repack(self.root / "forged.tar.gz", manifest, payload), "проверенная подготовка")
        self.put(UPDATER, prepared)
        self.invoke(candidate, "квитанции подготовки")
        self.assertEqual(self.last.read_bytes(), prior)
        self.assertEqual(len(list(self.backups.iterdir())), 1)

        self.put(UPDATER, original)
        self.assertEqual(self.invoke(bridge)["changed"], 1)
        self.assertEqual(self.target(UPDATER).read_bytes(), prepared)
        preparation = self.last.read_bytes()
        self.assertEqual(self.invoke(bridge)["changed"], 0)
        self.assertEqual(self.last.read_bytes(), preparation)
        manifest, payload = read_archive(candidate)
        self.assertEqual(self.invoke(candidate)["changed"], len(payload))
        self.assertEqual(self.version(), "1.0.0")
        for name, raw in payload.items():
            self.assertEqual(self.target(name).read_bytes(), raw)
        pointer = self.last.read_bytes()
        self.assertEqual(self.invoke(candidate)["changed"], 0)
        self.invoke(DELTA, "устаревшее")
        self.assertEqual(self.last.read_bytes(), pointer)
        self.assertEqual(self.invoke("rollback")["restored"], len(payload))
        self.assertEqual(json.loads(self.last.read_bytes()), json.loads(preparation))
        for name, digest in manifest["base_files"].items():
            self.assertEqual(sha(self.target(name).read_bytes()), digest)
        for name in set(payload) - set(manifest["base_files"]):
            self.assertFalse(self.target(name).exists())
        self.assertEqual(self.version(), "0.9.84")
        self.assertEqual(self.invoke("rollback")["restored"], 1)
        self.assertEqual(self.target(UPDATER).read_bytes(), original)
        self.invoke("rollback", "Нет сохранённого обновления")


if __name__ == "__main__":
    unittest.main()
