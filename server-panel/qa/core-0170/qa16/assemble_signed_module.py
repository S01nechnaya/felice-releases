#!/usr/bin/env python3
"""Reassemble an already signed QA module without a signing key.

Only the exact previously verified Gitea distribution may be downloaded.
Small, already signed members are carried in a pinned recipe. Both each member
and the final compressed archive must match the coordinator's frozen bytes.
No extracted member is executed and no module is installed by this helper.
"""

import argparse
import base64
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import tarfile
import tempfile
import urllib.request


MODULE_KEY_SHA = "688eabc7d9617091b3ec7890a6e61a2b8b7dcda59c0895acd345c67b8f729af2"
UPSTREAM = "https://dl.gitea.com/gitea/28.5.0/gitea-28.5.0-linux-amd64.xz"
UPSTREAM_SHA = "8acbab92d1a01ddb256898d361377423d5a2da6b937845f5d5b192a28eead023"
UPSTREAM_BYTES = 42077420
SAFE_MEMBER = re.compile(r"^(?:manifest\.(?:json|sig)|payload/(?:install\.py|extension\.json|README_RU\.md|LICENSE\.GITEA\.txt|upstream-verification\.json)|payload/vendor/gitea-28\.5\.0-linux-amd64\.xz)$")


def fail(message):
    raise ValueError(message)


def unique_json(raw):
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                fail("duplicate recipe or manifest key")
            value[key] = item
        return value
    return json.loads(raw, object_pairs_hook=pairs)


def checked_blob(raw, spec):
    if len(raw) != spec["bytes"] or hashlib.sha256(raw).hexdigest() != spec["sha256"]:
        fail("signed input does not match its frozen digest")
    return raw


def load_inputs(recipe, upstream_file=None):
    value = unique_json(Path(recipe).read_bytes())
    if (set(value) != {"schema", "module_id", "version", "archive_bytes", "archive_sha256", "public_key_b64", "members"}
            or value["schema"] != "felice-signed-module-recipe/v1"
            or value["module_id"] not in {"mariadb", "gitea", "hosting", "migration"}
            or value["version"] != ("0.17.0-debian13" if value["module_id"] == "gitea" else "0.1.0-debian13")
            or type(value["archive_bytes"]) is not int or not 0 < value["archive_bytes"] <= 64 * 1024 * 1024
            or not re.fullmatch(r"[0-9a-f]{64}", value["archive_sha256"])):
        fail("unexpected fixed provider recipe")
    public = base64.b64decode(value["public_key_b64"], validate=True)
    if hashlib.sha256(public).hexdigest() != MODULE_KEY_SHA:
        fail("module public key does not match the existing trust anchor")
    entries = value["members"]
    if not isinstance(entries, dict) or not 5 <= len(entries) <= 8:
        fail("unexpected signed member count")
    payloads = {}
    for name, spec in sorted(entries.items()):
        if (not SAFE_MEMBER.fullmatch(name) or not isinstance(spec, dict)
                or set(spec) not in ({"sha256", "bytes", "base64"}, {"sha256", "bytes", "url"})
                or not re.fullmatch(r"[0-9a-f]{64}", spec.get("sha256", ""))
                or type(spec.get("bytes")) is not int or not 0 < spec["bytes"] <= 64 * 1024 * 1024):
            fail("unexpected signed member metadata")
        if "url" in spec:
            if (value["module_id"] != "gitea" or name != "payload/vendor/gitea-28.5.0-linux-amd64.xz"
                    or spec["url"] != UPSTREAM or spec["sha256"] != UPSTREAM_SHA or spec["bytes"] != UPSTREAM_BYTES):
                fail("recipe attempted an unreviewed download")
            if upstream_file:
                raw = Path(upstream_file).read_bytes()
            else:
                request = urllib.request.Request(UPSTREAM, headers={"User-Agent": "FELICE-Module-QA/0.17"})
                with urllib.request.urlopen(request, context=ssl.create_default_context(), timeout=180) as reply:
                    if reply.status != 200 or not reply.url.startswith("https://"):
                        fail("upstream distribution download did not remain HTTPS")
                    raw = reply.read(UPSTREAM_BYTES + 1)
        else:
            if spec["bytes"] > 1024 * 1024 or len(spec["base64"]) > 2 * 1024 * 1024:
                fail("embedded signed input is oversized")
            raw = base64.b64decode(spec["base64"], validate=True)
        payloads[name] = checked_blob(raw, spec)
    manifest = unique_json(payloads.get("manifest.json", b"{}"))
    if (manifest.get("schema") != 1 or manifest.get("id") != value["module_id"] or manifest.get("version") != value["version"]
            or set(payloads) != {"manifest.json", "manifest.sig", *manifest.get("files", {})}
            or len(payloads.get("manifest.sig", b"")) != 64
            or sum(map(len, payloads.values())) > 256 * 1024 * 1024):
        fail("signed manifest and recipe members differ")
    for name, digest in manifest["files"].items():
        if hashlib.sha256(payloads[name]).hexdigest() != digest:
            fail("member does not match the signed manifest")
    with tempfile.TemporaryDirectory(prefix="felice-verify-module-") as temporary:
        root = Path(temporary)
        for name, raw in (("manifest.json", payloads["manifest.json"]), ("manifest.sig", payloads["manifest.sig"]), ("public.pem", public)):
            (root / name).write_bytes(raw)
        result = subprocess.run(["openssl", "pkeyutl", "-verify", "-rawin", "-pubin", "-inkey", str(root / "public.pem"),
                                 "-in", str(root / "manifest.json"), "-sigfile", str(root / "manifest.sig")],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=15, check=False)
        if result.returncode:
            fail("existing publisher signature did not verify")
    return value, payloads


def assemble(recipe, output, upstream_file=None):
    value, payloads = load_inputs(recipe, upstream_file)
    output = Path(output)
    if output.exists() or output.is_symlink():
        fail("refusing to overwrite an existing QA module")
    fd, temporary = tempfile.mkstemp(prefix=".assembled-module-", dir=output.parent)
    temporary = Path(temporary)
    try:
        with os.fdopen(fd, "wb") as stream:
            with gzip.GzipFile(filename="", mode="wb", compresslevel=6, fileobj=stream, mtime=0) as compressed:
                with tarfile.open(fileobj=compressed, mode="w", format=tarfile.USTAR_FORMAT) as archive:
                    for name, raw in sorted(payloads.items()):
                        item = tarfile.TarInfo(name)
                        item.size, item.mode = len(raw), 0o600
                        item.uid = item.gid = item.mtime = 0
                        archive.addfile(item, io.BytesIO(raw))
            stream.flush(); os.fsync(stream.fileno())
        if temporary.stat().st_size != value["archive_bytes"] or hashlib.sha256(temporary.read_bytes()).hexdigest() != value["archive_sha256"]:
            fail("reassembled archive differs from the frozen coordinator artifact")
        os.link(temporary, output, follow_symlinks=False)
    finally:
        temporary.unlink(missing_ok=True)
    print(json.dumps({"module_id": value["module_id"], "archive_sha256": value["archive_sha256"],
                      "bytes": value["archive_bytes"], "existing_signature_verified": True, "installed": False}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recipe", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--upstream-file", type=Path)
    args = parser.parse_args()
    assemble(args.recipe, args.output, args.upstream_file)


if __name__ == "__main__":
    main()
