"""Gate for the authorized detached C6 experiment; never an installer.

Runs the two pinned Control integration cases and a source-manifest drift case
on temporary fixtures. Every archive rebuilt by those cases must equal the
archive already tested by the native HUB CI job. No network or CRM actor
is used by the tests. The Control checkout is supplied by the CI checkout step.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

PIN = "dc91cbee199460f4ce0feff6a205fceca2805b1a"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--control-checkout", type=Path, required=True)
    parser.add_argument("--package-evidence", type=Path, required=True)
    args = parser.parse_args()
    control = args.control_checkout.resolve()
    evidence = args.package_evidence.resolve()
    hub = Path(__file__).resolve().parents[1]
    revision = subprocess.check_output(
        ["git", "-C", str(control), "rev-parse", "HEAD"], text=True
    ).strip()
    if revision != PIN:
        raise RuntimeError("Unexpected Control checkout revision")
    if control == hub or not (hub / "scripts/build_management_release.py").is_file():
        raise RuntimeError("Separate Control and HUB checkouts required")
    os.environ["FELICE_HUB_C6_DIR"] = str(hub)
    sys.path.insert(0, str(control / "development/control-center/tests"))
    import test_c6
    from test_c6 import NativeC6, ctl, hub as control_hub
    if control_hub.C6.resolve() != hub:
        raise RuntimeError("Pinned tests are not using the current HUB sources")

    archives = {}
    digests = {}
    for folder, report in (
        ("prepare", "FELICE_HUB_v0_9_84_UPDATER_PREPARATION_TEST_CHECK.json"),
        ("candidate", "FELICE_HUB_v1_0_0_PACKAGE_CHECK.json"),
    ):
        meta = json.loads((evidence / report).read_text(encoding="utf-8"))
        path = evidence / Path(meta["archive"]).name
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != meta["sha256"] or len(raw) != meta["size"]:
            raise RuntimeError("Native CI package identity mismatch: " + folder)
        archives[folder] = raw
        digests[folder] = digest

    class VerifiedHandoff(NativeC6):
        def build(self, folder, *options):
            result = super().build(folder, *options)
            self.assertEqual(result.read_bytes(), archives[folder],
                             "Control used different archive bytes: " + folder)
            return result

        def test_changed_source_manifest_refused_before_preparation(self):
            token = self.publish_to_fixture(self.bridge)
            module = self.private / "module_manifest.json"
            module.write_bytes(module.read_bytes() + b"\n")
            changed = self.snapshot()
            pointer = self.last.read_bytes()
            backups = {p.relative_to(self.backups).as_posix(): p.read_bytes()
                       for p in self.backups.rglob("*") if p.is_file()}
            with patch.object(ctl, "PHP", "define('FCC_ISOLATED_C6',true);\n" + ctl.PHP):
                self.assertIn("точная версия", self.case.action(
                    "install", candidate=token, confirm="yes", ok=False))
            self.assertEqual(self.original, self.updater.read_bytes())
            self.assertEqual(changed, self.snapshot())
            self.assertEqual(pointer, self.last.read_bytes())
            self.assertEqual(backups, {p.relative_to(self.backups).as_posix(): p.read_bytes()
                                      for p in self.backups.rglob("*") if p.is_file()})

    names = (
        "test_control_exclusion_across_native_handoff",
        "test_isolated_native_control_roundtrip",
        "test_changed_source_manifest_refused_before_preparation",
    )
    suite = unittest.TestSuite(VerifiedHandoff(name) for name in names)
    outcome = unittest.TextTestRunner(verbosity=2).run(suite)
    if not outcome.wasSuccessful() or outcome.testsRun != len(names) or outcome.skipped:
        raise SystemExit("C6 pinned Control handoff did not pass all tests")
    report = {
        "control_commit": PIN,
        "hub_ci_checkout_commit": subprocess.check_output(
            ["git", "-C", str(hub), "rev-parse", "HEAD"], text=True).strip(),
        "archive_sha256": digests["candidate"],
        "preparation_archive_sha256": digests["prepare"],
        "byte_identical_to_native_ci_archives": True,
        "tests": list(names),
        "tests_passed": len(names),
        "source_updater_and_manifest_guard_verified": True,
        "cooperating_control_writers_excluded": True,
        "native_installer_preserved": True,
        "two_step_rollback_verified": True,
        "scope": "detached temporary fixture, single authorized entry, CLI only",
        "legacy_or_arbitrary_writers_excluded_by_fixture_only": True,
        "online_first_delivery_verified": False,
        "publication_authorized": False,
    }
    (evidence / "HUB1_CONTROL_HANDOFF_TEST_REPORT.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
