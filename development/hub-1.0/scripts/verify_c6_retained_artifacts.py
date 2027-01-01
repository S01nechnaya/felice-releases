#!/usr/bin/env python3
"""Read-only C6 evidence check; never installs or authorizes a release."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import tarfile
import zipfile

CANDIDATE = 'FELICE_HUB_v1_0_0_MANAGEMENT.tar.gz'
PREPARATION = 'FELICE_HUB_v0_9_84_UPDATER_PREPARATION_TEST.tar.gz'
CANDIDATE_CHECK = 'FELICE_HUB_v1_0_0_PACKAGE_CHECK.json'
PREPARATION_CHECK = 'FELICE_HUB_v0_9_84_UPDATER_PREPARATION_TEST_CHECK.json'
REPORT = 'HUB1_INSTALLED_TEST_REPORT.json'
UPDATER = 'felice_hub/classes/updater.php'
OLD_SHA = 'cbe9224ee036a645fe7c94490a57b0de1b6b849b3b0428722f21ede755c93f10'
NAMES = {CANDIDATE, PREPARATION, CANDIDATE_CHECK, PREPARATION_CHECK,
         REPORT, 'SHA256SUMS', 'felice-update.json'}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_zip(path):
    raw = path.read_bytes()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        require(len(names) == len(NAMES) and set(names) == NAMES, 'Unexpected ZIP members')
        data = {name: archive.read(name) for name in names}
    sums = [line.split(maxsplit=1) for line in data['SHA256SUMS'].decode('ascii').splitlines()]
    require(len(sums) == len(NAMES)-1 and {name for _, name in sums} == NAMES-{'SHA256SUMS'},
            'Incomplete or duplicate SHA256SUMS')
    for digest, name in sums:
        require(sha(data[name]) == digest, 'SHA256SUMS mismatch: ' + name)
    return sha(raw), data


def read_package(data, name, check_name):
    raw = data[name]
    check = json.loads(data[check_name])
    require(check['archive'] == name and check['sha256'] == sha(raw) and
            check['size'] == len(raw), 'Package report mismatch: ' + name)
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        members = archive.getmembers()
        require(all(m.isfile() for m in members), 'Non-file TAR member')
        manifest_bytes = archive.extractfile('felice-update.json').read()
        manifest = json.loads(manifest_bytes)
        files = manifest['files']
        expected = {'felice-update.json'} | {'payload/' + k for k in files}
        require(len(members) == len(expected) and set(archive.getnames()) == expected,
                'Unexpected TAR members')
        require(manifest['schema'] == 'felice.update.v1' and manifest['component'] == 'hub' and
                manifest['base_release'] == '0.9.84' and files == check['changed_files'],
                'Manifest identity mismatch: ' + name)
        for path, spec in files.items():
            payload = archive.extractfile('payload/' + path).read()
            require(len(payload) == spec['size'] and sha(payload) == spec['sha256'],
                    'Payload mismatch: ' + path)
    return manifest, manifest_bytes


def verify(first, second):
    first_sha, data = read_zip(first)
    second_sha, other = read_zip(second)
    require(data == other, 'Independent retained artifacts differ internally')
    bridge, _ = read_package(data, PREPARATION, PREPARATION_CHECK)
    candidate, embedded = read_package(data, CANDIDATE, CANDIDATE_CHECK)
    require(embedded == data['felice-update.json'], 'External manifest differs')
    require(bridge['release'] == '0.9.84' and candidate['release'] == '1.0.0' and
            set(bridge['files']) == {UPDATER}, 'Unexpected preparation or candidate release')
    prep = bridge['files'][UPDATER]
    require(prep['before_sha256'] == OLD_SHA and UPDATER not in candidate['files'] and
            candidate['base_files'][UPDATER] == prep['sha256'], 'Preparation chain mismatch')
    expected = dict(candidate['base_files'])
    for path, spec in candidate['files'].items():
        require(expected.get(path) == spec['before_sha256'], 'Base hash mismatch: ' + path)
        expected[path] = spec['sha256']
    report = json.loads(data[REPORT])
    require(report['installed_component_sha256'] == expected and
            report['component_count_including_agent_manifest'] == len(expected) and
            report['archive_sha256'] == sha(data[CANDIDATE]) and
            report['preparation_archive_sha256'] == sha(data[PREPARATION]), 'Install report mismatch')
    for key in ('native_preparation_install_reinstall_rollback_verified',
                'native_check_channel_and_separate_install_verified',
                'control_transport_only_replaced', 'byte_identical_independent_rebuild'):
        require(report[key] is True, 'Missing evidence: ' + key)
    for key in ('hardened_updater_preloaded_fixture', 'legacy_preparation_before_sha256_enforced',
                'safe_first_delivery_verified', 'publication_authorized'):
        require(report[key] is False, 'Unexpected evidence state: ' + key)
    return {'zip_sha256': [first_sha, second_sha], 'all_internal_bytes_identical': True,
            'candidate_sha256': sha(data[CANDIDATE]), 'candidate_size': len(data[CANDIDATE]),
            'preparation_sha256': sha(data[PREPARATION]), 'preparation_size': len(data[PREPARATION]),
            'candidate_payload_files': len(candidate['files']), 'installed_components': len(expected),
            'safe_first_delivery_verified': False, 'publication_authorized': False}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('first', type=Path)
    parser.add_argument('second', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.first, args.second), indent=2))
