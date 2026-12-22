#!/usr/bin/python3
"""Destructive acceptance harness, ONLY inside a disposable Debian 13 VM.

This program really installs packages/users/systemd units and starts/stops the
panel. It never uploads anything. Passwords, enrollment and recovery codes stay
in memory; the PTY transcript is deliberately not saved. --prepare-reboot saves
only the synthetic test session in a root-private fixture inside this disposable
VM. --after-reboot consumes that fixture; it is never exported in CI artifacts.
Run only from the release CI's isolated guest, never on a production server.
"""

import argparse
import base64
import codecs
import contextlib
import hashlib
import hmac
from html.parser import HTMLParser
import http.cookiejar
import ipaddress
import json
import os
from pathlib import Path
import pty
import re
import secrets
import select
import signal
import socket
import ssl
import stat
import struct
import subprocess
import sys
import time
import types
import urllib.error
import urllib.parse
import urllib.request


STATE = Path("/var/lib/felice-install/core-v1")
ENROLLMENT = STATE / "staging/enrollment.json"
CERT = Path("/etc/felice-panel/tls/cert.pem")
REBOOT_FIXTURE = Path("/root/qa/reboot-session.json")
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "HOME": "/root"}


class Failure(RuntimeError):
    def __init__(self, message, details=None):
        super().__init__(message)
        self.details = details


def safe_install_result(value):
    """Public status fields only; no config, enrollment, session or file bytes."""
    if not isinstance(value, dict):
        return None
    allowed = ("status", "phase", "error", "error_type", "receipt", "log")
    result = {key: value[key] for key in allowed if isinstance(value.get(key), str)}
    phases = {"packages", "identity", "layout", "payload", "credentials", "units", "firewall", "services", "health"}
    if isinstance(value.get("completed"), list):
        result["completed"] = [entry for entry in value["completed"] if isinstance(entry, str) and entry in phases]
    plan = value.get("plan", value)
    if isinstance(plan, dict) and isinstance(plan.get("blockers"), list):
        result["blockers"] = [{key: item[key] for key in ("check", "error") if isinstance(item.get(key), str)}
                              for item in plan["blockers"] if isinstance(item, dict)]
    return result


def run(argv, *, stdin=None, timeout=60, codes=(0,)):
    result = subprocess.run(argv, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=ENV, timeout=timeout, check=False)
    if result.returncode not in codes:
        # Do not place subprocess stdout/stderr into reports. Some failed service
        # diagnostics might contain configuration; the private host retains them.
        raise Failure("command failed: " + Path(argv[0]).name + " (exit " + str(result.returncode) + ")")
    return result.stdout.decode("utf-8", "replace").strip()


def phase(name):
    print(json.dumps({"acceptance_phase": name}, ensure_ascii=False), flush=True)


def private_json(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or info.st_size > 64 * 1024:
            raise Failure("enrollment metadata is not private")
        return json.loads(os.read(fd, 64 * 1024))
    finally:
        os.close(fd)


def current_totp(secret):
    # Standard TOTP generation for functional interoperability with the fixture
    # enrollment created by this installation. No existing account is accessed.
    key = base64.b32decode(secret + "=" * ((8 - len(secret) % 8) % 8))
    value = hmac.new(key, struct.pack(">Q", int(time.time()) // 30), hashlib.sha1).digest()
    offset = value[-1] & 15
    number = struct.unpack(">I", value[offset:offset + 4])[0] & 0x7fffffff
    return str(number % 1000000).zfill(6)


class EnrollmentPrompts:
    """Bounded private PTY conversation; retries cannot leave CI at getpass."""
    markers = (("password", "Новый пароль администратора"),
               ("confirmation", "Повторите пароль:"),
               ("otp", "Текущий шестизначный код"))

    def __init__(self):
        self.sent = {key: 0 for key, _ in self.markers}
        self.state = "password"
        self.attempts = 0
        self.deadline = None

    def check_deadline(self, buffer, now):
        if self.deadline is None and "Регистрация локального второго фактора FELICE" in buffer:
            self.deadline = now + 600
        if self.deadline is not None and now > self.deadline and "FELICE: units" not in buffer:
            raise Failure("local MFA enrollment exceeded its ten-minute acceptance budget")

    def responses(self, buffer, password, enrollment, now):
        self.check_deadline(buffer, now)
        replies = []
        for key, marker in self.markers:
            occurrences = buffer.count(marker)
            if occurrences == self.sent[key]:
                continue
            if occurrences != self.sent[key] + 1:
                raise Failure("unexpected enrollment prompt sequence")
            if key == "password":
                if self.state not in {"password", "result"} or self.attempts >= 3:
                    raise Failure("enrollment exceeded three private confirmation attempts")
                self.attempts += 1
                self.state = "confirmation"
                replies.append(password)
            elif key == "confirmation":
                if self.state != "confirmation":
                    raise Failure("unexpected password confirmation prompt")
                self.state = "otp"
                replies.append(password)
            else:
                if self.state != "otp" or not isinstance(enrollment, dict):
                    raise Failure("unexpected local MFA confirmation prompt")
                self.state = "result"
                replies.append(current_totp(enrollment["totp_secret"]))
            self.sent[key] = occurrences
        return replies


def install_with_private_pty(arguments, *, interrupt_before_enrollment=False):
    password = secrets.token_urlsafe(36)
    enrollment = None
    pid, master = pty.fork()
    if pid == 0:
        os.execve("/usr/bin/python3", ["/usr/bin/python3", "-I", "-B", *arguments], ENV)
    buffer = ""
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    prompts = EnrollmentPrompts()
    started = time.monotonic()
    last_progress = started
    status = None
    try:
        while time.monotonic() - started < 2700:
            now = time.monotonic()
            prompts.check_deadline(buffer, now)
            if now - last_progress >= 30:
                phase("apply still running; private terminal output suppressed")
                last_progress = now
            ready, _, _ = select.select([master], [], [], 1)
            if ready:
                try:
                    data = os.read(master, 16384)
                except OSError:
                    data = b""
                if data:
                    buffer += decoder.decode(data)
                    if len(buffer) > 256 * 1024:
                        raise Failure("installer emitted an unexpectedly large terminal transcript")
                    if enrollment is None and "Регистрация локального второго фактора FELICE" in buffer:
                        enrollment = private_json(ENROLLMENT)
                    if interrupt_before_enrollment and "Новый пароль администратора" in buffer:
                        # The genuine installer and its local-auth child are
                        # waiting for TTY input. No password/code was sent. Kill
                        # their process group at this observable boundary; do
                        # not alter the production installer or its receipt.
                        receipt = private_json(STATE / "receipt.json")
                        if receipt.get("phase") != "credentials" or receipt.get("completed") != ["packages", "identity", "layout", "payload"] or enrollment is None:
                            raise Failure("interruption reached an unexpected installation boundary")
                        before = (STATE / "receipt.json").read_bytes()
                        os.killpg(pid, signal.SIGKILL)
                        _, status = os.waitpid(pid, 0)
                        if not os.WIFSIGNALED(status) or os.WTERMSIG(status) != signal.SIGKILL:
                            raise Failure("installer was not terminated by the intended signal")
                        if (STATE / "receipt.json").read_bytes() != before:
                            raise Failure("hard interruption unexpectedly changed the saved receipt")
                        return {"status": "interrupted", "phase": "credentials", "signal": "SIGKILL",
                                "completed": receipt["completed"], "password_submitted": False}, None, None
                    for answer in prompts.responses(buffer, password, enrollment, now):
                        os.write(master, (answer + "\n").encode())
                else:
                    _, status = os.waitpid(pid, 0)
                    break
            child, child_status = os.waitpid(pid, os.WNOHANG)
            if child:
                status = child_status
                # Read any already available final JSON before the PTY closes.
                while select.select([master], [], [], 0)[0]:
                    try:
                        data = os.read(master, 16384)
                    except OSError:
                        break
                    if not data:
                        break
                    buffer += decoder.decode(data)
                break
        if status is None:
            raise Failure("installer exceeded the disposable VM time budget")
        # The structured result is public metadata. Never print buffer, even when
        # JSON parsing fails: it also contains enrollment displayed on the TTY.
        match = re.search(r'\{\s*"status"\s*:\s*"(?:installed|blocked)"', buffer)
        result = json.JSONDecoder().raw_decode(buffer[match.start():])[0] if match else None
        if not os.WIFEXITED(status) or os.WEXITSTATUS(status) != 0:
            details = safe_install_result(result)
            if not details and (STATE / "receipt.json").exists():
                details = safe_install_result(private_json(STATE / "receipt.json"))
            raise Failure("installer failed; inspect the guest's private receipt and journal", details)
        if not match:
            raise Failure("installer did not return installed status")
        if result.get("profile") != "core" or enrollment is None or not enrollment.get("recovery_codes"):
            raise Failure("core installation or enrollment metadata is incomplete")
        return result, password, enrollment
    finally:
        os.close(master)
        if status is None:
            with contextlib.suppress(ProcessLookupError):
                os.killpg(pid, signal.SIGTERM)
            with contextlib.suppress(ChildProcessError):
                os.waitpid(pid, 0)
        buffer = ""


class CSRFParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.value = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and attrs.get("name") == "csrf":
            if self.value is not None:
                raise Failure("ambiguous CSRF field")
            self.value = attrs.get("value")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Browser:
    def __init__(self, listen):
        self.origin = "https://" + listen
        self.cookies = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(CERT))),
            urllib.request.HTTPCookieProcessor(self.cookies), NoRedirect())

    def request(self, path, form=None):
        headers = {"Origin": self.origin}
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        request = urllib.request.Request(self.origin + path, data=data, headers=headers)
        try:
            response = self.opener.open(request, timeout=45)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            return response.status, response.headers.get("Location"), response.read(2 * 1024 * 1024)

    def csrf(self, path):
        status, _, body = self.request(path)
        if status != 200:
            raise Failure("expected authentication form is unavailable")
        parser = CSRFParser()
        parser.feed(body.decode("utf-8"))
        if not parser.value:
            raise Failure("authentication form has no CSRF token")
        return parser.value

    def authenticate(self, password, recovery_code):
        status, location, _ = self.request("/login", {"csrf": self.csrf("/login"), "username": "admin", "password": password, "channel": "recovery"})
        if status != 303 or location != "/verify":
            raise Failure("password authentication did not reach local MFA")
        status, location, _ = self.request("/verify", {"csrf": self.csrf("/verify"), "code": recovery_code})
        if status != 303 or location != "/":
            raise Failure("local recovery MFA did not establish the session")
        self.assert_authenticated()

    def assert_authenticated(self):
        status, _, body = self.request("/api/session-info")
        if status != 200 or json.loads(body).get("authenticated") is not True:
            raise Failure("authenticated session is unavailable")
        status, _, body = self.request("/settings")
        if status != 200 or "Настройки" not in body.decode("utf-8"):
            raise Failure("authenticated core settings are unavailable")

    def session(self):
        values = [cookie.value for cookie in self.cookies if cookie.name == "felice_session"]
        if len(values) != 1:
            raise Failure("one secure session cookie was expected")
        return values[0]


def wait_web(browser):
    for _ in range(45):
        try:
            browser.assert_authenticated()
            return
        except (Failure, OSError, urllib.error.URLError):
            time.sleep(1)
    raise Failure("existing session did not recover after web restart")


def verify_no_optional_packages():
    raw = run(["/usr/bin/dpkg-query", "-W", "-f=${Package}\t${db:Status-Abbrev}\n"])
    forbidden = []
    for line in raw.splitlines():
        name, _, state = line.partition("\t")
        if not state.startswith("ii"):
            continue
        if (name.startswith(("nginx", "apache2", "php", "mariadb-server", "mysql-server", "dovecot", "nextcloud", "gitea")) or name in {"git", "postfix"}):
            forbidden.append(name)
    if forbidden:
        raise Failure("optional application packages were found: " + ", ".join(forbidden))
    return {"optional_application_packages": [], "core_boots_without_apps": True}


def verify_updater_compatibility():
    script = """import importlib.util,json
spec=importlib.util.spec_from_file_location('updater','/usr/local/libexec/felice-panel-updater.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
module.guard_runtime_compatibility(module.CURRENT_BINARY,module.installed_version())
print(json.dumps({'compatible':True,'platform':module.host_platform(),'release_base':module.release_base()}))
"""
    value = json.loads(run(["/usr/bin/python3", "-I", "-B", "-c", script]))
    if value.get("compatible") is not True or value.get("platform") != "debian:13":
        raise Failure("installed updater rejected the current private runtime format")
    return value


TCP_PROBE = """import json,socket,sys
p=json.load(sys.stdin)
s=socket.socket(socket.AF_INET,socket.SOCK_STREAM)
s.settimeout(3)
try:
 s.bind((p['source'],0));s.connect((p['target'],p['port']));print('connected')
except OSError:
 print('blocked')
finally:
 s.close()
"""


def network_namespace_probe(listen, cidr, ssh_port):
    address, port = listen.rsplit(":", 1)
    network = ipaddress.ip_network(cidr)
    if network.version != 4 or network.num_addresses < 16:
        raise Failure("acceptance network probe needs a disposable IPv4 CIDR with at least 16 addresses")
    allowed = str(network.broadcast_address - 2)
    if allowed == address:
        allowed = str(network.broadcast_address - 3)
    namespace = "felqa-" + secrets.token_hex(3)
    root_link, guest_link = namespace + "r", namespace + "g"
    root_ip, guest_ip = "198.18.255.1", "198.18.255.2"
    if ipaddress.ip_address(guest_ip) in network:
        raise Failure("probe's outside source unexpectedly belongs to the allowed network")
    created_ns = created_link = created_route = False
    def probe(source, target_port):
        data = json.dumps({"source": source, "target": address, "port": target_port}).encode()
        return run(["/usr/sbin/ip", "netns", "exec", namespace, "/usr/bin/python3", "-I", "-c", TCP_PROBE], stdin=data, timeout=10)
    try:
        run(["/usr/sbin/ip", "netns", "add", namespace]); created_ns = True
        run(["/usr/sbin/ip", "link", "add", root_link, "type", "veth", "peer", "name", guest_link]); created_link = True
        run(["/usr/sbin/ip", "link", "set", guest_link, "netns", namespace])
        run(["/usr/sbin/ip", "address", "add", root_ip + "/30", "dev", root_link])
        run(["/usr/sbin/ip", "link", "set", root_link, "up"])
        for args in (["link", "set", "lo", "up"], ["address", "add", guest_ip + "/30", "dev", guest_link],
                     ["link", "set", guest_link, "up"], ["address", "add", allowed + "/32", "dev", "lo"],
                     ["route", "add", "default", "via", root_ip]):
            run(["/usr/sbin/ip", "-n", namespace, *args])
        run(["/usr/sbin/ip", "route", "add", allowed + "/32", "via", guest_ip, "dev", root_link]); created_route = True
        if probe(allowed, int(port)) != "connected":
            raise Failure("allowed private source cannot open the panel TCP connection")
        if probe(guest_ip, int(port)) != "blocked":
            raise Failure("outside source can open the panel TCP connection")
        if probe(guest_ip, ssh_port) != "connected":
            raise Failure("existing SSH TCP access was not preserved")
        return {"allowed_source_tcp": "connected", "outside_source_panel_tcp": "blocked", "existing_ssh_tcp": "connected"}
    finally:
        if created_route:
            run(["/usr/sbin/ip", "route", "del", allowed + "/32", "via", guest_ip, "dev", root_link], codes=(0, 2))
        if created_link:
            run(["/usr/sbin/ip", "link", "del", root_link], codes=(0, 1))
        if created_ns:
            run(["/usr/sbin/ip", "netns", "del", namespace], codes=(0, 1))


def verify_firewall(listen):
    raw = json.loads(run(["/usr/sbin/nft", "-j", "list", "table", "inet", "felice_core"]))
    chains = [entry["chain"] for entry in raw["nftables"] if "chain" in entry]
    rules = [entry["rule"] for entry in raw["nftables"] if "rule" in entry]
    if len(chains) != 1 or chains[0].get("hook") != "input" or chains[0].get("policy") != "accept" or chains[0].get("prio") != -10 or len(rules) != 2:
        raise Failure("native private-port table has unexpected shape")
    address, port = listen.rsplit(":", 1)
    listeners = run(["/usr/bin/ss", "-H", "-ltnp"])
    selected = [line.split()[3] for line in listeners.splitlines() if line.split()[3].rsplit(":", 1)[-1] == port]
    if selected != [address + ":" + port]:
        raise Failure("panel unexpectedly listens on an additional address or IPv6 wildcard")
    if run(["/usr/bin/systemctl", "is-active", "felice-firewall.service"]) != "active":
        raise Failure("private firewall unit is not active")
    if run(["/usr/bin/systemctl", "is-active", "nftables.service"], codes=(0, 3, 4)) == "active":
        raise Failure("stock nftables manager competes with the core private table")
    return {"native_table": "inet felice_core", "exact_ipv4_listener": True, "second_firewall_manager": False}


def prepare_reboot(browser, listen):
    """Keep only this VM's synthetic test cookie, never a user's credentials."""
    cookies = [cookie for cookie in browser.cookies if cookie.name == "felice_session"]
    if len(cookies) != 1:
        raise Failure("reboot fixture needs exactly one established session")
    cookie = cookies[0]
    if not cookie.secure or not cookie.has_nonstandard_attr("HttpOnly") or cookie.get_nonstandard_attr("SameSite") != "Strict":
        raise Failure("session cookie is missing its expected browser protections")
    fields = ("version", "name", "value", "port", "port_specified", "domain", "domain_specified",
              "domain_initial_dot", "path", "path_specified", "secure", "expires", "discard", "comment", "comment_url", "rfc2109")
    serialized = {field: getattr(cookie, field) for field in fields}
    serialized["rest"] = dict(cookie._rest)
    fixture = {"schema": "felice-disposable-reboot/v1", "listen": listen,
        "created_at": time.time(), "boot_id": BOOT_ID.read_text().strip(), "cookie": serialized,
        "mfa_sha256": hashlib.sha256(Path("/var/lib/felice-panel/runtime/mfa-state.json").read_bytes()).hexdigest()}
    REBOOT_FIXTURE.parent.mkdir(mode=0o700, exist_ok=True)
    parent = REBOOT_FIXTURE.parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != 0 or stat.S_IMODE(parent.st_mode) != 0o700:
        raise Failure("reboot fixture directory is not private")
    fd = os.open(REBOOT_FIXTURE, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(fixture, stream)
        stream.flush()
        os.fsync(stream.fileno())
    directory = os.open(REBOOT_FIXTURE.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def check_after_reboot(args, result):
    fixture = private_json(REBOOT_FIXTURE)
    keep_continuation = False
    try:
        if fixture.get("schema") != "felice-disposable-reboot/v1" or fixture.get("listen") != args.listen:
            raise Failure("reboot continuation has an unexpected schema or address")
        age = time.time() - fixture["created_at"]
        if not 0 <= age < 3600:
            raise Failure("reboot continuation is outside its one-hour QA window")
        if fixture.get("boot_id") == BOOT_ID.read_text().strip():
            raise Failure("the guest did not actually reboot")
        browser = Browser(args.listen)
        cookie = http.cookiejar.Cookie(**fixture["cookie"])
        if cookie.name != "felice_session" or not cookie.secure or cookie.domain != args.listen.rsplit(":", 1)[0]:
            raise Failure("reboot continuation cookie is invalid")
        browser.cookies.set_cookie(cookie)
        phase("same authenticated session after a real Debian VM reboot")
        wait_web(browser)
        if browser.session() != cookie.value:
            raise Failure("reboot replaced the previously established session")
        for unit in ("felice-panel.service", "felice-agent.service", "felice-firewall.service"):
            if run(["/usr/bin/systemctl", "is-active", unit]) != "active":
                raise Failure("core unit is unavailable after reboot: " + unit)
        after = hashlib.sha256(Path("/var/lib/felice-panel/runtime/mfa-state.json").read_bytes()).hexdigest()
        if after != fixture.get("mfa_sha256"):
            raise Failure("reboot changed the recovery-code journal")
        result["checks"]["reboot"] = "boot ID changed; same authenticated session and MFA journal retained"
        result["checks"]["storage_after_reboot"]=storage_after_reboot(browser)
        result["checks"]["firewall_after_reboot"] = verify_firewall(args.listen)
        result["checks"]["network_after_reboot"] = network_namespace_probe(args.listen, args.allow_cidr, args.ssh_port)
        if not args.after_modules_reboot:
            result["checks"]["minimal_core_after_reboot"] = verify_no_optional_packages()
        result["checks"]["updater_after_reboot"] = verify_updater_compatibility()
        if args.module_fixtures:
            phase("signed module lifecycle after core reboot" if not args.after_modules_reboot else "same session and native Git after application reboot")
            result["checks"]["signed_modules"] = verify_signed_modules(browser, args.module_fixtures,
                args.module_helper_sha256, after_reboot=args.after_modules_reboot)
        if args.prepare_modules_reboot:
            REBOOT_FIXTURE.unlink()
            prepare_reboot(browser, args.listen)
            keep_continuation = True
            result["checks"]["modules_reboot_continuation"] = "same synthetic session saved privately for application reboot"
        result["status"] = "passed"
    finally:
        # This file contains only a synthetic CI session, but still must not be
        # archived, printed or left available to subsequent unrelated tests.
        if not keep_continuation:
            REBOOT_FIXTURE.unlink(missing_ok=True)


def run_pinned_helper(browser, fixture_dir, helper_sha256, *, module_lifecycle=False, after_reboot=False):
    """Load only the exact root-private QA helper pinned by this workflow."""
    helper = Path(__file__).with_name("debian_modules_acceptance.py" if module_lifecycle else "debian_update_acceptance.py")
    fd = os.open(helper, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > 128 * 1024):
            raise Failure("pinned QA helper has unexpected metadata")
        raw = stream.read(128 * 1024 + 1)
    if len(raw) > 128 * 1024 or hashlib.sha256(raw).hexdigest() != helper_sha256:
        raise Failure("pinned QA helper does not match the workflow pin")
    name = "felice_disposable_modules_acceptance" if module_lifecycle else "felice_disposable_update_acceptance"
    module = types.ModuleType(name)
    module.__file__ = str(helper)
    sys.modules[name] = module
    try:
        exec(compile(raw, str(helper), "exec"), module.__dict__)
        try:
            if module_lifecycle:
                callback = module.exercise_modules_after_reboot if after_reboot else module.exercise_modules
            else:
                callback = module.exercise_update
            report = callback(fixture_dir, browser, disposable_vm=True, progress=phase)
        except module.Failure as error:
            raise Failure(str(error)) from None
        if not isinstance(report, dict) or report.get("status") != "passed" or report.get("live_session_verified") is not True:
            raise Failure("signed lifecycle acceptance did not verify the live session")
        return report
    finally:
        sys.modules.pop(name, None)


def verify_signed_update(browser, fixture_dir, helper_sha256):
    return run_pinned_helper(browser, fixture_dir, helper_sha256)


def verify_signed_modules(browser, fixture_dir, helper_sha256, *, after_reboot=False):
    return run_pinned_helper(browser, fixture_dir, helper_sha256, module_lifecycle=True, after_reboot=after_reboot)


# Insert before main() in debian_core_acceptance.py. Requires only that
# harness's imports, browser, run(), phase(), Failure and current_totp().
# This destructive acceptance is restricted to the two synthetic guest disks.
_STORAGE_PATH = "/manage?tab=storage"
_STORAGE_LV = "/dev/vg_felice/data"
_STORAGE_ARCHIVE = "/srv/disks/archive"
_STORAGE_GIB = 1 << 30


class _StorageForms(HTMLParser):
    def __init__(self, body):
        super().__init__()
        self.forms = []
        self.form = None
        self.phrase = ""
        self._tag = None
        self._role = None
        self._text = []
        self.reasons = []
        self.feed(body.decode("utf-8", "replace"))
        self.close()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = (a.get("class") or "").split()
        if tag == "form" and a.get("method", "").lower() == "post" and a.get("action") == _STORAGE_PATH:
            self.form = {}
        if tag == "input" and self.form is not None and a.get("name"):
            key = a["name"]
            if key in self.form:
                raise Failure("storage: duplicate field in the operation form")
            self.form[key] = a.get("value", "") if a.get("type") == "hidden" else ""
        if tag == "code" and "storage-phrase" in cls:
            self._tag, self._role, self._text = tag, "phrase", []
        elif a.get("role") == "alert" or any(c in cls for c in ("storage-reason", "storage-notice", "storage-details", "warning")):
            self._tag, self._role, self._text = tag, "warning", []

    def handle_data(self, data):
        if self._tag:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag == "form" and self.form is not None:
            self.forms.append(self.form)
            self.form = None
        if tag == self._tag:
            text = "".join(self._text).strip()
            if self._role == "phrase":
                self.phrase = text
            else:
                self.reasons.append(text)
            self._tag = self._role = None
            self._text = []

    def select(self, step, **criteria):
        matches = [form for form in self.forms if form.get("step") == step and
                   all(form.get(key) == value for key, value in criteria.items())]
        if len(matches) != 1 or not matches[0].get("csrf"):
            _storage_fail("missing or ambiguous " + step + " form", self)
        return dict(matches[0])


def _storage_fail(stage, page=None, code=None):
    # Only emit fixed, non-sensitive labels. Never include a response, form,
    # URL, credential, confirmation, cookie, host output or exception text.
    hints = (
        ("Слишком много попыток", "Слишком много попыток"),
        ("TOTP", "Проверьте новый код TOTP"),
        ("парол", "Проверьте пароль администратора"),
        ("подтвержден", "Подтверждение операции отклонено"),
        ("изменил", "Состояние устройства изменилось"),
        ("План", "План недоступен или просрочен"),
        ("Отчёты LVM2", "Отчёты LVM2 недоступны или противоречивы"),
        ("линейный", "Не подтверждён линейный том"),
        ("идентичность устройства LVM", "Не подтверждена идентичность устройства LVM"),
        ("смонтированная для записи", "Не подтверждено подключение ext4 для записи"),
        ("исправность ext4", "Не подтверждены размер, UUID или состояние ext4"),
        ("экстент", "Проверьте свободные экстенты"),
        ("меньше тома", "Расширение ext4 не завершено"),
        ("не подтверждена полностью", "Проверьте размеры LVM и ext4"),
        ("свободный виртуальный диск", "Не подтверждён свободный виртуальный диск"),
        ("целый дополнительный", "Проверьте тип и размер диска"),
        ("сигнатуры", "Проверьте разделы, сигнатуры и использование устройства"),
        ("каталог", "Проверьте каталог и службу подключения"),
        ("время", "Превышено время операции"),
        ("Режим просмотра", "Доступен только просмотр"),
        ("агент", "Проверьте работу агента"),
    )
    reason = []
    for warning in (page.reasons if page else ()):
        for marker, safe in hints:
            if marker.casefold() in warning.casefold() and safe not in reason:
                reason.append(safe)
                break
    details = {"warnings": reason[:8]}
    if code is not None:
        details["http"] = int(code)
    raise Failure("storage: " + stage, details)


def _storage_page(browser, stage, form=None):
    status, _, body = browser.request(_STORAGE_PATH, form)
    page = _StorageForms(body)
    if status != 200:
        _storage_fail(stage, page, status)
    return page


def _storage_guard():
    if os.geteuid() != 0 or socket.gethostname() != "felice-debian-qa":
        raise Failure("storage: not the named disposable QA guest")
    disk = run(["/usr/bin/lsblk", "--nodeps", "--noheadings", "--bytes",
                "--output", "KNAME,TYPE,SIZE,SERIAL", "/dev/vdb"]).split()
    if disk != ["vdb", "disk", str(_STORAGE_GIB), "FELICE_TEST_002"]:
        raise Failure("storage: expected synthetic archive disk is absent")
    if run(["/usr/bin/lsblk","-dnrb","-o","KNAME,TYPE,SIZE,SERIAL","/dev/vdd"]).split()!=["vdd","disk",str(_STORAGE_GIB),"FELICE_TEST_004"]:
        raise Failure("storage: expected synthetic marked disk absent")
    with open("/dev/vdd","rb",buffering=0) as f:
        f.seek(77824000)
        if f.read(4096)!=b"Z"*4096:
            raise Failure("storage: required interior marker has changed")
    if run(["/usr/sbin/wipefs","--no-act","--noheadings","--output","TYPE","/dev/vdd"]):
        raise Failure("storage: marked disk must not have a filesystem")
    vg = run(["/usr/sbin/pvs", "--noheadings", "--options", "pv_name",
              "--select", "vg_name=vg_felice"]).split()
    if vg != ["/dev/vdc"] or not stat.S_ISBLK(os.stat("/dev/vdc").st_mode):
        raise Failure("storage: test VG is not confined to the second synthetic disk")
    uuid = run(["/usr/sbin/lvs", "--noheadings", "--options", "lv_uuid", "vg_felice/data"])
    if not re.fullmatch(r"[a-zA-Z0-9]{6}(?:-[a-zA-Z0-9]{4}){5}-[a-zA-Z0-9]{6}", uuid):
        raise Failure("storage: invalid test LV identity")
    return uuid


def _storage_mount(target, device):
    fields = run(["/usr/bin/findmnt", "--kernel", "--noheadings", "--raw",
                  "--mountpoint", target, "--output", "SOURCE,FSTYPE,OPTIONS"]).split()
    if (len(fields) != 3 or fields[1] != "ext4" or "rw" not in fields[2].split(",")
            or not fields[0].startswith("/dev/") or not os.path.samefile(fields[0], device)):
        raise Failure("storage: expected ext4 fixture mount was not found")
    if target == _STORAGE_ARCHIVE and not {"nosuid", "nodev", "noexec"} <= set(fields[2].split(",")):
        raise Failure("storage: archive mount lacks requested restrictions")


def _storage_lv(gib):
    _storage_mount("/srv/test", _STORAGE_LV)
    size = int(run(["/usr/sbin/blockdev", "--getsize64", _STORAGE_LV]))
    header = run(["/usr/sbin/dumpe2fs", "-h", _STORAGE_LV])
    fields = {k.strip(): v.strip() for k, sep, v in (row.partition(":") for row in header.splitlines()) if sep}
    if size != gib * _STORAGE_GIB or int(fields.get("Block count", 0)) * int(fields.get("Block size", 0)) != size:
        raise Failure("storage: LV and ext4 did not both reach the expected size")
    marker = Path("/srv/test/keep")
    info = marker.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size != 10 or marker.read_bytes() != b"felice-qa\n":
        raise Failure("storage: test LV marker changed")


def _storage_archive():
    _storage_mount(_STORAGE_ARCHIVE, "/dev/vdb")
    for action, expected in (("is-enabled", "enabled"), ("is-active", "active")):
        if run(["/usr/bin/systemctl", action, "srv-disks-archive.mount"]) != expected:
            raise Failure("storage: archive mount unit is not persistent")


def _storage_success(browser, *, wait):
    deadline = time.monotonic() + 180
    while True:
        status, _, body = browser.request("/api/storage-status")
        if status != 200:
            _storage_fail("operation status endpoint", code=status)
        state = json.loads(body).get("state")
        if state == "success":
            return
        if state != "running" or not wait or time.monotonic() >= deadline:
            _storage_fail("operation failed or has no confirmed result", _storage_page(browser, "operation report"))
        time.sleep(2)


def _storage_change(browser, password, enrollment, kind, target, key, value, phrase):
    page = _storage_page(browser, "disk inventory")
    form = page.select("plan", kind=kind, target=target)
    if set(form) != ({"csrf", "step", "kind", "target", key} if key else {"csrf", "step", "kind", "target"}):
        _storage_fail("unexpected plan parameters", page)
    if key: form[key] = value
    plan = _storage_page(browser, "plan refused", form)
    apply = plan.select("apply")
    if (set(apply) != {"csrf", "step", "token", "password", "current_totp", "confirm"}
            or not apply["token"] or plan.phrase != phrase):
        _storage_fail("returned plan does not match the fixed test operation", plan)
    # Never reuse the counter from enrollment or a previous modification.
    next_tick = (int(time.time()) // 30 + 1) * 30 + 1
    time.sleep(max(0.0, min(32.0, next_tick - time.time())))
    if time.time() < next_tick:
        raise Failure("storage: guest clock moved while waiting for the next TOTP")
    actual = _storage_guard()
    if kind == "grow" and actual != target:
        raise Failure("storage: test LV identity changed")
    apply.update(password=password, current_totp=current_totp(enrollment["totp_secret"]), confirm=phrase)
    status, location, body = browser.request(_STORAGE_PATH, apply)
    if status != 303 or location != _STORAGE_PATH:
        _storage_fail("apply refused", _StorageForms(body), status)
    if target=="vdd":
        for i in range(90):
            status, _, reply=browser.request("/api/storage-status")
            if status!=200: raise Failure("storage: no job status")
            if json.loads(reply)["state"]=="running":
                time.sleep(1)
                continue
            if json.loads(reply)["state"]!="failure": raise Failure("storage: did not refuse nonempty disk")
            result=private_json(Path("/var/lib/felice-root/storage-last.json"))
            if "данные или сигнатуры" not in result["Message"]:raise Failure("storage: nonempty disk refused for unexpected reason")
            if os.path.lexists("/srv/disks/blocked"):raise Failure("storage: mountpoint created despite rejected request")
            _storage_guard()
            return
        raise Failure("storage: scan deadline exceeded")
    _storage_success(browser, wait=True)


def storage_checks(browser, password, enrollment):
    phase("storage: disposable devices and authenticated HTTPS inventory")
    target = _storage_guard()
    _storage_mount("/srv/test", _STORAGE_LV)
    if int(run(["/usr/sbin/blockdev","--getsize64",_STORAGE_LV])) != 2 * _STORAGE_GIB:
        raise Failure("storage: expected a partially grown disposable LV")
    phase("storage: complete a partially grown ext4 without allocating more extents")
    _storage_change(browser, password, enrollment, "finish", target, "", "",
                    "ЗАВЕРШИТЬ vg_felice/data")
    _storage_lv(2)
    if os.path.lexists(_STORAGE_ARCHIVE) or run(["/usr/sbin/wipefs", "--no-act", "--noheadings", "--output", "TYPE", "/dev/vdb"]):
        raise Failure("storage: archive fixture is not fresh")
    phase("storage: grow the synthetic LV and ext4 by one GiB through the panel")
    _storage_change(browser, password, enrollment, "grow", target, "size_gib", "1",
                    "РАСШИРИТЬ vg_felice/data НА 1 ГиБ")
    _storage_lv(3)
    phase("storage: refuse a disk with an interior marker even though it has no signatures")
    _storage_change(browser, password, enrollment, "attach", "vdd", "label", "blocked", "ПОДКЛЮЧИТЬ vdd blocked")
    phase("storage: attach the blank synthetic archive disk through the panel")
    _storage_change(browser, password, enrollment, "attach", "vdb", "label", "archive",
                    "ПОДКЛЮЧИТЬ vdb archive")
    _storage_archive()
    _storage_lv(3)
    browser.assert_authenticated()
    return {"lv_gib": 3, "ext4_gib": 3, "finish": True, "nonzero_preserved": True, "marker_preserved": True,
            "archive_mounted": True, "status": "success"}


def storage_after_reboot(browser):
    phase("storage: persistent archive, grown LV and retained data after guest reboot")
    _storage_guard()
    _storage_lv(3)
    _storage_archive()
    _storage_success(browser, wait=False)
    page = _storage_page(browser, "inventory after reboot")
    if any(f.get("kind") == "attach" and f.get("target") == "vdb" for f in page.forms):
        _storage_fail("mounted archive still offered as blank", page)
    return {"lv_gib": 3, "ext4_gib": 3, "finish": True, "nonzero_preserved": True, "marker_preserved": True,
            "automatic_mount": True, "status": "success"}



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--disposable-vm", action="store_true", required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--listen", required=True)
    parser.add_argument("--allow-cidr", required=True)
    parser.add_argument("--ssh-port", type=int, default=22)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--update-fixture", type=Path)
    parser.add_argument("--update-helper-sha256")
    parser.add_argument("--module-fixtures", type=Path)
    parser.add_argument("--module-helper-sha256")
    parser.add_argument("--prepare-modules-reboot", action="store_true")
    parser.add_argument("--interrupt-before-enrollment", action="store_true")
    continuation = parser.add_mutually_exclusive_group()
    continuation.add_argument("--prepare-reboot", action="store_true")
    continuation.add_argument("--after-reboot", action="store_true")
    continuation.add_argument("--after-modules-reboot", action="store_true")
    args = parser.parse_args()
    if bool(args.update_fixture) != bool(args.update_helper_sha256):
        parser.error("update fixture and helper SHA-256 must be specified together")
    if args.update_helper_sha256 and not re.fullmatch(r"[0-9a-f]{64}", args.update_helper_sha256):
        parser.error("update helper SHA-256 must have 64 lowercase hex characters")
    if bool(args.module_fixtures) != bool(args.module_helper_sha256):
        parser.error("module fixtures and helper SHA-256 must be specified together")
    if args.module_helper_sha256 and not re.fullmatch(r"[0-9a-f]{64}", args.module_helper_sha256):
        parser.error("module helper SHA-256 must have 64 lowercase hex characters")
    if args.module_fixtures and not (args.after_reboot or args.after_modules_reboot):
        parser.error("module lifecycle must follow the actual core reboot")
    if args.after_modules_reboot and not args.module_fixtures:
        parser.error("application reboot continuation requires its exact module fixtures")
    if args.prepare_modules_reboot and not (args.after_reboot and args.module_fixtures):
        parser.error("application reboot can only follow successful signed module installation")
    if (args.after_reboot or args.after_modules_reboot) and args.update_fixture:
        parser.error("update cycle must run before the reboot continuation")
    if (args.after_reboot or args.after_modules_reboot) and args.interrupt_before_enrollment:
        parser.error("interrupted installation check must run before the reboot continuation")
    result = {"schema": "felice-debian-core-acceptance/v1", "status": "failed", "checks": {}}
    password = enrollment = browser = None
    agent_stopped = False
    try:
        if os.geteuid() != 0 or Path("/proc/1/comm").read_text().strip() != "systemd" or not re.search(r'^ID=debian$', Path("/etc/os-release").read_text(), re.M):
            raise Failure("this harness requires root inside a disposable booted Debian VM")
        if args.after_reboot or args.after_modules_reboot:
            check_after_reboot(args, result)
            return 0
        installer = args.bundle / "deploy/core-install/install.py"
        common = [str(installer), "--listen", args.listen, "--allow-cidr", args.allow_cidr]
        phase("signed read-only preflight")
        planned = json.loads(run(["/usr/bin/python3", "-I", "-B", *common, "--plan"], timeout=120, codes=(0, 1)))
        if planned.get("ready") is not True or planned.get("profile") != "core":
            raise Failure("fresh core plan is blocked", safe_install_result(planned))
        result["checks"]["plan"] = "ready"
        resume_arguments = []
        if args.interrupt_before_enrollment:
            phase("real SIGKILL before the first enrollment input")
            interrupted, _, _ = install_with_private_pty([*common, "--apply"], interrupt_before_enrollment=True)
            result["checks"]["interrupted_install"] = interrupted
            binary_before = Path("/usr/local/bin/felice-panel").read_bytes()
            binary_inode = Path("/usr/local/bin/felice-panel").stat().st_ino
            apt_history = Path("/var/log/apt/history.log").read_bytes()
            account_uid = run(["/usr/bin/id", "-u", "felice-panel"])
            resumed_plan = json.loads(run(["/usr/bin/python3", "-I", "-B", *common, "--resume", "--plan"], timeout=120, codes=(0, 1)))
            if resumed_plan.get("ready") is not True:
                raise Failure("interrupted-install resume plan was blocked", safe_install_result(resumed_plan))
            resume_arguments = ["--resume"]
        phase("interactive private local MFA enrollment and fresh apply")
        installed, password, enrollment = install_with_private_pty([*common, *resume_arguments, "--apply"])
        if args.interrupt_before_enrollment:
            if (Path("/usr/local/bin/felice-panel").read_bytes() != binary_before
                    or Path("/usr/local/bin/felice-panel").stat().st_ino != binary_inode
                    or Path("/var/log/apt/history.log").read_bytes() != apt_history
                    or run(["/usr/bin/id", "-u", "felice-panel"]) != account_uid):
                raise Failure("resume repeated an already-completed payload, package or account phase")
            result["checks"]["interrupted_resume"] = "continued from credentials; binary/inode, package history and account UID retained"
        result["checks"]["install"] = {"status": installed["status"], "version": installed["version"], "profile": installed["profile"]}
        if ENROLLMENT.exists():
            raise Failure("initial enrollment file remains after successful installation")
        phase("trusted HTTPS password and local recovery MFA login")
        browser = Browser(args.listen)
        browser.authenticate(password, enrollment["recovery_codes"][0])
        session = browser.session()
        result["checks"]["login"] = "password and one local recovery code accepted over verified HTTPS"
        result["checks"]["updater_compatibility"] = verify_updater_compatibility()
        phase("session continuity across web process restart")
        run(["/usr/bin/systemctl", "restart", "felice-panel.service"])
        wait_web(browser)
        if browser.session() != session:
            raise Failure("web restart replaced the established session")
        result["checks"]["session_restart"] = "same authenticated session retained"
        phase("core interface survives privileged-agent outage")
        run(["/usr/bin/systemctl", "stop", "felice-agent.service"]); agent_stopped = True
        if run(["/usr/bin/systemctl", "is-active", "felice-panel.service"]) != "active":
            raise Failure("agent outage stopped the core web service")
        browser.assert_authenticated()
        run(["/usr/bin/systemctl", "start", "felice-agent.service"]); agent_stopped = False
        result["checks"]["agent_fault_isolation"] = "web authentication and settings remained available"
        phase("native kernel firewall and separate-source network probes")
        result["checks"]["firewall"] = verify_firewall(args.listen)
        run(["/usr/bin/systemctl", "reload", "felice-firewall.service"])
        verify_firewall(args.listen)
        result["checks"]["firewall"]["repeat_apply"] = "one chain and two rules retained after atomic reload"
        result["checks"]["network"] = network_namespace_probe(args.listen, args.allow_cidr, args.ssh_port)
        result["checks"]["minimal_core"] = verify_no_optional_packages()
        phase("idempotent completed resume")
        before = Path("/var/lib/felice-panel/runtime/mfa-state.json").read_bytes()
        resumed = json.loads(run(["/usr/bin/python3", "-I", "-B", *common, "--resume", "--apply"], timeout=120))
        if resumed.get("status") != "installed" or not str(resumed.get("changes", "")).startswith("none"):
            raise Failure("completed resume was not a no-change verification")
        if Path("/var/lib/felice-panel/runtime/mfa-state.json").read_bytes() != before:
            raise Failure("completed resume modified the used recovery-code state")
        browser.assert_authenticated()
        result["checks"]["resume"] = "no reinstall, no MFA reset, session retained"
        if args.update_fixture:
            phase("real signed update and rollback with the current authenticated session")
            result["checks"]["signed_update"] = verify_signed_update(browser, args.update_fixture, args.update_helper_sha256)
        result["checks"]["storage"]=storage_checks(browser, password, enrollment)
        if args.prepare_reboot:
            prepare_reboot(browser, args.listen)
            result["checks"]["reboot_continuation"] = "synthetic session saved privately inside disposable VM only"
        result["status"] = "passed"
    except Exception as error:
        # Only allowlisted exception descriptions reach CI. Arbitrary library
        # errors do not include response bodies, PTY output, passwords or tokens.
        result["error"] = str(error) if isinstance(error, Failure) else type(error).__name__
        if isinstance(error, Failure) and error.details:
            result["diagnostic"] = error.details
    finally:
        if agent_stopped:
            with contextlib.suppress(Exception):
                run(["/usr/bin/systemctl", "start", "felice-agent.service"])
        password = enrollment = browser = None
        args.output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
        os.chmod(args.output, 0o600)
        print(json.dumps(result, indent=2, ensure_ascii=False), flush=True)
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
