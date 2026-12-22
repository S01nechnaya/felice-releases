#!/usr/bin/python3
"""Signed update/rollback acceptance, ONLY in a disposable Debian 13 VM.

The installed production updater and its main()/flock, signature, hash, runtime
compatibility, binary replacement and systemd code are used without alteration.
Only download() is replaced with an exact-URL, root-private fixture transport.
Fixtures are never uploaded to a release feed. Passwords/cookies/state remain
inside the guest; reports contain only public versions, hashes and check names.
This verifies a storage release update, not arbitrary schema downgrade or power loss.
"""

import argparse
import base64
import contextlib
from dataclasses import dataclass
import fcntl
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import pwd
import re
import ssl
import stat
import subprocess
import sys
import urllib.request


INSTALLED_UPDATER = Path("/usr/local/libexec/felice-panel-updater.py")
CERT = Path("/etc/felice-panel/tls/cert.pem")
BASE = "https://raw.githubusercontent.com/S01nechnaya/felice-releases/main/server-panel/debian13/"
ORIGINAL_VERSION = "0.17.0-pilot"
TARGET_VERSION = "0.17.2-pilot"
TARGET_FILENAME = "felice-panel-" + TARGET_VERSION + "-linux-amd64"
MANIFEST_URL = BASE + "test.json"
BINARY_URL = BASE + "bin/" + TARGET_FILENAME
RELEASE_KEY_SHA256 = "0a9d2a523c6d63d1c9a78b7d85d144f94b541e9785d3cf1da9a43de89ad89256"
ROOT_UID = 0
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}


class Failure(RuntimeError):
    """Only a controlled, non-secret message may cross the harness boundary."""


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def protected_parents(path):
    path = Path(path)
    if not path.is_absolute() or os.path.normpath(str(path)) != str(path):
        raise Failure("QA path must be absolute and normalized")
    for parent in reversed(path.parents):
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != ROOT_UID or info.st_mode & 0o022:
            raise Failure("QA path has an unsafe parent")


def checked_read(path, maximum, *, uid=None, mode=None, parents=True):
    path = Path(path)
    if parents:
        protected_parents(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        owner = ROOT_UID if uid is None else uid
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != owner or info.st_nlink != 1
                or info.st_mode & 0o022 or not 0 < info.st_size <= maximum
                or mode is not None and stat.S_IMODE(info.st_mode) != mode):
            raise Failure("QA input has unsafe metadata")
        value = handle.read(maximum + 1)
    if len(value) > maximum:
        raise Failure("QA input exceeds its size limit")
    return value, (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode), info.st_nlink)


class FixtureTransport:
    """No fallback network access, redirects, caller URLs or alternate paths."""
    def __init__(self, directory):
        directory = Path(directory)
        protected_parents(directory)
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != ROOT_UID or stat.S_IMODE(info.st_mode) != 0o700:
            raise Failure("update fixture directory must be root-owned 0700")
        self.manifest, _ = checked_read(directory / "test.json", 16000, mode=0o600)
        self.binary, _ = checked_read(directory / TARGET_FILENAME, 24 * 1024 * 1024, mode=0o700)
        self.calls = []

    def __call__(self, url, maximum):
        if type(maximum) is not int or maximum < 0:
            raise Failure("invalid fixture download bound")
        values = {MANIFEST_URL: self.manifest, BINARY_URL: self.binary}
        if url not in values:
            raise Failure("fixture transport rejected an unpinned URL")
        self.calls.append(url)
        value = values[url]
        if len(value) > maximum:
            raise Failure("fixture download exceeds updater limit")
        return value


def load_installed_updater():
    raw, _ = checked_read(INSTALLED_UPDATER, 256 * 1024, mode=0o700)
    spec = importlib.util.spec_from_file_location("felice_installed_updater_acceptance", INSTALLED_UPDATER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if module.host_platform() != "debian:13" or module.release_base() != BASE:
        raise Failure("installed updater is not using the pinned Debian 13 route")
    public_key = module.protected_bytes(module.PUBLIC_KEY, 4096)
    if sha256(public_key) != RELEASE_KEY_SHA256:
        raise Failure("installed release key differs from the bootstrap pin")
    return module, sha256(raw)


def invoke(updater, arguments):
    if tuple(arguments) not in {("check", "test"), ("apply",), ("rollback",)}:
        raise Failure("unsupported acceptance operation")
    previous = sys.argv
    output = io.StringIO()
    try:
        sys.argv = [str(INSTALLED_UPDATER), *arguments]
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            try:
                updater.main()
            except SystemExit as exc:
                if exc.code not in (None, 0):
                    raise Failure("updater main exited unsuccessfully") from None
    finally:
        sys.argv = previous
        output.close()


def expect_rejection(updater, arguments, message_fragment):
    try:
        invoke(updater, arguments)
    except RuntimeError as exc:
        # Inspect the known updater result privately; never print raw messages.
        if message_fragment not in str(exc):
            raise Failure("updater rejected the fixture for an unexpected reason") from None
        return
    raise Failure("updater accepted a fixture that should have been rejected")


def binary_image(updater, path):
    updater.protected_binary(path)
    raw = updater.protected_bytes(path, updater.MAX_BINARY)
    return sha256(raw)


def unit_snapshot():
    result = {}
    for unit in ("felice-agent.service", "felice-panel.service"):
        answer = subprocess.run(["/usr/bin/systemctl", "show", "--no-pager", "--property=ActiveState,MainPID", unit],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=ENV, timeout=15, check=False)
        if answer.returncode or len(answer.stdout) > 4096:
            raise Failure("cannot inspect update service state")
        values = dict(line.split("=", 1) for line in answer.stdout.decode("ascii").splitlines() if "=" in line)
        if values.get("ActiveState") != "active" or not values.get("MainPID", "").isdigit() or int(values["MainPID"]) <= 1:
            raise Failure("both update services must be active")
        result[unit] = int(values["MainPID"])
    return result


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise Failure("local update health redirected unexpectedly")


def secure_health(updater, expected):
    checked_read(CERT, 64 * 1024)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect(),
        urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(CERT))))
    with opener.open(updater.panel_health_url(), timeout=10) as response:
        raw = response.read(8193)
        if response.status != 200 or len(raw) > 8192:
            raise Failure("trusted HTTPS update health is unavailable")
    value = json.loads(raw)
    if not isinstance(value, dict) or value.get("ok") is not True or value.get("version") != expected:
        raise Failure("trusted HTTPS reports an unexpected release")


@dataclass(repr=False)
class PrivateState:
    roots: dict
    mfa: tuple
    sessions_metadata: tuple
    sessions_hash: str
    sessions: dict


def capture_state(updater):
    roots = {}
    for path in (updater.CONFIG, updater.CAPABILITIES, updater.EXTENSION_STATE, updater.MANAGED_STATE):
        if os.path.lexists(path):
            raw, metadata = checked_read(path, 1024 * 1024)
            roots[str(path)] = (sha256(raw), metadata)
        else:
            roots[str(path)] = None
    account = pwd.getpwnam("felice-panel")
    protected_parents(updater.RUNTIME)
    info = updater.RUNTIME.lstat()
    if (account.pw_uid == 0 or not stat.S_ISDIR(info.st_mode) or info.st_uid != account.pw_uid
            or info.st_gid != account.pw_gid or stat.S_IMODE(info.st_mode) != 0o700):
        raise Failure("runtime directory metadata changed")
    mfa, mfa_meta = checked_read(updater.RUNTIME / "mfa-state.json", 128 * 1024,
                               uid=account.pw_uid, mode=0o600, parents=False)
    sessions, sessions_meta = checked_read(updater.RUNTIME / "sessions.json", 128 * 1024,
                                         uid=account.pw_uid, mode=0o600, parents=False)
    document = updater.runtime_document("sessions.json")
    if not isinstance(document, dict) or not isinstance(document.get("sessions"), dict) or len(document["sessions"]) != 1:
        raise Failure("acceptance requires one established administrator session")
    return PrivateState(roots, (sha256(mfa), mfa_meta), sessions_meta, sha256(sessions), document["sessions"])


def assert_preserved(before, after):
    if before.roots != after.roots or before.mfa != after.mfa:
        raise Failure("update changed configuration, capability data or the MFA journal")
    # Startup intentionally refreshes the sessions envelope's written_at/MAC.
    # Existing session IDs, IPs, activity and expiry must survive unchanged.
    if before.sessions_metadata != after.sessions_metadata or before.sessions != after.sessions:
        raise Failure("update changed the established session records")


def assert_browser(browser, cookie):
    if browser is not None:
        browser.assert_authenticated()
        if browser.session() != cookie:
            raise Failure("update replaced the existing browser cookie")


def invalid_signature(raw):
    value = json.loads(raw)
    signature = bytearray(base64.b64decode(value["signature"], validate=True))
    if len(signature) != 64:
        raise Failure("fixture must contain a complete Ed25519 signature")
    signature[0] ^= 1
    value["signature"] = base64.b64encode(signature).decode("ascii")
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n").encode()


def exercise_update(fixture_dir, browser=None, *, disposable_vm=False, progress=None):
    """Use the already-authenticated core Browser; never create another login.

    Browser contract: assert_authenticated() and session(). Without a Browser,
    the CLI checks private persisted records but cannot claim live login survival.
    """
    if disposable_vm is not True or os.geteuid() != 0:
        raise Failure("update acceptance requires an explicitly disposable root VM")
    emit = progress or (lambda name: print(json.dumps({"update_acceptance_phase": name}), flush=True))
    updater, updater_hash = load_installed_updater()
    transport = FixtureTransport(fixture_dir)
    if updater.installed_version() != ORIGINAL_VERSION:
        raise Failure("update acceptance requires the agreed original release")
    for path in (updater.PREVIOUS_BINARY, updater.STAGED_BINARY, updater.SIGNED_MANIFEST):
        if os.path.lexists(path):
            raise Failure("acceptance will not replace a prior update or rollback artifact")
    if updater.read_status().get("state") != "idle":
        raise Failure("acceptance requires unused updater state")
    payload = updater.manifest_payload(transport.manifest, "test")
    if (payload["version"] != TARGET_VERSION or payload["binary_url"] != BINARY_URL
            or payload["sha256"] != sha256(transport.binary)):
        raise Failure("signed fixture does not match the agreed target bytes")
    updater.guard_runtime_compatibility(updater.CURRENT_BINARY, ORIGINAL_VERSION)
    cookie = browser.session() if browser is not None else None
    if browser is not None and (getattr(browser, "origin", None) != updater.panel_health_url().removesuffix("/healthz")
                                or not isinstance(cookie, str) or len(cookie) != 43):
        raise Failure("Browser must represent the installed panel and its existing session")
    assert_browser(browser, cookie)
    original_hash = binary_image(updater, updater.CURRENT_BINARY)
    original_state = capture_state(updater)
    original_pids = unit_snapshot()
    secure_health(updater, ORIGINAL_VERSION)
    checks = {}
    previous_download = updater.download
    updater.download = transport
    step = "preflight"
    applied = False
    try:
        step = "real updater lock"
        emit(step)
        lock_path = updater.STATE_DIR / "update.lock"
        updater.protected_ancestors(lock_path)
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
                raise Failure("update lock metadata is unsafe")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            expect_rejection(updater, ["check", "test"], "Другое обновление уже выполняется")
        finally:
            os.close(fd)
        if transport.calls or updater.read_status().get("state") != "idle":
            raise Failure("blocked update entered the staging path")
        checks["exclusive_lock"] = "competing main invocation blocked before download"

        step = "real signature rejection"
        emit(step)
        signed = transport.manifest
        try:
            transport.manifest = invalid_signature(signed)
            expect_rejection(updater, ["check", "test"], "Проверка цифровой подписи релиза не прошла")
        finally:
            transport.manifest = signed
        if BINARY_URL in transport.calls or os.path.lexists(updater.STAGED_BINARY):
            raise Failure("invalid signature reached binary staging")
        assert_preserved(original_state, capture_state(updater))
        checks["signature_rejection"] = "installed OpenSSL verifier rejected a changed signature"

        step = "signed stage"
        emit(step)
        invoke(updater, ["check", "test"])
        if updater.read_status().get("state") != "ready" or binary_image(updater, updater.STAGED_BINARY) != payload["sha256"]:
            raise Failure("signed fixture was not staged exactly")
        if updater.binary_version(updater.STAGED_BINARY) != TARGET_VERSION:
            raise Failure("staged binary reports an unexpected version")
        if updater.protected_bytes(updater.SIGNED_MANIFEST, 16000, private=True) != signed:
            raise Failure("staging changed the signed envelope")
        checks["signed_stage"] = "real signature, binary digest, version and runtime compatibility accepted"

        step = "staged binary revalidation"
        emit(step)
        changed = transport.binary[:-1] + bytes([transport.binary[-1] ^ 1])
        updater.atomic_bytes(updater.STAGED_BINARY, changed, mode=0o700)
        expect_rejection(updater, ["apply"], "Проверка файла обновления перед установкой не прошла")
        if (binary_image(updater, updater.CURRENT_BINARY) != original_hash
                or os.path.lexists(updater.PREVIOUS_BINARY) or unit_snapshot() != original_pids):
            raise Failure("rejected staged bytes changed the installed release or services")
        assert_preserved(original_state, capture_state(updater))
        checks["apply_revalidation"] = "changed staged bytes rejected before replacement or restart"
        invoke(updater, ["check", "test"])

        step = "real apply"
        emit(step)
        before = capture_state(updater)
        invoke(updater, ["apply"])
        applied = True
        if (updater.read_status().get("state") != "installed" or updater.installed_version() != TARGET_VERSION
                or binary_image(updater, updater.CURRENT_BINARY) != payload["sha256"]
                or binary_image(updater, updater.PREVIOUS_BINARY) != original_hash):
            raise Failure("apply did not install the signed release and retain the original")
        if any(pid == original_pids[name] for name, pid in unit_snapshot().items()):
            raise Failure("apply did not restart both real systemd services")
        secure_health(updater, TARGET_VERSION)
        assert_preserved(before, capture_state(updater))
        assert_browser(browser, cookie)
        checks["apply"] = "signed target installed; both services restarted; trusted HTTPS healthy"
        checks["state_after_apply"] = "configuration, MFA and established session records preserved"
        checks["session_after_apply"] = "same live authenticated cookie" if browser is not None else "not run: no Browser supplied"


        step = "authenticated storage inventory without active LVM"
        emit(step)
        if browser is None:
            raise Failure("storage acceptance requires the established browser")
        types = subprocess.run(["/usr/bin/lsblk", "--noheadings", "--raw", "--output", "TYPE"],
                               env=ENV, capture_output=True, timeout=10, check=True).stdout.split()
        if b"disk" not in types or b"lvm" in types:
            raise Failure("expected a disposable guest disk without active logical volumes")
        status, location, page = browser.request("/manage?tab=storage")
        expected = (b'id="storage-page"', b'id="fs-heading"', b'<h3>/</h3>', b'id="drives-heading"',
                    b'<h3>/dev/vda', "Группы и тома LVM не обнаружены.".encode(), TARGET_VERSION.encode())
        if status != 200 or location or any(marker not in page for marker in expected) or b'role="alert"' in page:
            raise Failure("updated storage page does not show the root filesystem and disk without LVM")
        if any(marker in page for marker in (b'value="grow"', b'value="finish"')):
            raise Failure("unexpected LVM change offered on a guest without volumes")
        status, location, body = browser.request("/api/storage-status")
        if status != 200 or location or json.loads(body).get("state") != "idle":
            raise Failure("expected the updated storage agent to be idle")
        assert_browser(browser, cookie)
        checks["storage_without_lvm"] = "root filesystem and disk visible over authenticated HTTPS, no active LVM, agent idle"
        checks["lvm_tools_present"] = Path("/usr/sbin/vgs").is_file()

        step = "real rollback"
        emit(step)
        before = capture_state(updater)
        updated_pids = unit_snapshot()
        invoke(updater, ["rollback"])
        applied = False
        status = updater.read_status()
        if (status.get("state") != "rolled_back" or status.get("installed_version") != ORIGINAL_VERSION
                or status.get("previous_version") != TARGET_VERSION or updater.installed_version() != ORIGINAL_VERSION
                or binary_image(updater, updater.CURRENT_BINARY) != original_hash
                or binary_image(updater, updater.PREVIOUS_BINARY) != payload["sha256"]):
            raise Failure("rollback did not restore the exact original release")
        if any(pid == updated_pids[name] for name, pid in unit_snapshot().items()):
            raise Failure("rollback did not restart both real systemd services")
        secure_health(updater, ORIGINAL_VERSION)
        assert_preserved(before, capture_state(updater))
        assert_browser(browser, cookie)
        checks["rollback"] = "exact original binary restored; target retained as previous; both services healthy"
        checks["state_after_rollback"] = "configuration, MFA and established session records preserved"
        checks["session_after_rollback"] = "same live authenticated cookie" if browser is not None else "not run: no Browser supplied"
        return {"schema": 1, "status": "passed", "scope": "storage release signed update and explicit rollback",
                "original_version": ORIGINAL_VERSION, "target_version": TARGET_VERSION,
                "original_sha256": original_hash, "target_sha256": payload["sha256"], "updater_sha256": updater_hash,
                "live_session_verified": browser is not None, "checks": checks,
                "limitations": ["No production feed changed", "Not a schema downgrade or power-loss durability test"]}
    except Exception as exc:
        cleanup = "not needed"
        if applied:
            try:
                invoke(updater, ["rollback"])
                cleanup = "guarded rollback completed"
            except Exception:
                cleanup = "guarded rollback failed; preserve disposable guest diagnostics"
        # Never include config, cookies, state records, subprocess output, raw
        # updater exceptions or the downloaded signed document in a report.
        detail = str(exc) if isinstance(exc, Failure) else type(exc).__name__
        raise Failure("update acceptance failed during " + step + "; " + detail + "; " + cleanup) from None
    finally:
        updater.download = previous_download


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--disposable-vm", action="store_true", required=True)
    parser.add_argument("--fixture-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        report = exercise_update(args.fixture_dir, disposable_vm=args.disposable_vm)
        code = 0
    except Exception as exc:
        report = {"schema": 1, "status": "failed", "error": str(exc) if isinstance(exc, Failure) else type(exc).__name__,
                  "live_session_verified": False}
        code = 1
    protected_parents(args.output)
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "w") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    print(json.dumps(report, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
