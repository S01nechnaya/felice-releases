#!/usr/bin/env python3
"""Verify the fixed FELICE 0.16.2 module and prepare public release files.

This program does not install software, sign files, or change Git state.
Only the exact release pinned below can pass verification.
"""

import argparse
import base64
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


VERSION = "0.16.2-pilot"
BINARY_NAME = "felice-panel-0.16.2-pilot-linux-amd64"
CHECKSUM_NAME = "felice-panel-0.16.2-pilot.sha256"
MODULE_RELATIVE_PATH = (
    "server-panel/modules/panel-test-0162/FELICE_Module_Panel_0.16.2_TEST.tar.gz"
)
MODULE_SIZE = 5013914
MODULE_SHA256 = "ee28b9ef101e16d2631114ffc371b13b380835a7b845cbc7dec62da5d994daa6"
BINARY_SHA256 = "c1c68066068cd07ea5094cd38123ae1e2e723c36abc43a76032d0df0dd13f1d2"
FEED_SHA256 = "2cbe535cc12a7fd91e4d1ee9fd8087c63feec33a41c77344518689348dc2458c"
BINARY_URL = (
    "https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/"
    "server-panel/bin/" + BINARY_NAME
)
EXPECTED_MEMBERS = {
    "manifest.json": (
        839,
        "374c5f0f3ae68cd4946f3bcaf257b89275a2ef86b65afa144bca0f987185cbf1",
    ),
    "manifest.sig": (
        64,
        "cc516b04d60614416d537de13ded37ab86801cb82d64a5c71c33eb7eca593586",
    ),
    "payload/install.py": (
        8208,
        "39b8c82aeba6d7b44a1554392bf49fca1ca765995c1fba12cd7c987b2d3eaf3f",
    ),
    "payload/test.json": (871, FEED_SHA256),
    "payload/" + BINARY_NAME: (12636320, BINARY_SHA256),
}
MODULE_PUBLIC_KEY = b"""-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAjKTBjYhitYvZTuj9HZs6oxXiu28mJFw8ztyFkIVmddM=
-----END PUBLIC KEY-----
"""
MODULE_PUBLIC_KEY_SHA256 = "688eabc7d9617091b3ec7890a6e61a2b8b7dcda59c0895acd345c67b8f729af2"
UPDATE_PUBLIC_KEY = b"""-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAlfNEXPZiOzuLOPI5N8zhrL5RzVpaYA0BzNQxy129Khw=
-----END PUBLIC KEY-----
"""
UPDATE_PUBLIC_KEY_SHA256 = "0a9d2a523c6d63d1c9a78b7d85d144f94b541e9785d3cf1da9a43de89ad89256"


class VerificationError(Exception):
    """The fixed release failed a publication requirement."""


def require(condition, message):
    if not condition:
        raise VerificationError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Duplicate JSON object key")
        result[key] = value
    return result


def parse_json(data):
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_object)


def outside_git(path, repo_root):
    require(
        path != repo_root and repo_root not in path.parents,
        "Output directory must be outside the repository",
    )
    for parent in (path, *path.parents):
        require(
            not (parent / ".git").exists(),
            "Output directory must be outside any Git working tree",
        )


def read_module(path):
    with path.open("rb") as source:
        archive = source.read(MODULE_SIZE + 1)
    require(len(archive) == MODULE_SIZE, "Module size mismatch")
    require(digest(archive) == MODULE_SHA256, "Module SHA-256 mismatch")

    members = {}
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as archive_file:
        for member in archive_file:
            require(member.name in EXPECTED_MEMBERS, "Unexpected archive member")
            require(member.name not in members, "Duplicate archive member")
            require(
                member.type in (tarfile.REGTYPE, tarfile.AREGTYPE)
                and not member.issparse(),
                "Archive members must be ordinary regular files",
            )
            expected_size, expected_hash = EXPECTED_MEMBERS[member.name]
            require(member.size == expected_size, "Archive member size mismatch")
            source = archive_file.extractfile(member)
            require(source is not None, "Cannot read archive member")
            with source:
                data = source.read(expected_size + 1)
            require(len(data) == expected_size, "Truncated archive member")
            require(digest(data) == expected_hash, "Archive member SHA-256 mismatch")
            members[member.name] = data
    require(set(members) == set(EXPECTED_MEMBERS), "Missing archive member")
    return members


def verify_signature(openssl, directory, label, public_key, payload, signature):
    require(len(signature) == 64, "Invalid Ed25519 signature length")
    public_path = directory / (label + ".public.pem")
    payload_path = directory / (label + ".payload")
    signature_path = directory / (label + ".signature")
    public_path.write_bytes(public_key)
    payload_path.write_bytes(payload)
    signature_path.write_bytes(signature)
    result = subprocess.run(
        [
            openssl, "pkeyutl", "-verify", "-pubin", "-inkey", str(public_path),
            "-rawin", "-in", str(payload_path), "-sigfile", str(signature_path),
        ],
        cwd=directory,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=10,
        check=False,
    )
    require(result.returncode == 0, label + " signature verification failed")


def verify_contents(members, openssl, directory):
    require(digest(MODULE_PUBLIC_KEY) == MODULE_PUBLIC_KEY_SHA256, "Module public key mismatch")
    require(digest(UPDATE_PUBLIC_KEY) == UPDATE_PUBLIC_KEY_SHA256, "Update public key mismatch")
    verify_signature(
        openssl, directory, "module", MODULE_PUBLIC_KEY,
        members["manifest.json"], members["manifest.sig"],
    )
    manifest = parse_json(members["manifest.json"])
    require(isinstance(manifest, dict), "Invalid module manifest")
    expected_fields = {
        "schema": 1,
        "id": "panel-test-0162",
        "version": "0.16.2",
        "panel_min": "0.16.0",
        "arch": ["amd64"],
        "os": ["almalinux:10"],
        "entrypoint": "payload/install.py",
        "files": {
            name: expected_hash
            for name, (_, expected_hash) in EXPECTED_MEMBERS.items()
            if name.startswith("payload/")
        },
    }
    for key, expected_value in expected_fields.items():
        require(manifest.get(key) == expected_value, "Unexpected module field: " + key)

    raw_feed = members["payload/test.json"]
    require(digest(raw_feed) == FEED_SHA256, "Signed feed SHA-256 mismatch")
    feed = parse_json(raw_feed)
    require(isinstance(feed, dict), "Invalid release feed")
    require(set(feed) == {"schema", "payload", "signature"}, "Unexpected release feed fields")
    require(feed["schema"] == "felice-panel-release/v1", "Unexpected release feed schema")
    payload = feed["payload"]
    require(isinstance(payload, dict), "Invalid release payload")
    require(
        set(payload) == {"version", "channel", "binary_url", "sha256", "notes"},
        "Unexpected release payload fields",
    )
    require(payload["version"] == VERSION, "Unexpected release version")
    require(payload["channel"] == "test", "Unexpected release channel")
    require(payload["binary_url"] == BINARY_URL, "Unexpected release binary URL")
    require(payload["sha256"] == BINARY_SHA256, "Unexpected release binary hash")
    require(isinstance(payload["notes"], str), "Invalid release notes")
    require(isinstance(feed["signature"], str), "Invalid release signature")
    canonical = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    signature = base64.b64decode(feed["signature"], validate=True)
    verify_signature(openssl, directory, "feed", UPDATE_PUBLIC_KEY, canonical, signature)

    # Run only the verified release binary, only its side-effect-free version command.
    # The installer in the module is deliberately never executed.
    binary_path = directory / BINARY_NAME
    binary_path.write_bytes(members["payload/" + BINARY_NAME])
    binary_path.chmod(0o700)
    result = subprocess.run(
        [str(binary_path), "version"],
        cwd=directory,
        env={"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C", "TMPDIR": str(directory)},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=10,
        check=False,
    )
    require(
        result.returncode == 0 and result.stdout == (VERSION + "\n").encode("ascii")
        and not result.stderr,
        "Verified binary version check failed",
    )


def run(args):
    repo_root = Path(args.repo_root).resolve(strict=True)
    require(repo_root.is_dir(), "Repository root is not a directory")
    output_argument = Path(args.output_dir).absolute()
    require(not output_argument.is_symlink(), "Output directory cannot be a symlink")
    output_dir = output_argument.resolve()
    outside_git(output_dir, repo_root)
    require(output_dir.parent.is_dir(), "Output parent directory must already exist")
    if output_dir.exists():
        require(output_dir.is_dir() and not any(output_dir.iterdir()), "Output directory must be empty")

    openssl = shutil.which("openssl")
    require(openssl is not None, "OpenSSL is required")
    members = read_module(repo_root / MODULE_RELATIVE_PATH)
    with tempfile.TemporaryDirectory(prefix="felice-0162-verify-", dir=output_dir.parent) as temp:
        verify_contents(members, openssl, Path(temp))

    files = {
        BINARY_NAME: (members["payload/" + BINARY_NAME], 0o755),
        "test.json": (members["payload/test.json"], 0o644),
        CHECKSUM_NAME: ((BINARY_SHA256 + "  " + BINARY_NAME + "\n").encode("ascii"), 0o644),
    }
    output_dir.mkdir(mode=0o700, exist_ok=True)
    require(not any(output_dir.iterdir()), "Output directory changed during verification")
    written = []
    try:
        for filename, (data, mode) in files.items():
            destination = output_dir / filename
            with destination.open("xb") as output:
                written.append(destination)
                output.write(data)
            destination.chmod(mode)
    except Exception:
        for destination in written:
            destination.unlink(missing_ok=True)
        raise
    print(json.dumps({
        "status": "verified",
        "version": VERSION,
        "module_sha256": MODULE_SHA256,
        "files": [
            {"path": str(output_dir / name), "sha256": digest(data), "size": len(data)}
            for name, (data, _) in files.items()
        ],
    }, separators=(",", ":")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        run(args)
    except (VerificationError, OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as error:
        print(json.dumps({"status": "rejected", "error": str(error)}, separators=(",", ":")), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
