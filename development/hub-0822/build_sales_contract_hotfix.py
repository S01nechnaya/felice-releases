#!/usr/bin/env python3
"""Build a narrowly scoped, verified HUB 0.9.82.2 hotfix from official public releases.

No network, secrets, API requests, CRM writes, or deployment occur here.
Input is exactly the source archive plus immutable published delta archives.
"""
from __future__ import annotations
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import shutil
import tarfile
import zipfile

BASE = "0.9.82.1"
RELEASE = "0.9.82.2"
ARCHIVE = "FELICE_HUB_v0_9_82_2_MANAGEMENT.tar.gz"
EPOCH = 1796601600
CONTRACTS = "felice_private/hub/app/agent_contracts.py"
WORKER = "felice_private/hub/app/unified_agent.py"
APP_MANIFEST = "felice_private/hub/app/agent_release_manifest.json"
MODULE_MANIFEST = "felice_private/module_manifest.json"
CHANGED = (CONTRACTS, WORKER, APP_MANIFEST, MODULE_MANIFEST)

def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()

def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))

def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def published_delta(root: Path, tar_name: str, expected_base: str, expected_release: str, work: Path) -> None:
    tar_path = root / "releases" / tar_name
    check_path = root / "releases" / tar_name.replace("_MANAGEMENT.tar.gz", "_PACKAGE_CHECK.json")
    check = read_json(check_path)
    assert check["release"] == expected_release and check["base_release"] == expected_base, "Unrecognized published delta"
    assert digest(tar_path.read_bytes()) == check["sha256"], "Published delta checksum changed"
    with tarfile.open(tar_path, "r:gz") as archive:
        members = archive.getmembers()
        assert len({m.name for m in members}) == len(members), "Duplicate paths in archive"
        for member in members:
            assert member.isfile() and not member.issym() and not member.islnk(), "Unsafe archive member"
            assert member.name == "felice-update.json" or member.name.startswith("payload/"), "Unrecognized archive path"
            assert ".." not in Path(member.name).parts and not Path(member.name).is_absolute(), "Traversal in archive"
        info = json.loads(archive.extractfile("felice-update.json").read())
        assert info["release"] == expected_release and info["base_release"] == expected_base
        assert info["component"] == "hub"
        assert set(info["files"]) == set(check["changed_files"])
        for path, meta in sorted(info["files"].items()):
            assert not path.startswith("/") and ".." not in Path(path).parts
            target = work / path
            before = target.read_bytes() if target.exists() else None
            expected_before = meta.get("before_sha256")
            assert (digest(before) if before is not None else None) == expected_before, f"Preimage mismatch: {path}"
            new = archive.extractfile("payload/" + path).read()
            assert digest(new) == meta["sha256"] and len(new) == meta["size"], path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(new)
    assert all(digest((work / p).read_bytes()) == d["sha256"] for p, d in check["changed_files"].items())

def apply_source_fix(work: Path) -> None:
    p = work / CONTRACTS
    data = p.read_text(encoding="utf-8")
    assert "VERSION = '1.3.0'" in data, "Unexpected acceptance contract revision"
    data = data.replace("VERSION = '1.3.0'", "VERSION = '1.3.1'", 1)
    old = "(?:формируй|составляй|показывай|выводи|создавай|отправляй|меняй|изменяй|публикуй|проводи|выполняй|проверяй|анализируй|рассчитывай|предлагай|"
    new = "(?:формируй|составляй|показывай|выводи|создавай|отправляй|меняй|изменяй|публикуй|проводи|выполняй|проверяй|анализируй|рассчитывай|предлагай|присваивай|приписывай|считай|называй|объявляй|отождествляй|"
    assert data.count(old) == 1, "Negative-command parser changed; manual review required"
    data = data.replace(old, new, 1)
    old_check = """    if c.get('sources'):
        actual=set(list(m.get('queried_sources') or [])+list(m.get('used_sources') or [])+[m.get('source')])
        if 'avito_live_api' in actual:actual.add('avito')
        unavailable={str(x.get('source')):str(x.get('reason') or '') for x in m.get('unavailable_sources',[]) if isinstance(x,dict)}
        for source in c['sources']:
            check('requested_source_'+source,source in actual or bool(unavailable.get(source) and unavailable[source] in text))
"""
    new_check = """    if c.get('sources'):
        # Sales question #164 included Avito/Direct ONLY as a prohibition on
        # guessed lead attribution. Old version 1.3.0 incorrectly treated this
        # as a request to read both sources. A saved failed job may retain this
        # sealed contract, so accept only the verified original negative clause.
        # Do not mutate the stored contract or relax real cross-source reads.
        required_sources=list(c['sources'])
        legacy_scope=(c.get('contract_version')=='1.3.0' and c.get('skill')=='sales'
                      and original is not None
                      and c.get('original_sha256')==hashlib.sha256(str(original).encode()).hexdigest())
        if legacy_scope:
            positive=set(explicit_sources(original))
            negative_attribution=_has(
                r'\\bне\\s+(?:присваивай|приписывай|считай|называй|отождествляй)\\b[^.!?;\\n]*\\b(?:авито|директ)\\b',
                _norm(original))
            if negative_attribution:
                required_sources=[source for source in required_sources
                                  if source in positive or source not in ('avito','yandex_direct')]
        actual=set(list(m.get('queried_sources') or [])+list(m.get('used_sources') or [])+[m.get('source')])
        if 'avito_live_api' in actual:actual.add('avito')
        unavailable={str(x.get('source')):str(x.get('reason') or '') for x in m.get('unavailable_sources',[]) if isinstance(x,dict)}
        for source in required_sources:
            check('requested_source_'+source,source in actual or bool(unavailable.get(source) and unavailable[source] in text))
"""
    assert data.count(old_check) == 1, "Acceptance code changed; manual review required"
    data = data.replace(old_check, new_check, 1)
    p.write_text(data, encoding="utf-8")
    p = work / WORKER
    code = p.read_text(encoding="utf-8")
    assert code.count('VERSION = "0.9.82.1"') == 1, "Unexpected installed Worker identity"
    p.write_text(code.replace('VERSION = "0.9.82.1"', 'VERSION = "0.9.82.2"', 1), encoding="utf-8")

    manifest = read_json(work / APP_MANIFEST)
    assert manifest.get("release_version") == BASE
    manifest["release_version"] = RELEASE
    for name in (CONTRACTS, WORKER):
        key = name.removeprefix("felice_private/")
        content = (work / name).read_bytes()
        assert key in manifest["components"], f"Missing checksum member {key}"
        manifest["components"][key] = {"sha256": digest(content), "size": len(content)}
    manifest["routing_fix_0_9_82_2"] = {
        "error": "caseaccesserror: requested_source_avito, requested_source_yandex_direct",
        "scope": "sales source contract; no ACL changes",
        "legacy_case": "original-task hash preserved; real positive cross-source requests still enforced",
        "added_api_or_external_writes": False,
        "live_server_verified": False
    }
    write_json(work / APP_MANIFEST, manifest)

    module = read_json(work / MODULE_MANIFEST)
    assert module.get("version") == BASE and module.get("agent") == BASE
    module.update(version=RELEASE, release=RELEASE, agent=RELEASE, requires_agent_restart=True,
                  hotfix="0.9.82.2: ignore negated Avito/Direct source examples in sales-only questions; preserve actual cross-source ACL.")
    module["sales_contract_negative_attribution_fix_0_9_82_2"] = {
        "source_detection": "positive instructions only",
        "legacy_job_164": "verified original question only",
        "write_actions": "unchanged and disabled",
        "business_source_scope": "unchanged; existing hardware/materials dataset is not kitchen orders"
    }
    write_json(work / MODULE_MANIFEST, module)
    # The agent manifest records a checksum of the separate module manifest.
    # Seal that dependency LAST; otherwise integrity reports a stale hash.
    module_bytes = (work / MODULE_MANIFEST).read_bytes()
    assert "module_manifest.json" in manifest["components"]
    manifest["components"]["module_manifest.json"] = {
        "sha256": digest(module_bytes), "size": len(module_bytes)}
    write_json(work / APP_MANIFEST, manifest)

def make_release(root: Path, output: Path, previous: dict[str, bytes]):
    output.mkdir(parents=True, exist_ok=True)
    members = {}
    changed = {}
    for path in CHANGED:
        raw = (root / path).read_bytes()
        before = previous[path]
        assert raw != before, path
        changed[path] = {"sha256": digest(raw), "size": len(raw), "before_sha256": digest(before)}
        members["payload/" + path] = raw
    info = {
        "schema": "felice.update.v1", "release": RELEASE, "base_release": BASE, "component": "hub",
        "requires_agent_restart": True,
        "description": "Исправление ложного запроса Авито/Директа при анализе продаж; сохранение подтверждения источников.",
        "files": changed,
    }
    members["felice-update.json"] = (json.dumps(info, ensure_ascii=False, indent=2) + "\n").encode()
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for path, content in sorted(members.items()):
            item = tarfile.TarInfo(path)
            item.size, item.mode, item.mtime = len(content), 0o644, EPOCH
            item.uid=item.gid=0
            item.uname=item.gname=""
            tar.addfile(item, io.BytesIO(content))
    compressed = gzip.compress(data.getvalue(), compresslevel=9, mtime=EPOCH)
    (output / ARCHIVE).write_bytes(compressed)
    with tarfile.open(fileobj=io.BytesIO(compressed), mode="r:gz") as tar:
        assert set(tar.getnames()) == set(members)
        for path, value in members.items():
            assert tar.extractfile(path).read() == value
    checks = {
        "schema": "felice.management.package-check.v1", "release": RELEASE, "base_release": BASE,
        "archive": ARCHIVE, "sha256": digest(compressed), "size": len(compressed),
        "changed_files": changed, "release_component_count": 72,
        "archive_hashes_verified": True, "live_server_installed": False, "live_worker_restarted": False,
        "worker_sha256": digest((root / WORKER).read_bytes()),
        "fix_scope": "sales-only source request contract, no changes to business source readers or privileges",
    }
    name = "FELICE_HUB_v0_9_82_2_PACKAGE_CHECK.json"
    write_json(output / name, checks)
    write_json(output / "felice-update.json", info)
    print(json.dumps({k:v for k,v in checks.items() if k != "changed_files"}, ensure_ascii=False))
    return checks

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repository", type=Path, default=Path("."))
    parser.add_argument("--work", type=Path, default=Path("candidate_0822"))
    parser.add_argument("--output", type=Path, default=Path("candidate_release_0822"))
    args = parser.parse_args()
    repo = args.repository.resolve()
    work = args.work.resolve()
    output = args.output.resolve()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    with zipfile.ZipFile(repo / "development/hub-management-0.9.81-source.zip") as archive:
        for item in archive.infolist():
            assert not Path(item.filename).is_absolute() and ".." not in Path(item.filename).parts
        archive.extractall(work)
    published_delta(repo, "FELICE_HUB_v0_9_82_MANAGEMENT.tar.gz", "0.9.81", "0.9.82", work)
    published_delta(repo, "FELICE_HUB_v0_9_82_1_MANAGEMENT.tar.gz", "0.9.82", BASE, work)
    assert (work / WORKER).read_bytes().startswith(b"#!/usr/bin/env python3")
    assert digest((work / WORKER).read_bytes()) == "94d8c42aec0826f75c09ff0da7200711d1d4f12bb1e4f84b051ed931a2febcf0", "Unexpected 0.9.82.1 Worker"
    previous = {p: (work / p).read_bytes() for p in CHANGED}
    apply_source_fix(work)
    checks=make_release(work,output,previous)
    assert set(checks["changed_files"]) == set(CHANGED)
    assert read_json(repo / "latest-hub.json")["release"] == BASE, "Main channel changed; do not stage"
if __name__=="__main__":
    main()
