#!/usr/bin/env python3
"""Independently verify retained push/PR C6 ZIPs with pinned Control evidence.

The ZIP digests and actual checkout commits must come from trusted GitHub
metadata and job logs respectively. No install or publication is authorized.
"""
import argparse
import io
import json
from pathlib import Path
import re
import tempfile
import zipfile

import verify_c6_retained_artifacts as native

REPORT = 'HUB1_CONTROL_HANDOFF_TEST_REPORT.json'
PIN = 'dc91cbee199460f4ce0feff6a205fceca2805b1a'
TESTS = [
    'test_control_exclusion_across_native_handoff',
    'test_isolated_native_control_roundtrip',
    'test_changed_source_manifest_refused_before_preparation',
]
TRUE = ('byte_identical_to_native_ci_archives', 'source_updater_and_manifest_guard_verified',
        'cooperating_control_writers_excluded', 'native_installer_preserved',
        'two_step_rollback_verified', 'legacy_or_arbitrary_writers_excluded_by_fixture_only')
FALSE = ('online_first_delivery_verified', 'publication_authorized')


def inspect(path, expected_zip, expected_checkout):
    native.require(re.fullmatch(r'[0-9a-f]{64}', expected_zip) is not None, 'Invalid ZIP digest')
    native.require(re.fullmatch(r'[0-9a-f]{40}', expected_checkout) is not None, 'Invalid checkout SHA')
    raw = path.read_bytes()
    native.require(native.sha(raw) == expected_zip, 'Retained ZIP digest mismatch')
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        native.require(len(names) == len(native.NAMES)+1 and set(names) == native.NAMES | {REPORT},
                       'Unexpected retained handoff ZIP members')
        data = {name: archive.read(name) for name in names}
    report = json.loads(data.pop(REPORT))
    native.require(report['control_commit'] == PIN and report['hub_ci_checkout_commit'] == expected_checkout,
                   'Handoff checkout identity mismatch')
    native.require(report['tests'] == TESTS and type(report['tests_passed']) is int and
                   report['tests_passed'] == len(TESTS), 'Incomplete handoff tests')
    native.require(report['scope'] == 'detached temporary fixture, single authorized entry, CLI only',
                   'Unexpected handoff scope')
    for key in TRUE:
        native.require(report[key] is True, 'Missing handoff evidence: ' + key)
    for key in FALSE:
        native.require(report[key] is False, 'Unexpected handoff authorization: ' + key)
    native.require(report['archive_sha256'] == native.sha(data[native.CANDIDATE]) and
                   report['preparation_archive_sha256'] == native.sha(data[native.PREPARATION]),
                   'Handoff archive identity mismatch')
    return data, report


def verify(first, second, first_zip_sha, second_zip_sha, first_checkout, second_checkout):
    a, ar = inspect(first, first_zip_sha, first_checkout)
    b, br = inspect(second, second_zip_sha, second_checkout)
    native.require(a == b, 'Native evidence differs across runs')
    # The PR job checks a synthetic merge checkout; only that field may differ.
    native.require({k: v for k, v in ar.items() if k != 'hub_ci_checkout_commit'} ==
                   {k: v for k, v in br.items() if k != 'hub_ci_checkout_commit'},
                   'Handoff evidence differs across runs')
    with tempfile.TemporaryDirectory(prefix='c6-evidence-') as tmp:
        paths = [Path(tmp)/name for name in ('push-native.zip', 'pr-native.zip')]
        for path, data in zip(paths, (a, b)):
            with zipfile.ZipFile(path, 'w') as archive:
                for name, raw in sorted(data.items()):
                    archive.writestr(name, raw)
        verified = native.verify(*paths)
    # Replace temporary re-packed ZIP digests with the actual retained ZIP digests.
    verified.update(zip_sha256=[first_zip_sha, second_zip_sha],
                    all_internal_bytes_identical=first_checkout == second_checkout and ar == br,
                    native_evidence_bytes_identical=True, control_commit=PIN,
                    checkout_commits=[first_checkout, second_checkout], handoff_tests_passed=3,
                    isolated_first_delivery_verified=True, online_first_delivery_verified=False,
                    publication_authorized=False)
    return verified


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('first', type=Path)
    parser.add_argument('second', type=Path)
    for flag in ('first-zip-sha', 'second-zip-sha', 'first-checkout', 'second-checkout'):
        parser.add_argument('--'+flag, required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.first, args.second, args.first_zip_sha, args.second_zip_sha,
                            args.first_checkout, args.second_checkout), indent=2))
