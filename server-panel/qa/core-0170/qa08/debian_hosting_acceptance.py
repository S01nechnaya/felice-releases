#!/usr/bin/python3
"""Verify hosting installed by the real signed HTTP module lifecycle in a disposable VM.

This library never performs a fresh installation. It uses actual systemd,
procfs, Unix HTTP->FastCGI, PHP CLI, nft inspection and completed --resume.
No passwords, session cookies, config values or command output are printed.
The parent harness must keep the module archive/signature pinned and must pass
its existing authenticated Browser. This is not a site-migration acceptance.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import selectors
import signal
import socket
import stat
import subprocess
import time

PROVIDER_VERSION = "0.1.0-debian13"
RECEIPT = Path("/var/lib/felice-root/providers/hosting/v1/receipt.json")
MODULE_ROOT = Path("/var/lib/felice-root/modules/v1")
CONFIG = Path("/etc/felice-panel/config.json")
POLICY = Path("/etc/felice-panel/capabilities.json")
CERT = Path("/etc/felice-panel/tls/cert.pem")
MFA_STATE = Path("/var/lib/felice-panel/runtime/mfa-state.json")
HOSTING_CONFIG = Path("/etc/felice-hosting")
HOSTING_RUNTIME = Path("/run/felice-hosting")
UNIT_DIR = Path("/etc/systemd/system")
PROC = Path("/proc")
UNITS = ("felice-nginx.service", "felice-php.service")
VENDOR_UNITS = ("nginx.service", "php8.4-fpm.service")
CORE_UNITS = ("felice-panel.service", "felice-agent.service")
ACCOUNTS = ("felice-web", "felice-php")
STEPS = ["isolation", "packages", "identity", "configuration", "service", "verify"]
INI_NAMES = ("10-opcache", "10-mysqlnd", "10-pdo") + tuple("20-" + name for name in
    ("bcmath", "ctype", "curl", "dom", "exif", "fileinfo", "gd", "iconv", "intl", "mbstring",
     "mysqli", "pdo_mysql", "phar", "posix", "simplexml", "tokenizer", "xml", "xmlreader", "xmlwriter", "zip"))
REQUIRED_EXTENSIONS = {name.split("-", 1)[1] if name != "10-opcache" else "zend opcache" for name in INI_NAMES}
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
MAX_OUTPUT = 128 * 1024
DEADLINE = None

class Failure(Exception):
    pass


def require(condition, message):
    if not condition:
        raise Failure(message)


def trusted_parents(path, owners=(0,)):
    for parent in reversed(path.parents):
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid in owners and not info.st_mode & 0o022,
                "untrusted filesystem ancestor")


def read_file(path, maximum=65536, owners=(0,), modes=None):
    trusted_parents(path, owners)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid in owners
                and not info.st_mode & 0o022 and info.st_size <= maximum, "untrusted or oversized input file")
        if modes is not None:
            require(stat.S_IMODE(info.st_mode) in modes, "unexpected private input mode")
        raw = stream.read(maximum + 1)
    require(len(raw) <= maximum, "input grew past its bound")
    return raw


def unique_json(raw):
    def pairs(items):
        output = {}
        for key, value in items:
            require(key not in output, "duplicate JSON key")
            output[key] = value
        return output

    value = json.loads(raw, object_pairs_hook=pairs)
    require(isinstance(value, dict), "expected JSON object")
    return value


def run(argv, *, timeout=30, stdin=None, codes=(0,), cleanup=False):
    """Direct fixed argv, bounded private output and process group cleanup."""
    remaining = DEADLINE - time.monotonic() if DEADLINE is not None and not cleanup else timeout
    timeout = min(timeout, remaining)
    require(timeout > 0, "acceptance exceeded its total time budget")
    require(stdin is None or len(stdin) <= 4096, "command input exceeds its fixed bound")
    child = None
    selector = selectors.DefaultSelector()
    raw = bytearray()
    try:
        child = subprocess.Popen(argv, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=ENV,
                                 start_new_session=True, close_fds=True)
        if stdin is not None:
            child.stdin.write(stdin)
            child.stdin.close()
        os.set_blocking(child.stdout.fileno(), False)
        selector.register(child.stdout, selectors.EVENT_READ)
        end = time.monotonic() + timeout
        while selector.get_map():
            require(time.monotonic() < end, "acceptance command timed out")
            for key, _ in selector.select(min(0.25, max(0, end - time.monotonic()))):
                chunk = os.read(key.fd, 65536)
                if not chunk:
                    selector.unregister(key.fileobj)
                    break
                raw.extend(chunk)
                require(len(raw) <= MAX_OUTPUT, "acceptance command output exceeded its bound")
        try:
            code = child.wait(timeout=max(0.001, end - time.monotonic()))
        except subprocess.TimeoutExpired:
            raise Failure("acceptance command timed out") from None
        require(code in codes, "acceptance command failed with exit " + str(code))
        return code, bytes(raw)
    finally:
        selector.close()
        if child is not None:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                raise Failure("acceptance child could not be reaped") from None
            if child.stdin is not None and not child.stdin.closed:
                child.stdin.close()
            child.stdout.close()


def file_snapshot(path, owners=(0,), maximum=65536):
    if not os.path.lexists(path):
        return None
    raw = read_file(path, maximum=maximum, owners=owners)
    info = path.lstat()
    return (info.st_ino, info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode), info.st_size,
            info.st_mtime_ns, hashlib.sha256(raw).digest())


def properties(unit):
    require(unit in (*UNITS, *VENDOR_UNITS, *CORE_UNITS), "unapproved acceptance unit")
    _, raw = run(["/usr/bin/systemctl", "show", "--no-pager",
                  "--property=LoadState,ActiveState,User,Group,MainPID,FragmentPath,DropInPaths,SupplementaryGroups,ControlGroup,ExecMainStartTimestampMonotonic,ActiveEnterTimestampMonotonic", unit], codes=(0, 1))
    values = {}
    for line in raw.decode("utf-8").splitlines():
        key, separator, value = line.partition("=")
        require(separator and re.fullmatch(r"[A-Za-z]+", key) and key not in values, "invalid systemd status")
        values[key] = value
    require(values.get("LoadState") in ("loaded", "not-found", "masked", "error"), "unknown systemd load state")
    return values


def private_directory(path, *, mode=None, uid=0, gid=None):
    trusted_parents(path)
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == uid and not info.st_mode & 0o022,
            "untrusted hosting directory")
    if mode is not None:
        require(stat.S_IMODE(info.st_mode) == mode, "unexpected directory mode")
    if gid is not None:
        require(info.st_gid == gid, "unexpected directory group")


def installed_source():
    private_directory(RECEIPT.parent, mode=0o700)
    raw = read_file(RECEIPT, modes=(0o600,))
    value = unique_json(raw)
    require(value.get("schema") == 1 and value.get("provider") == "hosting"
            and value.get("version") == PROVIDER_VERSION and value.get("platform") == "debian:13"
            and value.get("architecture") == "amd64" and value.get("status") == "installed"
            and value.get("phase") == "complete" and value.get("completed") == STEPS,
            "hosting is not a completed Debian installation")
    require(isinstance(value.get("identities"), dict) and set(value["identities"]) == set(ACCOUNTS),
            "hosting identities are missing")
    for name in ACCOUNTS:
        identity = value["identities"][name]
        require(isinstance(identity, dict) and set(identity) == {"uid", "gid"}
                and all(type(v) is int and 0 < v < 1000 for v in identity.values()), "invalid hosting identity")
        account = pwd.getpwnam(name)
        require(account.pw_uid == identity["uid"] and account.pw_gid == identity["gid"]
                and account.pw_shell == "/usr/sbin/nologin"
                and set(os.getgrouplist(name, account.pw_gid)) == {account.pw_gid}, "hosting account differs from receipt")
    require(value.get("masks") == {name: "published" for name in VENDOR_UNITS}, "hosting masks are not published")
    package = value.get("package_sha256")
    source_hash = value.get("source_sha256")
    job_id = value.get("job_id")
    require(isinstance(package, str) and re.fullmatch(r"[a-f0-9]{64}", package)
            and isinstance(source_hash, str) and re.fullmatch(r"[a-f0-9]{64}", source_hash)
            and isinstance(job_id, str) and re.fullmatch(r"[a-f0-9]{32}", job_id),
            "hosting receipt is not linked to the signed module job")
    path = MODULE_ROOT / "packages" / package / "payload/install.py"
    source = read_file(path, maximum=1024 * 1024, modes=(0o600,))
    require(hashlib.sha256(source).hexdigest() == source_hash, "installed module script hash differs from receipt")
    return value, path, source_hash


def vendor_masks():
    for unit in VENDOR_UNITS:
        path = UNIT_DIR / unit
        trusted_parents(path)
        info = path.lstat()
        require(stat.S_ISLNK(info.st_mode) and info.st_uid == 0 and info.st_gid == 0
                and info.st_nlink == 1 and os.readlink(path) == "/dev/null", "vendor service is not protected by an owned mask")
        state = properties(unit)
        require(state.get("LoadState") == "masked" and state.get("ActiveState") in ("inactive", "failed")
                and state.get("MainPID", "0") == "0" and not state.get("DropInPaths"), "vendor service is active or overridden")
        require(state.get("ExecMainStartTimestampMonotonic") == "0"
                and state.get("ActiveEnterTimestampMonotonic") == "0", "vendor service has a recorded start on this fresh VM")


def proc_status(pid):
    require(type(pid) is int and 1 < pid < 2**31, "invalid process identity")
    try:
        with (PROC / str(pid) / "status").open("rb") as handle:
            raw = handle.read(16385)
        with (PROC / str(pid) / "cgroup").open("rb") as handle:
            groups = handle.read(16385)
    except FileNotFoundError:
        return None  # A non-master worker can exit between scan and read.
    require(len(raw) <= 16384 and len(groups) <= 16384, "oversized proc status")
    uid = re.search(rb"^Uid:\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*$", raw, re.MULTILINE)
    gid = re.search(rb"^Gid:\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*$", raw, re.MULTILINE)
    supplemental = re.search(rb"^Groups:[ \t]*([0-9 \t]*)$", raw, re.MULTILINE)
    require(uid is not None and gid is not None and supplemental is not None, "proc status lacks credentials")
    lines = groups.decode("ascii").splitlines()
    require(len(lines) == 1 and lines[0].startswith("0::/system.slice/"), "expected unified service cgroup")
    return tuple(map(int, uid.groups())), tuple(map(int, gid.groups())), set(map(int, supplemental[1].split())), lines[0][3:]


def service_pids():
    result = {}
    for unit in UNITS:
        state = properties(unit)
        require(state.get("LoadState") == "loaded" and state.get("ActiveState") == "active"
                and state.get("User") == "root" and state.get("Group") == "felice-web"
                and state.get("FragmentPath") == str(UNIT_DIR / unit)
                and not state.get("DropInPaths") and not state.get("SupplementaryGroups")
                and state.get("ControlGroup") == "/system.slice/" + unit, "hosting service is inactive or overridden")
        pid = state.get("MainPID", "")
        require(pid.isdecimal() and 1 < int(pid) < 2**31, "hosting service has no main process")
        result[unit] = int(pid)
    return result


def core_pids():
    result = {}
    for unit in CORE_UNITS:
        state = properties(unit)
        require(state.get("LoadState") == "loaded" and state.get("ActiveState") == "active", "core unit is unavailable")
        value = state.get("MainPID", "")
        require(value.isdecimal() and int(value) > 1, "core unit has no process")
        result[unit] = int(value)
    return result


def worker_identities(receipt, masters):
    web = receipt["identities"]["felice-web"]
    php = receipt["identities"]["felice-php"]
    children = {unit: set() for unit in UNITS}
    all_pids = {unit: {pid} for unit, pid in masters.items()}
    for unit, pid in masters.items():
        credentials = proc_status(pid)
        require(credentials is not None and credentials[0] == (0,) * 4 and credentials[1] == (web["gid"],) * 4
                and credentials[3] == "/system.slice/" + unit, "hosting master has unexpected credentials")
    for index, entry in enumerate(PROC.iterdir()):
        require(index <= 32768, "too many processes for bounded hosting inspection")
        if not entry.name.isdecimal():
            continue
        try:
            executable = Path(os.readlink(entry / "exe").removesuffix(" (deleted)")).name
        except FileNotFoundError:
            continue
        if executable != "nginx" and not re.fullmatch(r"php-fpm[0-9.]*", executable):
            continue
        pid = int(entry.name)
        info = proc_status(pid)
        if info is None:
            continue
        unit = UNITS[0] if executable == "nginx" else UNITS[1]
        require(executable in ("nginx", "php-fpm8.4") and info[3] == "/system.slice/" + unit,
                "foreign web process is running")
        all_pids[unit].add(pid)
        if pid == masters[unit]:
            continue
        expected = web if unit == UNITS[0] else php
        require(info[0] == (expected["uid"],) * 4 and info[1] == (expected["gid"],) * 4
                and info[2] == {expected["gid"]}, "hosting worker has unexpected credentials or supplementary groups")
        children[unit].add(pid)
    require(all(children.values()), "real nginx and PHP health workers were not observed")
    return all_pids


def no_public_listener(owned):
    _, raw = run(["/usr/bin/ss", "-H", "-ltnp"])
    pids = set().union(*owned.values())
    for line in raw.decode("utf-8").splitlines():
        fields = line.split()
        require(len(fields) >= 5 and fields[0] == "LISTEN", "unrecognized listener record")
        host, separator, port = fields[3].rpartition(":")
        require(separator and port.isdecimal(), "unrecognized listener address")
        listeners = set(map(int, re.findall(r"\bpid=([0-9]+)", " ".join(fields[5:]))))
        require(port not in ("80", "443") and not listeners & pids, "hosting unexpectedly opened a TCP listener")


def unix_health(receipt):
    web = receipt["identities"]["felice-web"]
    private_directory(HOSTING_RUNTIME)
    for subdir in ("nginx", "php"):
        private_directory(HOSTING_RUNTIME / subdir, mode=0o750, gid=web["gid"])
    for subdir, owner in (("nginx", 0), ("php", web["uid"])):
        path = HOSTING_RUNTIME / subdir / "health.sock"
        info = path.lstat()
        require(stat.S_ISSOCK(info.st_mode) and info.st_uid == owner and info.st_gid == web["gid"], "invalid private health socket")
        if subdir == "php":
            require(stat.S_IMODE(info.st_mode) == 0o660, "invalid PHP socket mode")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(4)
        connection.connect(str(HOSTING_RUNTIME / "nginx/health.sock"))
        connection.sendall(b"GET /health HTTP/1.0\r\nHost: localhost\r\nConnection: close\r\n\r\n")
        raw = bytearray()
        while True:
            part = connection.recv(4096)
            if not part:
                break
            raw.extend(part)
            require(len(raw) <= 16384, "health response too large")
    header, separator, body = bytes(raw).partition(b"\r\n\r\n")
    require(separator and header.split(b"\r\n", 1)[0] in (b"HTTP/1.0 200 OK", b"HTTP/1.1 200 OK"), "private HTTP health failed")
    value = unique_json(body)
    require(value.get("schema") == 1 and value.get("provider") == "hosting" and value.get("sapi") == "fpm-fcgi"
            and type(value.get("uid")) is int and value["uid"] == receipt["identities"]["felice-php"]["uid"],
            "health did not execute in the dedicated PHP pool")
    version = value.get("version")
    require(isinstance(version, str) and re.fullmatch(r"8\.4\.[0-9]+[A-Za-z0-9.+:~\-]*", version), "expected PHP 8.4")
    extensions = value.get("extensions")
    require(isinstance(extensions, list) and len(extensions) <= 100 and all(isinstance(item, str) for item in extensions)
            and REQUIRED_EXTENSIONS <= {item.lower() for item in extensions}, "PHP extensions are missing")
    expected_scan = {str(HOSTING_CONFIG / "php.d" / (name + ".ini")) for name in INI_NAMES}
    require(value.get("ini") == str(HOSTING_CONFIG / "php.ini") and isinstance(value.get("scan"), str)
            and {item.strip() for item in value["scan"].split(",") if item.strip()} == expected_scan, "PHP loaded unexpected INI files")
    return version


def healthy(receipt):
    vendor_masks()
    pids = service_pids()
    version = unix_health(receipt)
    # The HTTP request has caused the ondemand health pool to spawn. Check all
    # actual workers now; the installer itself only checks main PID credentials.
    owned = worker_identities(receipt, pids)
    no_public_listener(owned)
    return pids, version


def wait_healthy(receipt):
    deadline = min(DEADLINE or time.monotonic() + 60, time.monotonic() + 60)
    while True:
        try:
            return healthy(receipt)
        except (Failure, OSError):
            require(time.monotonic() < deadline, "hosting did not become healthy before the deadline")
            time.sleep(0.5)


def nft_structure():
    _, raw = run(["/usr/sbin/nft", "-j", "list", "ruleset"])
    value = unique_json(raw)
    require(isinstance(value.get("nftables"), list), "firewall ruleset is unavailable")
    def stable(item):
        if isinstance(item, dict):
            output = {}
            for key, value in item.items():
                if key == "handle":
                    continue
                if key == "counter" and isinstance(value, dict):
                    value = {name: cell for name, cell in value.items() if name not in ("packets", "bytes")}
                output[key] = stable(value)
            return output
        if isinstance(item, list):
            return [stable(value) for value in item]
        return item
    entries = [stable(item) for item in value["nftables"] if isinstance(item, dict) and "metainfo" not in item]
    return hashlib.sha256(json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()).digest()


def core_snapshot(panel_uid):
    return {"config": file_snapshot(CONFIG), "policy": file_snapshot(POLICY),
            "certificate": file_snapshot(CERT), "mfa": file_snapshot(MFA_STATE, owners=(0, panel_uid))}


def hosting_snapshot():
    result = {str(RECEIPT): file_snapshot(RECEIPT)}
    for path in (HOSTING_CONFIG / "nginx.conf", HOSTING_CONFIG / "php-fpm.conf", HOSTING_CONFIG / "php.ini",
                 HOSTING_CONFIG / "health-pool.conf", HOSTING_CONFIG / "health.php", HOSTING_CONFIG / "fastcgi_params",
                 HOSTING_CONFIG / "mime.types", UNIT_DIR / UNITS[0], UNIT_DIR / UNITS[1]):
        result[str(path)] = file_snapshot(path)
    for name in INI_NAMES:
        path = HOSTING_CONFIG / "php.d" / (name + ".ini")
        result[str(path)] = file_snapshot(path)
    require(all(value is not None for value in result.values()), "an immutable hosting file is missing")
    return result


def assert_browser(browser, cookie):
    browser.assert_authenticated()
    require(browser.session() == cookie, "core session cookie changed during hosting operations")
    status, _, body = browser.request("/api/telemetry")
    value = unique_json(body)
    require(status == 200 and isinstance(value.get("points"), list)
            and type(value.get("interval_ms")) is int and value["interval_ms"] > 0,
            "authenticated core telemetry is unavailable")


def completed_resume(path):
    code, raw = run(["/usr/bin/python3", "-I", "-B", str(path), "--resume", "--apply"], timeout=120, codes=(0, 2))
    report = unique_json(raw)
    require(code == 0 and report.get("schema") == 1 and report.get("status") == "installed", "completed hosting resume failed")


def verify_hosting(browser, *, disposable_vm=False, progress=None):
    """The caller must explicitly opt in and supply the existing secure Browser.

    This is a gate for the already installed signed provider. Fresh apply,
    capability registration and app/site creation are forbidden here.
    """
    global DEADLINE
    require(disposable_vm is True and os.geteuid() == 0, "hosting acceptance requires explicit disposable root VM opt-in")
    require(browser is not None and callable(getattr(browser, "assert_authenticated", None))
            and callable(getattr(browser, "session", None)) and callable(getattr(browser, "request", None)),
            "hosting gate requires the existing authenticated Browser")
    previous_deadline = DEADLINE
    DEADLINE = time.monotonic() + 360
    stopped = False
    current_phase = "baseline"
    emit = progress or (lambda value: None)
    try:
        config = unique_json(read_file(CONFIG))
        listen = config.get("listen")
        require(isinstance(listen, str) and re.fullmatch(r"[0-9.]+:[0-9]+", listen), "unexpected core listener")
        host, port = listen.rsplit(":", 1)
        address = ipaddress.IPv4Address(host)
        require(address.is_private and not address.is_unspecified and not address.is_loopback and 1 <= int(port) <= 65535
                and getattr(browser, "origin", None) == "https://" + listen, "Browser origin differs from the private core")
        cookie = browser.session()
        require(isinstance(cookie, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", cookie), "expected one secure session cookie")
        assert_browser(browser, cookie)
        panel_uid = pwd.getpwnam("felice-panel").pw_uid
        receipt, installer, source_hash = installed_source()
        private_directory(HOSTING_CONFIG / "sites.d", mode=0o700)
        private_directory(HOSTING_CONFIG / "pools.d", mode=0o700)
        require(not any((HOSTING_CONFIG / "sites.d").iterdir()) and not any((HOSTING_CONFIG / "pools.d").iterdir()),
                "baseline hosting gate must precede site creation")
        core_before = core_snapshot(panel_uid)
        immutable_before = hosting_snapshot()
        core_processes = core_pids()
        firewall_before = nft_structure()
        emit("hosting:baseline")
        initial, version = wait_healthy(receipt)

        current_phase = "resume"
        emit("hosting:completed-resume")
        completed_resume(installer)
        resumed, resumed_version = healthy(receipt)
        require(resumed == initial and resumed_version == version, "completed resume restarted hosting or changed PHP")
        require(hosting_snapshot() == immutable_before, "completed resume changed immutable hosting files")
        assert_browser(browser, cookie)

        current_phase = "restart"
        emit("hosting:restart")
        run(["/usr/bin/systemctl", "restart", UNITS[1], UNITS[0]], timeout=90)
        restarted, restarted_version = wait_healthy(receipt)
        require(all(restarted[unit] != initial[unit] for unit in UNITS) and restarted_version == version,
                "hosting restart did not replace both master processes")
        require(core_pids() == core_processes, "hosting restart changed a core process")
        assert_browser(browser, cookie)

        current_phase = "stopped"
        emit("hosting:stop-isolation")
        stopped = True
        run(["/usr/bin/systemctl", "stop", *UNITS], timeout=90)
        for unit in UNITS:
            require(properties(unit).get("ActiveState") == "inactive", "hosting service did not stop")
        vendor_masks()
        require(core_pids() == core_processes, "stopping hosting stopped or restarted the core")
        assert_browser(browser, cookie)
        require(core_snapshot(panel_uid) == core_before and nft_structure() == firewall_before,
                "stopping hosting changed core credentials or firewall structure")

        current_phase = "restored"
        emit("hosting:restore")
        run(["/usr/bin/systemctl", "start", UNITS[1], UNITS[0]], timeout=90)
        restored, restored_version = wait_healthy(receipt)
        stopped = False
        require(restored_version == version, "PHP version changed after service restoration")
        assert_browser(browser, cookie)
        require(core_pids() == core_processes and core_snapshot(panel_uid) == core_before,
                "hosting operations changed core processes or private configuration")
        require(hosting_snapshot() == immutable_before and nft_structure() == firewall_before,
                "hosting operations changed immutable configuration or firewall structure")
        emit("hosting:verified")
        return {"schema": 1, "status": "passed", "module_id": "hosting", "module_version": PROVIDER_VERSION,
                "provider_source_sha256": source_hash, "php_version": version, "signed_install_performed_by_parent": True,
                "vendor_masks_preserved": True, "unix_php_health_verified": True, "real_worker_credentials_verified": True,
                "no_tcp_before_sites": True, "completed_resume_preserved_files_and_pids": True,
                "restart_verified": True, "stop_isolation_verified": True, "core_session_preserved": True,
                "telemetry_during_stop_verified": True,
                "core_mfa_and_configuration_preserved": True, "firewall_structure_preserved": True,
                "site_lifecycle_verified": False, "reboot_verified": False, "power_loss_verified": False}
    except Failure:
        raise
    except Exception:
        raise Failure("hosting acceptance failed during " + current_phase) from None
    finally:
        if stopped:
            try:
                run(["/usr/bin/systemctl", "start", UNITS[1], UNITS[0]], timeout=90, cleanup=True)
            except Exception:
                pass  # The failed gate is never converted to success.
        DEADLINE = previous_deadline
