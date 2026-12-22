#!/usr/bin/python3
"""Real CLI acceptance, ONLY inside a disposable Debian 13 VM with FELICE core.

Installs the pinned MariaDB provider, restarts/stops its owned service, verifies
core HTTPS independence and data-preserving completed resume. No publication,
module signature/registry mutation, Go capability enablement or database drop.
Only allowlisted status JSON leaves the guest; command/SQL/config bytes do not.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import selectors
import signal
import stat
import subprocess
import sys
import time
import ssl
import uuid


EXPECTED_PROVIDER_SHA256 = "2e1a9f8382f5f915b28bbf860834d8293b39eef1f9c2aa3afd007e2fd2e4e368"
PROVIDER_VERSION = "0.1.0-debian13"
SQL_VERSION = re.compile(r"11\.8\.[0-9]+[A-Za-z0-9.+:~\-]{0,100}(?: from Debian(?:-log)?)?\Z")
UNIT, ACCOUNT = "felice-mariadb.service", "felice-mariadb"
RECEIPT = Path("/var/lib/felice-root/providers/mariadb/v1/receipt.json")
DATA = Path("/var/lib/felice-mariadb/data")
RUNTIME = Path("/run/felice-mariadb")
SOCKET = RUNTIME / "mariadb.sock"
CONFIG = Path("/etc/felice-panel/config.json")
POLICY = Path("/etc/felice-panel/capabilities.json")
CERT = Path("/etc/felice-panel/tls/cert.pem")
MFA_STATE = Path("/var/lib/felice-panel/runtime/mfa-state.json")
STEPS = ["packages", "identity", "configuration", "database", "service", "verify"]
QA_ROOT = Path("/root/felice-qa")
OUTPUT_ROOT = Path("/root/qa")
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
MAX_OUTPUT = 128 * 1024
DEADLINE = None
PROVIDER_CODES = {"unsupported_host", "unsafe_path", "state_invalid", "already_exists", "resume_required",
                  "resume_missing", "busy", "disk_space", "command_failed", "command_timeout", "command_output",
                  "command_missing", "package_state", "package_plan", "apt_policy", "service_conflict", "port_conflict",
                  "identity_conflict", "config_changed", "bootstrap_uncertain", "database_health", "request_invalid",
                  "interrupted", "internal_error"}


class Failure(Exception):
    pass


def diagnostic_sql_version(value):
    # Only the version cell of the fixed SELECT is eligible. Keep a small ASCII
    # display alphabet and bound; never emit adjacent SQL/config/error output.
    if len(value) <= 128 and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9][A-Za-z0-9.+:~ \-]*", value):
        return value
    return "unexpected"


def phase(name):
    print(json.dumps({"mariadb_acceptance_phase": name}, ensure_ascii=False), flush=True)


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
    require(stdin is None or len(stdin) <= 4096, "SQL input exceeds its fixed bound")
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


def properties(unit):
    _, raw = run(["/usr/bin/systemctl", "show", "--no-pager",
                  "--property=LoadState,ActiveState,User,Group,MainPID,FragmentPath,DropInPaths", unit], codes=(0, 1))
    values = {}
    for line in raw.decode("utf-8").splitlines():
        key, separator, value = line.partition("=")
        require(separator and key not in values, "invalid systemd status")
        values[key] = value
    require(values.get("LoadState") in ("loaded", "not-found", "masked", "error"), "unknown systemd load state")
    return values


def provider_call(installer, *arguments, timeout=120):
    code, raw = run(["/usr/bin/python3", "-I", "-B", str(installer), *arguments], timeout=timeout, codes=(0, 2))
    value = unique_json(raw)
    if code != 0:
        # Never echo arbitrary report fields/command output; the private receipt
        # identifies the phase for an operator inside the disposable VM.
        safe_code = "unclassified"
        blockers = value.get("blockers", [])
        if isinstance(blockers, list) and blockers and isinstance(blockers[0], dict) and blockers[0].get("code") in PROVIDER_CODES:
            safe_code = blockers[0]["code"]
        details = value.get("details", [])
        if isinstance(details, list):
            for item in details:
                if isinstance(item, str) and item.startswith("Код: ") and item[5:] in PROVIDER_CODES:
                    safe_code = item[5:]
        raise Failure("provider CLI returned a blocked or failed result: " + safe_code)
    return value


def file_snapshot(path, owners=(0,), maximum=65536):
    if not os.path.lexists(path):
        return None
    raw = read_file(path, maximum=maximum, owners=owners)
    info = path.lstat()
    return (info.st_ino, info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode), info.st_size,
            info.st_mtime_ns, hashlib.sha256(raw).digest())


def core_snapshot(panel_uid):
    return {"config": file_snapshot(CONFIG), "policy": file_snapshot(POLICY),
            "mfa": file_snapshot(MFA_STATE, owners=(0, panel_uid)), "tls": file_snapshot(CERT)}


def core_https(listen):
    host, separator, port = listen.rpartition(":")
    require(separator and port.isdecimal(), "invalid core listen setting")
    address = ipaddress.IPv4Address(host)
    require(address.is_private and not address.is_unspecified and 1 <= int(port) <= 65535, "core endpoint must be private")
    context = ssl.create_default_context(cafile=str(CERT))
    connection = http.client.HTTPSConnection(host, int(port), context=context, timeout=5)
    try:
        connection.request("GET", "/login", headers={"Host": listen})
        response = connection.getresponse()
        body = response.read(1024 * 1024 + 1)
        require(response.status == 200 and 0 < len(body) <= 1024 * 1024 and b"FELICE" in body,
                "core HTTPS login is unavailable")
        connection.request("GET", "/healthz", headers={"Host": listen})
        response = connection.getresponse()
        body = response.read(4097)
        require(response.status == 200 and len(body) <= 4096, "core HTTPS health is unavailable")
        value = unique_json(body)
        require(value.get("ok") is True and isinstance(value.get("version"), str), "core health did not confirm readiness")
        return {"login_http": 200, "health_http": 200, "tls_verified": True}
    finally:
        connection.close()


def read_receipt():
    raw = read_file(RECEIPT, modes=(0o600,))
    value = unique_json(raw)
    require(value.get("schema") == 1 and value.get("provider") == "mariadb"
            and value.get("version") == PROVIDER_VERSION and value.get("platform") == "debian:13"
            and value.get("architecture") == "amd64" and value.get("status") == "installed"
            and value.get("phase") == "complete" and value.get("completed") == STEPS
            and value.get("source_sha256") == EXPECTED_PROVIDER_SHA256,
            "provider receipt is not a completed pinned installation")
    require(isinstance(value.get("identity"), dict), "provider receipt has no service identity")
    return value, raw


def failure_diagnostics():
    """Fixed read-only probes; only selected booleans/enums/numbers escape.

    Failed installation output, SQL bytes, config contents and journal text
    never enter this report. Each subsection is independently bounded so a
    failed database bootstrap cannot hide the filesystem evidence behind it.
    """
    result = {}
    try:
        value = unique_json(read_file(RECEIPT, modes=(0o600,)))
        result["receipt"] = {
            "phase": value.get("phase") if value.get("phase") in (*STEPS, "complete") else "unknown",
            "status": value.get("status") if value.get("status") in ("installing", "installed", "failed", "interrupted") else "unknown",
            "error_code": value.get("error_code") if value.get("error_code") in PROVIDER_CODES else "unknown",
            "completed": [step for step in STEPS if isinstance(value.get("completed"), list) and step in value["completed"]],
        }
    except Exception:
        result["receipt"] = {"available": False}
    result["paths"] = {}
    for label, path in {"data": DATA, "mysql_directory": DATA / "mysql", "upgrade_marker": DATA / "mariadb_upgrade_info",
                        "legacy_upgrade_marker": DATA / "mysql_upgrade_info", "runtime": RUNTIME, "socket": SOCKET}.items():
        try:
            info = path.lstat()
            kind = "directory" if stat.S_ISDIR(info.st_mode) else "regular" if stat.S_ISREG(info.st_mode) else "socket" if stat.S_ISSOCK(info.st_mode) else "other"
            result["paths"][label] = {"exists": True, "kind": kind, "uid": info.st_uid, "gid": info.st_gid,
                                      "mode": format(stat.S_IMODE(info.st_mode), "04o"), "links": info.st_nlink}
        except Exception:
            result["paths"][label] = {"exists": False}
    try:
        account = pwd.getpwnam(ACCOUNT)
        result["account"] = {"uid": account.pw_uid, "gid": account.pw_gid,
                             "groups": sorted(os.getgrouplist(ACCOUNT, account.pw_gid))[:32]}
    except Exception:
        result["account"] = {"available": False}
    state, pid = {}, 0
    try:
        _, raw = run(["/usr/bin/systemctl", "show", "--no-pager", "--property=LoadState,ActiveState,User,Group,MainPID,FragmentPath,DropInPaths,SupplementaryGroups", UNIT], timeout=3, codes=(0, 1), cleanup=True)
        for line in raw.decode("utf-8", "replace").splitlines():
            key, separator, value = line.partition("=")
            if separator: state[key] = value
        candidate = state.get("MainPID", "")
        if candidate.isdecimal() and len(candidate) <= 10 and 1 < int(candidate) < 2**31: pid = int(candidate)
        result["service"] = {
            "load": state.get("LoadState") if state.get("LoadState") in ("loaded", "not-found", "masked", "error") else "unknown",
            "active": state.get("ActiveState") if state.get("ActiveState") in ("active", "inactive", "failed", "activating", "deactivating") else "unknown",
            "user_matches": state.get("User") == ACCOUNT, "group_matches": state.get("Group") == ACCOUNT,
            "fragment_matches": state.get("FragmentPath") == "/etc/systemd/system/" + UNIT,
            "dropins_present": bool(state.get("DropInPaths")), "supplementary_groups_present": bool(state.get("SupplementaryGroups")), "pid": pid,
        }
    except Exception:
        result["service"] = {"available": False}
    if pid:
        try:
            with Path("/proc", str(pid), "status").open("rb") as stream: raw = stream.read(16385)
            require(len(raw) <= 16384, "process metadata bound")
            result["process"] = {}
            for name in ("Uid", "Gid", "Groups"):
                match = re.search(rb"^" + name.encode() + rb":([\t 0-9]*)$", raw, re.M)
                if match is not None:
                    result["process"][name.lower()] = [int(x) for x in match.group(1).split()][:32]
        except Exception:
            result["process"] = {"available": False}
    try:
        _, raw = run(["/usr/bin/ss", "-H", "-ltnp", "sport = :3306"], timeout=3, cleanup=True)
        rows = raw.decode("utf-8", "replace").splitlines()
        result["listener"] = {"count": len(rows), "loopback_only": bool(rows) and all(len(row.split()) >= 5 and row.split()[3] == "127.0.0.1:3306" for row in rows),
                              "owned_pid_only": bool(pid) and bool(rows) and all(set(map(int, re.findall(r"\bpid=([0-9]{1,10})", row))) == {pid} for row in rows)}
    except Exception:
        result["listener"] = {"available": False}
    if state.get("ActiveState") == "active":
        try:
            query = ("SELECT VERSION(),@@port,@@bind_address,@@datadir,@@socket,@@local_infile,@@skip_networking,@@secure_file_priv;\n"
                     "SELECT COUNT(*) FROM mysql.user WHERE User IN ('','felice-mariadb') OR (User='root' AND Host<>'localhost');\n"
                     "SELECT plugin FROM mysql.user WHERE User='root' AND Host='localhost';\n"
                     "SELECT COUNT(*) FROM information_schema.PLUGINS WHERE PLUGIN_NAME='unix_socket' AND PLUGIN_STATUS='ACTIVE';\n"
                     "SELECT COUNT(*) FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='test';\nSELECT CURRENT_USER();\n").encode()
            code, raw = run(["/usr/bin/mariadb", "--no-defaults", "--protocol=socket", "--socket=" + str(SOCKET), "--user=root", "--batch", "--raw", "--skip-column-names", "--connect-timeout=2"], stdin=query, timeout=4, codes=(0,1), cleanup=True)
            result["sql"] = {"command_succeeded": code == 0}
            if code == 0:
                rows = raw.decode("utf-8", "replace").splitlines()
                result["sql"]["row_count"] = len(rows)
                cells = rows[0].split("\t") if rows else []
                if len(cells) == 8:
                    result["sql"].update({"version": diagnostic_sql_version(cells[0]),
                        "port_matches": cells[1] == "3306", "bind_matches": cells[2] == "127.0.0.1", "data_matches": cells[3] == str(DATA)+"/", "socket_matches": cells[4] == str(SOCKET),
                        "local_infile_off": cells[5] == "0", "networking_on": cells[6] == "0", "import_matches": cells[7] == "/var/lib/felice-mariadb/import/"})
                if len(rows) == 6:
                    result["sql"].update({"no_unexpected_accounts": rows[1] == "0", "root_plugin_socket": rows[2] == "unix_socket", "socket_plugin_active": rows[3] == "1", "no_test_database": rows[4] == "0", "current_user_root_local": rows[5] == "root@localhost"})
        except Exception:
            result["sql"] = {"available": False}
    return result


def daemon_health():
    value, _ = read_receipt()
    account = pwd.getpwnam(ACCOUNT)
    uid, gid = account.pw_uid, account.pw_gid
    require(0 < uid < 1000 and 0 < gid < 1000 and value["identity"] == {"uid": uid, "gid": gid},
            "unexpected MariaDB service identity")
    require(set(os.getgrouplist(ACCOUNT, gid)) == {gid}, "MariaDB account has extra groups")
    state = properties(UNIT)
    require(state.get("LoadState") == "loaded" and state.get("ActiveState") == "active"
            and state.get("User") == ACCOUNT and state.get("Group") == ACCOUNT
            and state.get("FragmentPath") == "/etc/systemd/system/" + UNIT and not state.get("DropInPaths"),
            "MariaDB unit does not match the owned service")
    pid = int(state.get("MainPID", "0"))
    require(1 < pid < 2**31, "MariaDB process is missing")
    with Path("/proc", str(pid), "status").open("rb") as stream:
        process = stream.read(16385)
    require(len(process) <= 16384, "process metadata exceeded its bound")
    for name, identifier in (("Uid", uid), ("Gid", gid)):
        match = re.search(rb"^" + name.encode() + rb":\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*$", process, re.M)
        require(match is not None and tuple(map(int, match.groups())) == (identifier,) * 4,
                "MariaDB process does not run with the recorded UID/GID")
    for path in (DATA, RUNTIME):
        info = path.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == uid and info.st_gid == gid
                and stat.S_IMODE(info.st_mode) == 0o700, "MariaDB data/runtime is not private")
    sock = SOCKET.lstat()
    require(stat.S_ISSOCK(sock.st_mode) and sock.st_uid == uid and sock.st_gid == gid,
            "MariaDB private Unix socket has unexpected ownership")
    _, output = run(["/usr/bin/ss", "-H", "-ltnp", "sport = :3306"])
    rows = output.decode().splitlines()
    require(len(rows) == 1 and len(rows[0].split()) >= 5 and rows[0].split()[3] == "127.0.0.1:3306"
            and set(map(int, re.findall(r"\bpid=([0-9]+)", rows[0]))) == {pid},
            "MariaDB TCP listener is not the owned loopback process")
    query = (
        "SELECT VERSION(),@@port,@@bind_address,@@datadir,@@socket,@@local_infile,@@secure_file_priv;\n"
        "SELECT COUNT(*) FROM mysql.user WHERE User IN ('','felice-mariadb') OR (User='root' AND Host<>'localhost');\n"
        "SELECT plugin FROM mysql.user WHERE User='root' AND Host='localhost';\n"
        "SELECT COUNT(*) FROM information_schema.PLUGINS WHERE PLUGIN_NAME='unix_socket' AND PLUGIN_STATUS='ACTIVE';\n"
        "SELECT COUNT(*) FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='test';\n"
        "SELECT CURRENT_USER();\n").encode()
    _, result = run(["/usr/bin/mariadb", "--no-defaults", "--protocol=socket", "--socket=" + str(SOCKET),
                     "--user=root", "--batch", "--raw", "--skip-column-names", "--connect-timeout=5"], stdin=query)
    rows = result.decode().splitlines()
    require(len(rows) == 6, "SQL health returned unexpected rows")
    fields = rows[0].split("\t")
    require(len(fields) == 7 and len(fields[0]) <= 120 and SQL_VERSION.fullmatch(fields[0])
            and fields[1:] == ["3306", "127.0.0.1", str(DATA) + "/", str(SOCKET), "0", "/var/lib/felice-mariadb/import/"]
            and rows[1:] == ["0", "unix_socket", "1", "0", "root@localhost"], "SQL health/authentication did not match")
    for default in ("mariadb.service", "mysql.service", "mysqld.service"):
        require(properties(default).get("ActiveState") in ("inactive", "failed"), "a default SQL service is active")
    return {"series": "11.8", "sql_version": fields[0], "service_uid": uid, "service_gid": gid,
            "loopback_only": True, "private_socket": True, "root_socket_auth": True}, pid


def reject_sqlite():
    inspected = 0
    pending = [Path("/var/lib/felice-mariadb"), Path("/var/lib/felice-root")]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                inspected += 1
                require(inspected <= 8192, "private data scan exceeded its entry bound")
                require(not entry.is_symlink(), "unexpected link in new provider/root state")
                if entry.is_dir(follow_symlinks=False):
                    pending.append(Path(entry.path))
                    continue
                require(entry.is_file(follow_symlinks=False), "unexpected special file in private data")
                require(not entry.name.lower().endswith((".sqlite", ".sqlite3", ".db")), "SQLite-named state file found")
                fd = os.open(entry.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                try:
                    require(os.read(fd, 16) != b"SQLite format 3\x00", "SQLite data header found")
                finally:
                    os.close(fd)
    return {"provider_and_root_state_inspected": True, "sqlite_files_found": False, "entries": inspected}


def service_cannot_read_panel():
    # Actual open as the MariaDB OS account; successful read never prints bytes.
    code = ("import sys\ntry:\n f=open('/etc/felice-panel/config.json','rb')\n f.read(1)\n f.close()\n"
            "except PermissionError:\n sys.exit(73)\nexcept Exception:\n sys.exit(74)\nsys.exit(0)\n")
    result, output = run(["/usr/sbin/runuser", "--user", ACCOUNT, "--", "/usr/bin/python3", "-I", "-c", code], codes=(0, 73, 74))
    require(result == 73 and not output, "MariaDB UID can read panel config or the permission probe failed")


def output_result(path, result):
    trusted_parents(path)
    if os.path.lexists(path):
        read_file(path, modes=(0o600,))
    temporary = path.parent / ("." + path.name + "." + uuid.uuid4().hex)
    fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write((json.dumps(result, indent=2, ensure_ascii=False) + "\n").encode())
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def main(argv=None):
    global DEADLINE
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--disposable-vm", action="store_true", required=True)
    parser.add_argument("--provider-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    DEADLINE = time.monotonic() + 3000
    os.umask(0o077)
    result = {"schema": "felice-debian-mariadb-cli-acceptance/v1", "status": "failed", "checks": {},
              "scope": "pinned provider CLI only; signed module manager and Go readiness admission are not exercised",
              "provider_sha256": EXPECTED_PROVIDER_SHA256}
    stopped = False
    output_safe = False
    try:
        require(args.disposable_vm and os.geteuid() == 0 and Path("/proc/1/comm").read_text().strip() == "systemd",
                "this harness requires root inside a disposable booted VM")
        release = Path("/etc/os-release").read_text()
        require(re.search(r'^ID=(?:"debian"|debian)$', release, re.M)
                and re.search(r'^VERSION_ID="?13(?:\.[0-9]+)*"?$', release, re.M), "Debian 13 is required")
        require(args.provider_dir.is_absolute() and QA_ROOT in args.provider_dir.parents
                and args.provider_dir.name == "mariadb" and args.provider_dir.resolve(strict=True) == args.provider_dir,
                "provider directory must be canonical under the root-owned QA workspace")
        require(args.output.is_absolute() and args.output.parent == OUTPUT_ROOT and args.output.suffix == ".json",
                "output must be a JSON file in /root/qa")
        trusted_parents(args.provider_dir / "install.py")
        trusted_parents(args.output)
        if os.path.lexists(args.output):
            read_file(args.output, modes=(0o600,))
        output_safe = True
        installer = args.provider_dir / "install.py"
        require(hashlib.sha256(read_file(installer, maximum=256 * 1024)).hexdigest() == EXPECTED_PROVIDER_SHA256,
                "provider source differs from the frozen reviewed candidate")
        require(not os.path.lexists(RECEIPT) and not os.path.lexists(DATA), "fresh CLI acceptance requires a new disposable snapshot")
        for unit in ("felice-panel.service", "felice-agent.service"):
            require(properties(unit).get("ActiveState") == "active", "core must be installed and active before this gate")
        policy = unique_json(read_file(POLICY, modes=(0o640, 0o600)))
        require(policy.get("schema") == 1 and policy.get("profile") == "core" and policy.get("enabled") == [],
                "optional Go capabilities must remain disabled during CLI acceptance")
        config = unique_json(read_file(CONFIG, modes=(0o640, 0o600)))
        listen = config.get("listen")
        require(isinstance(listen, str), "core configuration has no private endpoint")
        config = None
        panel_uid = pwd.getpwnam("felice-panel").pw_uid
        before_core = core_snapshot(panel_uid)
        result["checks"]["core_before"] = core_https(listen)

        phase("read-only provider plan")
        fresh_paths = [Path("/etc/felice-mariadb"), Path("/var/lib/felice-mariadb"), RUNTIME,
                       RECEIPT.parent, Path("/etc/systemd/system/") / UNIT]
        require(not any(os.path.lexists(path) for path in fresh_paths), "provider resources already exist")
        plan = provider_call(installer, "--plan")
        require(plan.get("ready") is True and plan.get("provider") == "mariadb"
                and plan.get("listen") == "127.0.0.1:3306", "provider plan was not the fixed local plan")
        require(not any(os.path.lexists(path) for path in fresh_paths), "provider plan created filesystem state")
        result["checks"]["plan"] = {"ready": True, "read_only": True}

        phase("fresh provider CLI apply")
        applied = provider_call(installer, "--apply", timeout=2400)
        require(applied.get("status") == "installed" and applied.get("credential_available") is False,
                "provider did not return installed without public credentials")
        health, pid = daemon_health()
        result["checks"]["database"] = health
        result["checks"]["storage"] = reject_sqlite()
        service_cannot_read_panel()
        result["checks"]["service_cannot_read_panel_config"] = True
        require(core_snapshot(panel_uid) == before_core, "provider changed core private state")
        result["checks"]["core_after_install"] = core_https(listen)

        phase("completed resume preserves receipts, data identity and service")
        account_uid = health["service_uid"]
        tracked = (RECEIPT, Path("/etc/felice-mariadb/server.cnf"), Path("/etc/systemd/system/") / UNIT,
                   DATA / "mariadb_upgrade_info", Path("/var/log/apt/history.log"), Path("/etc/passwd"), Path("/etc/group"))
        before = {str(path): file_snapshot(path, owners=(0, account_uid), maximum=2 * 1024 * 1024) for path in tracked}
        data_inode = DATA.lstat().st_ino
        resume_plan = provider_call(installer, "--resume", "--plan")
        require(resume_plan.get("ready") is True and resume_plan.get("completed") == STEPS, "completed resume plan is not ready")
        resumed = provider_call(installer, "--resume", "--apply")
        require(resumed.get("status") == "installed", "completed resume failed")
        after = {str(path): file_snapshot(path, owners=(0, account_uid), maximum=2 * 1024 * 1024) for path in tracked}
        _, after_pid = daemon_health()
        require(before == after and data_inode == DATA.lstat().st_ino and after_pid == pid,
                "completed resume mutated install state, reinitialized data or restarted the service")
        result["checks"]["resume"] = {"receipt_and_artifacts_unchanged": True, "data_inode_preserved": True,
                                      "same_service_pid": True, "apt_history_and_accounts_unchanged": True}

        phase("MariaDB restart retains data and core HTTPS")
        marker = file_snapshot(DATA / "mariadb_upgrade_info", owners=(0, account_uid))
        run(["/usr/bin/systemctl", "restart", UNIT], timeout=120)
        health, _ = daemon_health()
        require(DATA.lstat().st_ino == data_inode and file_snapshot(DATA / "mariadb_upgrade_info", owners=(0, account_uid)) == marker,
                "MariaDB restart replaced the data identity")
        result["checks"]["restart"] = {"sql_health": True, "data_preserved": True, "core": core_https(listen)}

        phase("core login and health survive MariaDB outage")
        stopped = True
        run(["/usr/bin/systemctl", "stop", UNIT], timeout=150)
        require(properties(UNIT).get("ActiveState") == "inactive", "MariaDB service did not stop")
        result["checks"]["database_fault_isolation"] = core_https(listen)
        for unit in ("felice-panel.service", "felice-agent.service"):
            require(properties(unit).get("ActiveState") == "active", "database outage stopped a core service")
        run(["/usr/bin/systemctl", "start", UNIT], timeout=120)
        stopped = False
        daemon_health()
        require(core_snapshot(panel_uid) == before_core, "core authentication/policy state changed during SQL lifecycle")
        result["checks"]["core_state_retained"] = {"configuration": True, "mfa_state": True, "capabilities_disabled": True, "tls": True}
        result["status"] = "passed"
    except Exception as error:
        result["error"] = str(error) if isinstance(error, Failure) else type(error).__name__
        if output_safe and result["checks"].get("plan", {}).get("ready"):
            result["failure_diagnostics"] = failure_diagnostics()
    finally:
        if stopped:
            try:
                run(["/usr/bin/systemctl", "start", UNIT], timeout=120, cleanup=True)
                result["cleanup"] = "owned MariaDB service restarted"
            except Exception:
                result["cleanup"] = "owned MariaDB service restart failed; private state retained"
        if output_safe:
            try:
                output_result(args.output, result)
            except Exception:
                result["status"] = "failed"
                result["output_error"] = "could not save the private acceptance result"
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    def cancelled(signum, frame):
        raise Failure("acceptance interrupted")

    signal.signal(signal.SIGTERM, cancelled)
    signal.signal(signal.SIGINT, cancelled)
    raise SystemExit(main())
