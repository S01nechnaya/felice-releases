#!/usr/bin/python3
"""Real site/DB acceptance ONLY in a disposable Debian VM after signed modules.

Ownership, site/PHP configuration, credentials and restarts use the actual panel
forms. This helper writes its own tiny synthetic application inside the newly
created QA sites; that operation is explicitly not a panel upload test. It never
contacts a donor, changes DNS or drops databases/users. Only allowlisted result
flags leave the VM. Passwords and HTTP bodies must not be added to public logs.
"""
from __future__ import annotations

import hashlib
from html.parser import HTMLParser
import http.client
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import selectors
import signal
import stat
import subprocess
import time

CONFIG = Path("/etc/felice-panel/config.json")
POLICY = Path("/etc/felice-panel/capabilities.json")
MFA_STATE = Path("/var/lib/felice-panel/runtime/mfa-state.json")
MANAGED = Path("/var/lib/felice-root/managed.json")
SITES = Path("/srv/felice/sites")
HOSTING = Path("/etc/felice-hosting")
RUNTIME = Path("/run/felice-hosting/php")
SESSIONS = Path("/var/lib/felice-php-sessions")
PROVIDERS = Path("/var/lib/felice-root/providers")
QA_ROOT = Path("/var/lib/felice-qa-sites")
FIXTURE = QA_ROOT / "fixture.json"
PROC = Path("/proc")
CORE_UNITS = ("felice-panel.service", "felice-agent.service")
WEB_UNITS = ("felice-nginx.service", "felice-php.service")
FIREWALL_UNIT = "felice-hosting-firewall.service"
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "HOME": "/root", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"}
MAX_OUTPUT = 128 * 1024
MAX_PAGE = 2 * 1024 * 1024
DEADLINE = None


class Failure(Exception):
    pass


def require(value, message):
    if not value:
        raise Failure(message)


def unique_json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, "duplicate JSON key")
            result[key] = value
        return result
    result = json.loads(raw, object_pairs_hook=pairs)
    require(isinstance(result, dict), "expected a JSON object")
    return result


def trusted_parents(path, owners=(0,)):
    for parent in reversed(path.parents):
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid in owners and not info.st_mode & 0o022,
                "untrusted filesystem ancestor")


def read_file(path, *, owners=(0,), modes=None, gid=None, maximum=65536):
    trusted_parents(path, owners)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid in owners
                and not info.st_mode & 0o022 and info.st_size <= maximum, "untrusted input file")
        require(modes is None or stat.S_IMODE(info.st_mode) in modes, "unexpected input file mode")
        require(gid is None or info.st_gid == gid, "unexpected input file group")
        raw = stream.read(maximum + 1)
    require(len(raw) <= maximum, "input exceeded its bound")
    return raw


def write_new(path, raw, *, uid=0, gid=0, mode=0o600):
    require(isinstance(raw, bytes) and len(raw) <= 65536, "invalid fixture write")
    trusted_parents(path, (0, uid))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as stream:
        os.fchown(stream.fileno(), uid, gid)
        os.fchmod(stream.fileno(), mode)
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def file_snapshot(path, owners=(0,)):
    raw = read_file(path, owners=owners, maximum=MAX_PAGE)
    info = path.lstat()
    return {"sha256": hashlib.sha256(raw).hexdigest(), "uid": info.st_uid, "gid": info.st_gid,
            "mode": stat.S_IMODE(info.st_mode), "size": info.st_size}


def run(argv, *, stdin=None, timeout=30, codes=(0,), cleanup=False):
    """No shell; fixed argv, private bounded output and bounded process lifetime."""
    if DEADLINE is not None and not cleanup:
        timeout = min(timeout, DEADLINE - time.monotonic())
    require(timeout > 0 and (stdin is None or len(stdin) <= 8192), "command exceeded its input/time budget")
    child = None
    selector = selectors.DefaultSelector()
    output = bytearray()
    try:
        child = subprocess.Popen(argv, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, close_fds=True,
                                 start_new_session=True, env=ENV)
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
                    continue
                output.extend(chunk)
                require(len(output) <= MAX_OUTPUT, "acceptance command output exceeded its bound")
        code = child.wait(timeout=max(0.001, end - time.monotonic()))
        require(code in codes, "acceptance command failed with exit " + str(code))
        return code, bytes(output)
    finally:
        selector.close()
        if child is not None:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            child.wait(timeout=5)
            if child.stdin is not None and not child.stdin.closed:
                child.stdin.close()
            child.stdout.close()


class PanelPage(HTMLParser):
    """Only structural success/error/credential markers; never retain page text."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.csrf = set()
        self.errors = 0
        self.successes = 0
        self.credentials = []
        self.secret = None

    def handle_starttag(self, tag, attributes):
        names = [name for name, _ in attributes]
        require(len(names) == len(set(names)), "ambiguous panel HTML attributes")
        values = dict(attributes)
        if tag == "input" and values.get("name") == "csrf":
            value = values.get("value", "")
            require(values.get("type") == "hidden" and re.fullmatch(r"[A-Za-z0-9_-]{43}", value),
                    "invalid CSRF form token")
            self.csrf.add(value)
        if values.get("role") == "alert":
            self.errors += 1
        if values.get("role") == "status" and "success-notice" in values.get("class", "").split():
            self.successes += 1
        if tag == "code" and "secret" in values.get("class", "").split():
            require(self.secret is None, "nested credential element")
            self.secret = ""

    def handle_data(self, data):
        if self.secret is not None:
            self.secret += data
            require(len(self.secret) <= 256, "oversized credential element")

    def handle_endtag(self, tag):
        if tag == "code" and self.secret is not None:
            self.credentials.append(self.secret)
            self.secret = None


def parse_page(raw):
    require(isinstance(raw, bytes) and len(raw) <= MAX_PAGE, "panel response exceeded its bound")
    page = PanelPage()
    page.feed(raw.decode("utf-8"))
    page.close()
    require(page.secret is None and len(page.csrf) == 1, "incomplete or conflicting panel form")
    return page


ACTION_FIELDS = {
    "site_owner_create": ("users", {"owner", "environment"}),
    "site_create": ("sites", {"domain", "owner", "environment", "php", "memory"}),
    "site_php": ("php", {"domain", "php", "memory"}),
    "db_create": ("db", {"domain"}),
    "service_restart": ("services", {"service", "confirm", "tab"}),
}


def panel_action(browser, action, values):
    require(action in ACTION_FIELDS and isinstance(values, dict), "unapproved panel QA action")
    tab, fields = ACTION_FIELDS[action]
    require(set(values) == fields and all(isinstance(value, str) for value in values.values()), "invalid panel QA fields")
    if "domain" in values:
        require(re.fullmatch(r"qa-(?:static|php)-[a-f0-9]{8}\.test", values["domain"]), "QA domain is outside its namespace")
    if "owner" in values:
        require(re.fullmatch(r"fsp-qa-[ab]-[a-f0-9]{8}", values["owner"]), "QA owner is outside its namespace")
    require(values.get("environment", "test") == "test" and values.get("php", "yes") in ("yes", "no")
            and values.get("memory", "256") == "256", "unexpected QA site parameters")
    if action == "service_restart":
        require(values == {"service": values.get("service"), "confirm": "RESTART", "tab": "services"}
                and values["service"] in ("nginx", "php-fpm"), "unapproved QA service restart")
    path = "/manage?tab=" + tab
    status, _, raw = browser.request(path)
    require(status == 200, "panel form is unavailable")
    page = parse_page(raw)
    require(page.errors == 0 and not page.credentials, "panel state is unavailable before the action")
    form = {"csrf": next(iter(page.csrf)), "action": action, **values}
    status, _, raw = browser.request(path, form)
    require(status == 200, "panel action returned an unexpected HTTP status")
    page = parse_page(raw)
    require(page.errors == 0 and page.successes == 1, "panel rejected the site action")
    if action == "db_create":
        require(len(page.credentials) == 1 and re.fullmatch(r"[A-Za-z0-9_-]{36}", page.credentials[0]),
                "database action did not return one bounded credential")
        return page.credentials[0]
    require(not page.credentials, "unexpected credential in a non-database action")
    return None


def identities(token):
    require(isinstance(token, str) and re.fullmatch(r"[a-f0-9]{8}", token), "invalid QA identity token")
    result = []
    for kind, letter in (("static", "a"), ("php", "b")):
        domain = "qa-" + kind + "-" + token + ".test"
        identifier = hashlib.sha256(domain.encode()).hexdigest()[:12]
        result.append({"domain": domain, "owner": "fsp-qa-" + letter + "-" + token,
                       "id": identifier, "db": "fpdb_" + identifier, "db_user": "fpu_" + identifier})
    return result


def read_core_config():
    # Bootstrap publishes root:felice-panel 0640 so the unprivileged web
    # process can read its configuration. This is a fixed deployed contract,
    # not a general permission relaxation for private fixture/state files.
    panel_gid = pwd.getpwnam("felice-panel").pw_gid
    require(type(panel_gid) is int and 0 < panel_gid < 2**32 - 1, "invalid panel service group")
    return unique_json(read_file(CONFIG, owners=(0,), modes=(0o640,), gid=panel_gid))


def panel_network(browser):
    config = read_core_config()
    listen = config.get("listen")
    require(isinstance(listen, str) and re.fullmatch(r"[0-9.]+:[0-9]+", listen), "unexpected core listener")
    address, port = listen.rsplit(":", 1)
    ip = ipaddress.IPv4Address(address)
    private = tuple(map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
    require(any(ip in network for network in private) and 1 <= int(port) <= 65535
            and getattr(browser, "origin", None) == "https://" + listen, "Browser does not target the private core")
    cidrs = config.get("allowed_cidrs")
    require(isinstance(cidrs, list) and 1 <= len(cidrs) <= 16 and len(set(cidrs)) == len(cidrs), "missing private allowed networks")
    for value in cidrs:
        network = ipaddress.IPv4Network(value, strict=True)
        require(str(network) == value and any(network.subnet_of(item) for item in private), "invalid allowed network")
    require(any(ip in ipaddress.IPv4Network(value) for value in cidrs), "local QA source is not allowed")
    return address, cidrs


def properties(unit):
    require(unit in (*CORE_UNITS, *WEB_UNITS, FIREWALL_UNIT), "unapproved QA unit")
    _, raw = run(["/usr/bin/systemctl", "show", "--no-pager", "--property=LoadState,ActiveState,MainPID,User,Group,FragmentPath,DropInPaths,ControlGroup,Requires", unit])
    result = {}
    for line in raw.decode("utf-8").splitlines():
        key, separator, value = line.partition("=")
        require(separator and re.fullmatch(r"[A-Za-z]+", key) and key not in result, "invalid systemd response")
        result[key] = value
    require(result.get("LoadState") == "loaded" and result.get("ActiveState") == "active", "required QA unit is inactive")
    return result


def service_pids(units):
    result = {}
    for unit in units:
        value = properties(unit).get("MainPID", "")
        require(value.isdecimal() and 1 < int(value) < 2**31, "required service has no main process")
        result[unit] = int(value)
    return result


def assert_browser(browser, cookie):
    browser.assert_authenticated()
    require(browser.session() == cookie, "site operations changed the authenticated session")
    status, _, raw = browser.request("/api/telemetry")
    value = unique_json(raw)
    require(status == 200 and isinstance(value.get("points"), list), "core telemetry is unavailable")


def core_snapshot():
    uid = pwd.getpwnam("felice-panel").pw_uid
    return {"config": file_snapshot(CONFIG), "policy": file_snapshot(POLICY),
            "mfa": file_snapshot(MFA_STATE, (0, uid))}


def firewall_snapshot(*, without_hosting=False):
    _, raw = run(["/usr/sbin/nft", "-j", "list", "ruleset"])
    value = unique_json(raw)
    require(isinstance(value.get("nftables"), list), "missing nftables ruleset")
    return normalize_rules(value, without_hosting=without_hosting)


def normalize_rules(value, *, without_hosting=False):
    def stable(item):
        if isinstance(item, dict):
            output = {}
            for key, cell in item.items():
                if key == "handle":
                    continue
                if key == "counter" and isinstance(cell, dict):
                    cell = {name: v for name, v in cell.items() if name not in ("packets", "bytes")}
                output[key] = stable(cell)
            return output
        if isinstance(item, list):
            return [stable(cell) for cell in item]
        return item
    entries = []
    require(isinstance(value.get("nftables"), list), "missing nftables records")
    for item in value["nftables"]:
        require(isinstance(item, dict) and len(item) == 1, "unexpected nftables record")
        name, record = next(iter(item.items()))
        if name == "metainfo":
            continue
        require(isinstance(record, dict), "invalid nftables record")
        table = record.get("name") if name == "table" else record.get("table")
        if without_hosting and record.get("family") == "inet" and table == "felice_hosting":
            continue
        entries.append(stable(item))
    return hashlib.sha256(json.dumps(entries, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def firewall_contract(address, cidrs):
    path = Path("/var/lib/felice-root/hosting-lan/v1/state.json")
    receipt = unique_json(read_file(path, modes=(0o600,)))
    require(set(receipt) == {"schema", "kind", "listen_ip", "cidrs", "rules_sha256", "unit_sha256"}
            and receipt["schema"] == 1 and receipt["kind"] == "felice-lan-hosting/v1"
            and receipt["listen_ip"] == address and receipt["cidrs"] == cidrs, "hosting LAN receipt differs from core network")
    for target, key, mode in ((HOSTING / "lan-web.nft", "rules_sha256", 0o600),
                              (Path("/etc/systemd/system") / FIREWALL_UNIT, "unit_sha256", 0o644)):
        require(hashlib.sha256(read_file(target, modes=(mode,))).hexdigest() == receipt[key], "hosting LAN file changed")
    link = Path("/etc/systemd/system/felice-nginx.service.requires") / FIREWALL_UNIT
    trusted_parents(link)
    info = link.lstat()
    require(stat.S_ISLNK(info.st_mode) and info.st_uid == 0, "hosting firewall dependency is not owned")
    target = os.readlink(link)
    if not os.path.isabs(target):
        target = os.path.normpath(str(link.parent / target))
    require(target == "/etc/systemd/system/" + FIREWALL_UNIT, "hosting firewall dependency points elsewhere")
    firewall = properties(FIREWALL_UNIT)
    nginx = properties(WEB_UNITS[0])
    require(firewall.get("User") == "root" and firewall.get("Group") == "root"
            and firewall.get("FragmentPath") == "/etc/systemd/system/" + FIREWALL_UNIT and not firewall.get("DropInPaths")
            and FIREWALL_UNIT in nginx.get("Requires", "").split(), "effective web firewall dependency differs")


def http_site(address, domain, path):
    require(re.fullmatch(r"qa-(?:static|php)-[a-f0-9]{8}\.test", domain) or domain == "unmatched.qa.test", "unexpected QA Host")
    require(path in ("/qa.txt", "/qa-check.php", "/qa-private.txt", "/.qa-hidden", "/config.php"), "unexpected QA URL")
    connection = http.client.HTTPConnection(address, 80, timeout=8, source_address=(address, 0))
    try:
        connection.request("GET", path, headers={"Host": domain, "Connection": "close"})
        response = connection.getresponse()
        raw = response.read(16385)
        require(len(raw) <= 16384, "site response exceeded its bound")
        return response.status, raw
    finally:
        connection.close()


HTTP_PROBE = r'''import http.client,json,socket,sys
p=json.loads(sys.stdin.buffer.read(4096)); result={"connected":False}
try:
 s=socket.create_connection((p["target"],80),timeout=3,source_address=(p["source"],0)); s.close()
 result["connected"]=True
 if p["http"]:
  c=http.client.HTTPConnection(p["target"],80,timeout=4,source_address=(p["source"],0))
  c.request("GET","/qa.txt",headers={"Host":p["domain"],"Connection":"close"}); r=c.getresponse()
  body=r.read(1025); result.update(status=r.status,marker=body.decode("ascii") if len(body)<=1024 else "oversized");c.close()
except (OSError,http.client.HTTPException): pass
sys.stdout.write(json.dumps(result))
'''


def namespace_probe(address, cidrs, domain, marker):
    networks = [ipaddress.IPv4Network(value) for value in cidrs]
    eligible = [network for network in networks if ipaddress.IPv4Address(address) in network and network.num_addresses >= 16]
    require(eligible, "LAN namespace probe needs at least 16 private addresses")
    allowed = str(eligible[0].broadcast_address - 2)
    if allowed == address:
        allowed = str(eligible[0].broadcast_address - 3)
    root_ip, outside = "198.18.254.1", "198.18.254.2"
    require(not any(ipaddress.IPv4Address(outside) in network for network in networks), "outside QA address is allowed")
    namespace = "felweb-" + secrets.token_hex(3)
    root_link, guest_link = namespace + "r", namespace + "g"
    created_ns = created_link = created_route = False
    def probe(source, http):
        data = json.dumps({"target": address, "source": source, "domain": domain, "http": http}).encode()
        _, raw = run(["/usr/sbin/ip", "netns", "exec", namespace, "/usr/bin/python3", "-I", "-c", HTTP_PROBE], stdin=data, timeout=12)
        return unique_json(raw)
    try:
        run(["/usr/sbin/ip", "netns", "add", namespace]); created_ns = True
        run(["/usr/sbin/ip", "link", "add", root_link, "type", "veth", "peer", "name", guest_link]); created_link = True
        run(["/usr/sbin/ip", "link", "set", guest_link, "netns", namespace])
        run(["/usr/sbin/ip", "address", "add", root_ip + "/30", "dev", root_link])
        run(["/usr/sbin/ip", "link", "set", root_link, "up"])
        for args in (["link", "set", "lo", "up"], ["address", "add", outside + "/30", "dev", guest_link],
                     ["link", "set", guest_link, "up"], ["address", "add", allowed + "/32", "dev", "lo"],
                     ["route", "add", "default", "via", root_ip]):
            run(["/usr/sbin/ip", "-n", namespace, *args])
        run(["/usr/sbin/ip", "route", "add", allowed + "/32", "via", outside, "dev", root_link]); created_route = True
        permitted = probe(allowed, True)
        denied = probe(outside, False)
        require(permitted.get("connected") is True and permitted.get("status") == 200 and permitted.get("marker") == marker,
                "allowed LAN peer cannot read the real site")
        require(denied == {"connected": False}, "outside-CIDR peer can open the web port")
    finally:
        failures = []
        operations = []
        if created_route:
            operations.append((["/usr/sbin/ip", "route", "del", allowed + "/32", "via", outside, "dev", root_link], (0, 2)))
        if created_link:
            operations.append((["/usr/sbin/ip", "link", "del", root_link], (0, 1)))
        if created_ns:
            operations.append((["/usr/sbin/ip", "netns", "del", namespace], (0, 1)))
        for arguments, codes in operations:
            try:
                run(arguments, codes=codes, cleanup=True)
            except Exception:
                failures.append(True)
        require(not failures, "temporary QA network cleanup failed")


def managed_state():
    if not os.path.lexists(MANAGED):
        return {"sites": [], "owners": [], "databases": []}
    value = unique_json(read_file(MANAGED, modes=(0o600,), maximum=1024 * 1024))
    require(set(value) <= {"sites", "owners", "databases"}, "unexpected managed-state schema")
    for key in ("sites", "owners", "databases"):
        value[key] = value.get(key) or []
        require(isinstance(value[key], list), "invalid managed-state collection")
    return value


def owner_identity(item):
    account = pwd.getpwnam(item["owner"])
    web = pwd.getpwnam("felice-web")
    require(0 < account.pw_uid < 1000 and 0 < account.pw_gid < 1000
            and account.pw_shell == "/usr/sbin/nologin"
            and account.pw_dir == "/srv/felice/owners/" + item["owner"]
            and account.pw_gid != web.pw_gid and set(os.getgrouplist(item["owner"], account.pw_gid)) == {account.pw_gid},
            "site account is not an isolated non-login system user")
    return account.pw_uid, account.pw_gid


def site_paths(item, *, php=True):
    uid, gid = owner_identity(item)
    web = pwd.getpwnam("felice-web")
    domain = SITES / item["domain"]
    for target, expected_uid, expected_gid, mode in ((domain, 0, None, 0o751),
                                                    (domain / "public", uid, web.pw_gid, 0o2750)):
        trusted_parents(target, (0, uid))
        info = target.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == expected_uid
                and (expected_gid is None or info.st_gid == expected_gid) and stat.S_IMODE(info.st_mode) == mode,
                "site directory permissions differ from the hosting contract")
    read_file(HOSTING / "sites.d" / ("felice-" + item["domain"] + ".conf"), modes=(0o644,))
    if php:
        read_file(HOSTING / "pools.d" / ("felice-" + item["id"] + ".conf"), modes=(0o644,))
        session = SESSIONS / item["id"]
        trusted_parents(session)
        info = session.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == uid and info.st_gid == gid
                and stat.S_IMODE(info.st_mode) == 0o700, "site PHP sessions are not private")
        channel = RUNTIME / ("felice-" + item["id"] + ".sock")
        trusted_parents(channel)
        info = channel.lstat()
        require(stat.S_ISSOCK(info.st_mode) and info.st_uid == web.pw_uid and info.st_gid == web.pw_gid
                and stat.S_IMODE(info.st_mode) == 0o660, "site FPM socket permissions differ")


PHP_FIXTURE = r'''<?php
declare(strict_types=1);
header('Content-Type: application/json');
try {
    $cfg = json_decode(file_get_contents(__DIR__ . '/../qa-database.json'), true, 16, JSON_THROW_ON_ERROR);
    mysqli_report(MYSQLI_REPORT_ERROR | MYSQLI_REPORT_STRICT);
    $db = new mysqli('127.0.0.1', $cfg['db_user'], $cfg['password'], $cfg['db'], 3306);
    $db->set_charset('utf8mb4');
    $row = $db->query('SELECT marker FROM qa_probe WHERE id = 1')->fetch_row();
    $who = $db->query('SELECT CURRENT_USER()')->fetch_row();
    echo json_encode([
        'schema' => 1, 'marker' => $cfg['marker'], 'php_version' => PHP_VERSION, 'sapi' => PHP_SAPI,
        'uid' => posix_geteuid(), 'gid' => posix_getegid(), 'groups' => posix_getgroups(), 'pid' => getmypid(),
        'own_read' => @file_get_contents(__DIR__ . '/qa-private.txt') === $cfg['marker'],
        'other_read_denied' => @file_get_contents($cfg['other_private']) === false,
        'core_read_denied' => @file_get_contents('/etc/felice-panel/config.json') === false,
        'db_marker' => $row[0], 'db_user' => $who[0],
        'ini' => php_ini_loaded_file(), 'session_path' => ini_get('session.save_path'),
        'memory_limit' => ini_get('memory_limit')
    ], JSON_THROW_ON_ERROR);
    $db->close();
} catch (Throwable $e) {
    http_response_code(500);
    echo '{"schema":1,"status":"qa_application_failed"}';
}
'''


def write_application(item, other, password, marker):
    uid, gid = owner_identity(item)
    web_gid = pwd.getpwnam("felice-web").pw_gid
    public = SITES / item["domain"] / "public"
    configuration = {"db": item["db"], "db_user": item["db_user"], "password": password, "marker": marker,
                     "other_private": str(SITES / other["domain"] / "public/qa-private.txt")}
    write_new(public.parent / "qa-database.json", json.dumps(configuration, sort_keys=True).encode(), uid=uid, gid=gid)
    write_new(public / "qa-private.txt", marker.encode(), uid=uid, gid=gid)
    for name, body in (("qa.txt", marker.encode()), ("qa-check.php", PHP_FIXTURE.encode()),
                       (".qa-hidden", b"fixture only"), ("config.php", b"<?php echo 'must not be served';")):
        write_new(public / name, body, uid=uid, gid=web_gid, mode=0o640)


def database_password(item):
    uid, _ = owner_identity(item)
    value = unique_json(read_file(SITES / item["domain"] / "qa-database.json", owners=(0, uid), modes=(0o600,)))
    password = value.get("password")
    require(value.get("db") == item["db"] and value.get("db_user") == item["db_user"]
            and isinstance(password, str) and re.fullmatch(r"[A-Za-z0-9_-]{36}", password), "invalid private QA database fixture")
    return password


def application_sql(item, password, query, *, denied=False):
    require(re.fullmatch(r"fpdb_[a-f0-9]{12}", item["db"]) and re.fullmatch(r"fpu_[a-f0-9]{12}", item["db_user"])
            and re.fullmatch(r"[A-Za-z0-9_-]{36}", password), "invalid QA database identity")
    require(isinstance(query, str) and len(query) <= 4096, "invalid QA database query")
    options = QA_ROOT / ("client-" + secrets.token_hex(8) + ".cnf")
    body = ("[client]\nuser=" + item["db_user"] + "\npassword=" + password
            + "\nprotocol=tcp\nhost=127.0.0.1\nport=3306\n").encode()
    write_new(options, body)
    try:
        code, raw = run(["/usr/bin/mariadb", "--defaults-file=" + str(options), "--connect-timeout=5", "--batch", "--raw",
                         "--skip-column-names", "--skip-reconnect", "--default-character-set=utf8mb4", "--database=" + item["db"]],
                        stdin=query.encode(), codes=(0, 1))
        if denied:
            require(code == 1 and re.search(rb"(?m)^ERROR (?:1044|1142) \([A-Z0-9]{5}\)", raw),
                    "site SQL user did not receive an access-denied result")
            return None
        require(code == 0, "site SQL account could not operate its own database")
        return raw.decode("utf-8").strip()
    finally:
        options.unlink()


def verify_databases(items, markers, *, create=False):
    if create:
        for item, marker in zip(items, markers):
            application_sql(item, database_password(item), "CREATE TABLE qa_probe (id INT PRIMARY KEY, marker VARCHAR(64) NOT NULL);"
                            + "INSERT INTO qa_probe VALUES (1, '" + marker + "');")
    for item, other, marker in ((items[0], items[1], markers[0]), (items[1], items[0], markers[1])):
        password = database_password(item)
        result = application_sql(item, password, "SELECT CURRENT_USER(), DATABASE(), @@port; SELECT marker FROM qa_probe WHERE id=1;")
        require(result == item["db_user"] + "@127.0.0.1\t" + item["db"] + "\t3306\n" + marker,
                "site SQL identity or persisted marker differs")
        application_sql(item, password, "SELECT marker FROM `" + other["db"] + "`.qa_probe;", denied=True)
        application_sql(item, password, "SELECT User FROM mysql.user LIMIT 1;", denied=True)
        # Both real application tables already exist before the unauthorized
        # reads. A missing table or a malformed SQL query is not a denied pass.


def parse_proc(raw, cgroup):
    require(len(raw) <= 16384 and len(cgroup) <= 16384, "oversized process status")
    def values(label, count=None):
        match = re.findall(rb"^" + label + rb":[ \t]*([0-9 \t]*)$", raw, re.MULTILINE)
        require(len(match) == 1, "process credentials are missing or ambiguous")
        result = tuple(map(int, match[0].split()))
        require(count is None or len(result) == count, "invalid process credential count")
        return result
    lines = cgroup.decode("ascii").splitlines()
    require(len(lines) == 1 and lines[0].startswith("0::/system.slice/"), "unexpected process cgroup")
    return values(b"Uid", 4), values(b"Gid", 4), set(values(b"Groups")), lines[0][3:]


def proc_credentials(pid):
    require(type(pid) is int and 1 < pid < 2**31, "invalid process identity")
    try:
        with (PROC / str(pid) / "status").open("rb") as stream:
            status = stream.read(16385)
        with (PROC / str(pid) / "cgroup").open("rb") as stream:
            cgroup = stream.read(16385)
    except FileNotFoundError:
        return None
    return parse_proc(status, cgroup)


def php_response(raw, item, marker):
    value = unique_json(raw)
    uid, gid = owner_identity(item)
    expected = {"schema", "marker", "php_version", "sapi", "uid", "gid", "groups", "pid", "own_read",
                "other_read_denied", "core_read_denied", "db_marker", "db_user", "ini", "session_path", "memory_limit"}
    require(set(value) == expected and value.get("schema") == 1
            and value.get("marker") == marker and value.get("db_marker") == marker
            and value.get("sapi") == "fpm-fcgi" and isinstance(value.get("php_version"), str)
            and re.fullmatch(r"8\.4\.[0-9]+(?:[A-Za-z0-9.\-+]*)", value["php_version"]), "real site PHP health failed")
    require(type(value.get("uid")) is int and value["uid"] == uid and type(value.get("gid")) is int and value["gid"] == gid
            and isinstance(value.get("groups"), list) and all(type(v) is int for v in value["groups"])
            and set(value["groups"]) == {gid}, "PHP response has the wrong site credentials")
    require(value.get("own_read") is True and value.get("other_read_denied") is True and value.get("core_read_denied") is True,
            "PHP file-access boundaries failed")
    require(value.get("db_user") == item["db_user"] + "@127.0.0.1" and value.get("ini") == str(HOSTING / "php.ini")
            and value.get("session_path") == str(SESSIONS / item["id"]) and value.get("memory_limit") == "256M", "PHP pool configuration differs")
    require(type(value.get("pid")) is int and 1 < value["pid"] < 2**31, "PHP did not return a process identity")
    return value["pid"]


def verify_workers(items, response_pids):
    web = pwd.getpwnam("felice-web")
    health = pwd.getpwnam("felice-php")
    masters = service_pids(WEB_UNITS)
    allowed_pools = {"felice-" + item["id"]: owner_identity(item) for item in items}
    allowed_pools["felice-health"] = (health.pw_uid, health.pw_gid)
    seen = set()
    nginx_workers = 0
    owned = set(masters.values())
    for index, entry in enumerate(PROC.iterdir()):
        require(index <= 32768, "process inventory exceeds QA bound")
        if not entry.name.isdecimal():
            continue
        try:
            executable = Path(os.readlink(entry / "exe").removesuffix(" (deleted)")).name
        except FileNotFoundError:
            continue
        if executable != "nginx" and not re.fullmatch(r"php-fpm[0-9.]*", executable):
            continue
        pid = int(entry.name)
        identity = proc_credentials(pid)
        if identity is None:
            continue
        unit = WEB_UNITS[0] if executable == "nginx" else WEB_UNITS[1]
        require(executable in ("nginx", "php-fpm8.4") and identity[3] == "/system.slice/" + unit, "foreign web process is running")
        owned.add(pid)
        if pid == masters[unit]:
            require(identity[0] == (0,) * 4 and identity[1] == (web.pw_gid,) * 4, "web master has unexpected credentials")
            continue
        if unit == WEB_UNITS[0]:
            expected_uid, expected_gid = web.pw_uid, web.pw_gid
            nginx_workers += 1
        else:
            try:
                with (entry / "cmdline").open("rb") as stream:
                    title = stream.read(4097).replace(b"\0", b" ").strip()
            except FileNotFoundError:
                continue
            require(len(title) <= 4096, "oversized PHP process title")
            match = re.fullmatch(rb"php-fpm: pool ([a-z0-9-]+)", title)
            require(match is not None and match[1].decode() in allowed_pools, "PHP worker belongs to an unknown pool")
            expected_uid, expected_gid = allowed_pools[match[1].decode()]
            seen.add(pid)
        require(identity[0] == (expected_uid,) * 4 and identity[1] == (expected_gid,) * 4
                and identity[2] == {expected_gid}, "real web worker credentials or supplementary groups differ")
    require(nginx_workers > 0 and set(response_pids) <= seen, "site response workers were not observed in procfs")
    return owned


def listener_contract(address, owned):
    _, raw = run(["/usr/bin/ss", "-H", "-ltnp"])
    listeners = []
    for line in raw.decode("utf-8").splitlines():
        fields = line.split()
        require(len(fields) >= 5, "invalid TCP listener inventory")
        pids = {int(value) for value in re.findall(r"pid=(\d+)", line)}
        if pids & owned:
            listeners.append(fields[3])
    require(listeners and set(listeners) == {address + ":80"}, "hosting listens beyond its one LAN HTTP endpoint")


def verify_sites(address, items, markers):
    response_pids = []
    for item, marker in zip(items, markers):
        site_paths(item)
        status, body = http_site(address, item["domain"], "/qa.txt")
        require(status == 200 and body == marker.encode(), "real static response differs")
        for path in ("/qa-private.txt", "/.qa-hidden", "/config.php"):
            status, body = http_site(address, item["domain"], path)
            require(status == 403 and marker.encode() not in body, "private/config file is exposed through HTTP")
        status, body = http_site(address, item["domain"], "/qa-check.php")
        require(status == 200, "real PHP site did not answer successfully")
        response_pids.append(php_response(body, item, marker))
    status, _ = http_site(address, "unmatched.qa.test", "/qa.txt")
    require(status == 421, "unknown Host was accepted by a managed site")
    owned = verify_workers(items, response_pids)
    listener_contract(address, owned)


def verify_managed(items):
    state = managed_state()
    require(len(state["owners"]) == len(state["sites"]) == len(state["databases"]) == 2, "managed QA resources differ")
    for item in items:
        uid, gid = owner_identity(item)
        owners = [x for x in state["owners"] if x.get("name") == item["owner"]]
        sites = [x for x in state["sites"] if x.get("domain") == item["domain"]]
        databases = [x for x in state["databases"] if x.get("site") == item["domain"]]
        require(len(owners) == len(sites) == len(databases) == 1
                and owners[0].get("uid") == str(uid) and owners[0].get("gid") == str(gid) and owners[0].get("environment") == "test"
                and sites[0].get("owner") == item["owner"] and sites[0].get("php") is True and sites[0].get("memory") == 256
                and sites[0].get("environment") == "test" and sites[0].get("tls") is False
                and databases[0].get("name") == item["db"] and databases[0].get("user") == item["db_user"], "panel registry differs from created resources")


def fixture_snapshots(items):
    result = {"managed": file_snapshot(MANAGED)}
    for item in items:
        uid, _ = owner_identity(item)
        for relative in ("qa-database.json", "public/qa-private.txt", "public/qa.txt", "public/qa-check.php", "public/.qa-hidden", "public/config.php"):
            path = SITES / item["domain"] / relative
            result[str(path)] = file_snapshot(path, (0, uid))
        for path in (HOSTING / "sites.d" / ("felice-" + item["domain"] + ".conf"),
                     HOSTING / "pools.d" / ("felice-" + item["id"] + ".conf")):
            result[str(path)] = file_snapshot(path)
    return result


def boot_id():
    value = (PROC / "sys/kernel/random/boot_id").read_text().strip()
    require(re.fullmatch(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", value), "invalid boot identity")
    return value


def different_boot(previous, current):
    pattern = r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
    require(isinstance(previous, str) and isinstance(current, str)
            and re.fullmatch(pattern, previous) and re.fullmatch(pattern, current) and previous != current,
            "reboot continuation requires a different valid kernel boot identity")


def verify_debian_sites(browser, *, disposable_vm=False, progress=None, after_reboot=False):
    """Use real HTTP forms. Reboot continuation rechecks, never recreates users/DBs."""
    global DEADLINE
    require(disposable_vm is True and os.geteuid() == 0, "sites acceptance requires an explicitly disposable root VM")
    require(type(after_reboot) is bool and browser is not None
            and all(callable(getattr(browser, name, None)) for name in ("request", "session", "assert_authenticated")),
            "sites acceptance requires the existing authenticated Browser")
    previous_deadline = DEADLINE
    DEADLINE = time.monotonic() + 600
    emit = progress or (lambda value: None)
    phase = "baseline"
    try:
        require(b"ID=debian" in read_file(Path("/usr/lib/os-release"))
                and b'VERSION_ID="13"' in read_file(Path("/usr/lib/os-release")), "sites acceptance requires Debian 13")
        _, architecture = run(["/usr/bin/dpkg", "--print-architecture"])
        require(architecture.strip() == b"amd64", "sites acceptance requires amd64")
        address, cidrs = panel_network(browser)
        cookie = browser.session()
        require(isinstance(cookie, str) and re.fullmatch(r"[A-Za-z0-9_-]{43}", cookie), "expected the existing session cookie")
        assert_browser(browser, cookie)
        for provider in ("hosting", "mariadb"):
            receipt = unique_json(read_file(PROVIDERS / provider / "v1/receipt.json", modes=(0o600,)))
            require(receipt.get("provider") == provider and receipt.get("status") == "installed"
                    and receipt.get("phase") == "complete" and receipt.get("platform") == "debian:13",
                    "required signed provider is not installed")
        core = core_snapshot()
        processes = service_pids(CORE_UNITS)
        foreign_firewall = firewall_snapshot(without_hosting=True)
        if after_reboot:
            phase = "reboot-continuation"
            info = QA_ROOT.lstat()
            require(stat.S_ISDIR(info.st_mode) and info.st_uid == info.st_gid == 0
                    and stat.S_IMODE(info.st_mode) == 0o700, "reboot fixture directory is not private")
            fixture = unique_json(read_file(FIXTURE, modes=(0o600,), maximum=65536))
            require(set(fixture) == {"schema", "kind", "token", "boot_id", "core", "network", "foreign_firewall", "files", "session_sha256"},
                    "unexpected reboot fixture fields")
            different_boot(fixture.get("boot_id"), boot_id())
            require(fixture.get("schema") == 1 and fixture.get("kind") == "felice-disposable-sites/v1"
                    and fixture.get("core") == core
                    and fixture.get("network") == {"address": address, "cidrs": cidrs}
                    and fixture.get("session_sha256") == hashlib.sha256(cookie.encode()).hexdigest()
                    and fixture.get("foreign_firewall") == foreign_firewall, "reboot fixture or preserved core differs")
            token = fixture.get("token")
            items = identities(token)
            markers = ["felice-sites-" + token + "-a", "felice-sites-" + token + "-b"]
            require(fixture.get("files") == fixture_snapshots(items), "site files changed across reboot")
            emit("Verify existing LAN sites, pool identities and SQL isolation after real reboot")
        else:
            state = managed_state()
            require(not any(state.values()), "site acceptance requires an empty managed-site registry")
            require(not os.path.lexists(QA_ROOT), "QA site fixture already exists; use the reboot continuation only")
            trusted_parents(QA_ROOT)
            QA_ROOT.mkdir(mode=0o700)
            os.chown(QA_ROOT, 0, 0)
            os.chmod(QA_ROOT, 0o700)
            token = secrets.token_hex(4)
            items = identities(token)
            markers = ["felice-sites-" + token + "-a", "felice-sites-" + token + "-b"]
            phase = "panel-site-actions"
            emit("Create two isolated owners and static/PHP sites using real panel forms")
            for index, item in enumerate(items):
                require(not os.path.lexists(SITES / item["domain"]), "QA domain directory already exists")
                try:
                    pwd.getpwnam(item["owner"])
                except KeyError:
                    pass
                else:
                    raise Failure("QA account already exists")
                panel_action(browser, "site_owner_create", {"owner": item["owner"], "environment": "test"})
                panel_action(browser, "site_create", {"domain": item["domain"], "owner": item["owner"], "environment": "test",
                                                     "php": "yes" if index else "no", "memory": "256"})
                site_paths(item, php=bool(index))
            phase = "panel-database-actions"
            emit("Create site databases through the panel and keep one-time credentials private")
            passwords = [panel_action(browser, "db_create", {"domain": item["domain"]}) for item in items]
            for index, item in enumerate(items):
                write_application(item, items[1-index], passwords[index], markers[index])
            del passwords
            verify_databases(items, markers, create=True)
            status, raw = http_site(address, items[0]["domain"], "/qa.txt")
            require(status == 200 and raw == markers[0].encode(), "initial static site did not serve its fixture")
            status, raw = http_site(address, items[0]["domain"], "/qa-check.php")
            require(status == 403 and b"<?php" not in raw, "disabled PHP leaked or executed source")
            panel_action(browser, "site_php", {"domain": items[0]["domain"], "php": "yes", "memory": "256"})
        phase = "live-sites"
        emit("Verify real PHP workers, owner file boundaries, SQL grants and LAN packet filtering")
        verify_managed(items)
        verify_databases(items, markers)
        verify_sites(address, items, markers)
        firewall_contract(address, cidrs)
        namespace_probe(address, cidrs, items[0]["domain"], markers[0])
        firewall = firewall_snapshot()
        files = fixture_snapshots(items)
        if not after_reboot:
            phase = "panel-service-restarts"
            emit("Restart PHP and Nginx through the panel while keeping the core session")
            before = service_pids(WEB_UNITS)
            for alias in ("php-fpm", "nginx"):
                panel_action(browser, "service_restart", {"service": alias, "confirm": "RESTART", "tab": "services"})
                assert_browser(browser, cookie)
            after = service_pids(WEB_UNITS)
            require(all(before[unit] != after[unit] for unit in WEB_UNITS), "panel restart did not replace web service processes")
            verify_sites(address, items, markers)
            verify_databases(items, markers)
            firewall_contract(address, cidrs)
            require(firewall_snapshot() == firewall and fixture_snapshots(items) == files, "restart changed site data or firewall policy")
        phase = "preserved-core"
        assert_browser(browser, cookie)
        require(core_snapshot() == core and service_pids(CORE_UNITS) == processes
                and firewall_snapshot(without_hosting=True) == foreign_firewall, "site work changed unrelated core state or firewall")
        if not after_reboot:
            fixture = {"schema": 1, "kind": "felice-disposable-sites/v1", "token": token, "boot_id": boot_id(),
                       "core": core, "network": {"address": address, "cidrs": cidrs}, "foreign_firewall": foreign_firewall,
                       "files": files, "session_sha256": hashlib.sha256(cookie.encode()).hexdigest()}
            write_new(FIXTURE, json.dumps(fixture, sort_keys=True).encode())
        return {"status": "passed", "scope": "real disposable Debian LAN sites and per-site MariaDB accounts",
                "owner_and_site_forms": not after_reboot, "static_and_php_responses": True, "php_toggle_from_static": not after_reboot,
                "pool_uid_gid_groups": True, "private_files_denied": True, "database_form": not after_reboot, "database_isolation": True,
                "lan_packet_filter": True, "same_session_and_core": True, "panel_service_restarts": not after_reboot,
                "actual_reboot_verified": after_reboot, "backup_restore_verified": False, "donor_migration_verified": False,
                "power_loss_verified": False}
    except Exception as error:
        # Never pass raw HTML, SQL errors, exception arguments or private file
        # contents to the parent/public log, even when a library error occurs.
        code = str(error) if isinstance(error, Failure) else type(error).__name__
        require(len(code) <= 200 and not any(ord(ch) < 32 for ch in code), "unsafe acceptance diagnostic")
        raise Failure("sites acceptance failed at " + phase + ": " + code) from None
    finally:
        DEADLINE = previous_deadline
