#!/usr/bin/env python3
"""Validate the immutable 0.9.84 release package from repository files only.

No network, no server access. The manifest is verified against package bytes.
This ensures future integration is anchored to the actual published baseline.
"""

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[4]
PACKAGE = ROOT / "releases" / "FELICE_HUB_v0_9_84_MANAGEMENT.tar.gz"
CHECKS = ROOT / "releases" / "FELICE_HUB_v0_9_84_PACKAGE_CHECK.json"
FEED = ROOT / "latest-hub.json"


def verify() -> dict:
    report = json.loads(CHECKS.read_text(encoding="utf-8"))
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    if report.get("release") != "0.9.84" or feed.get("release") != "0.9.84":
        raise ValueError("Development baseline must remain 0.9.84")
    archived_bytes = PACKAGE.read_bytes()
    digest = hashlib.sha256(archived_bytes).hexdigest()
    if digest != report["sha256"] or digest != feed["sha256"]:
        raise ValueError("Baseline package hash differs from published 0.9.84")
    verified = []
    previews = {}
    with tarfile.open(PACKAGE, "r:gz") as archive:
        members = archive.getmembers()
        for item in members:
            if item.issym() or item.islnk() or item.name.startswith("/") or ".." in Path(item.name).parts:
                raise ValueError("Unsafe path inside published archive")
        regular = [item for item in members if item.isfile()]
        for target, info in report["changed_files"].items():
            selected = [item for item in regular if item.name.lstrip("./") == target or
                        item.name.endswith("/" + target)]
            if len(selected) != 1:
                raise ValueError(f"Expected a unique archived file: {target}; found {len(selected)}")
            f = archive.extractfile(selected[0])
            if f is None:
                raise ValueError("Archive member unreadable")
            data = f.read()
            if hashlib.sha256(data).hexdigest() != info["sha256"]:
                raise ValueError(f"Published file differs from manifest: {target}")
            if len(data) != info["size"]:
                raise ValueError(f"Published size differs: {target}")
            verified.append(target)
            if target.endswith(("agent_management_readers.py", "agent_hub1_strategy.py")):
                try:
                    tree = ast.parse(data.decode("utf-8"))
                    defs = [node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]
                    previews[target] = defs[:60]
                except (UnicodeDecodeError, SyntaxError) as exc:
                    raise ValueError(f"Published Python module is not parseable: {target}") from exc
    return {"status": "VERIFIED", "baseline": "0.9.84", "archive_sha256": digest,
            "verified_component_files": len(verified), "module_entrypoints_preview": previews}


if __name__ == "__main__":
    try:
        print(json.dumps(verify(), ensure_ascii=False, indent=2))
    except (ValueError, KeyError, OSError, tarfile.TarError) as err:
        print("Baseline validation FAILED:", err, file=sys.stderr)
        sys.exit(1)