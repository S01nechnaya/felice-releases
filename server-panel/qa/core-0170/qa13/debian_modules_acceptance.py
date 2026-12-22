#!/usr/bin/python3
"""Real signed-module and native-Gitea acceptance inside a disposable VM.

Called with the already authenticated Browser from debian_core_acceptance.py.
It uses the panel's HTTP forms, upload endpoint, jobs and extension controls;
it does not write the registry or call provider installers behind the panel.
Synthetic credentials never enter a command argument, report or CI artifact.
This is a destructive QA helper, not a production administration command.
"""

import base64
import contextlib
import grp
import hashlib
from html.parser import HTMLParser
import http.cookiejar
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import types
import urllib.error
import urllib.parse
import urllib.request


CERT = Path("/etc/felice-panel/tls/cert.pem")
REGISTRY = Path("/var/lib/felice-root/extensions/v1/state.json")
CORE_CONFIG = Path("/etc/felice-panel/config.json")
MFA_STATE = Path("/var/lib/felice-panel/runtime/mfa-state.json")
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "HOME": "/root"}
VERSIONS = {"mariadb": "0.1.0-debian13", "gitea": "0.17.0-debian13",
            "hosting": "0.1.0-debian13", "migration": "0.1.0-debian13"}
PROVIDER_UNITS = {"mariadb": ("felice-mariadb.service",), "gitea": ("felice-gitea.service",),
                  "hosting": ("felice-nginx.service", "felice-php.service"), "migration": ()}
QA_HELPERS = {"hosting": ("debian_hosting_acceptance.py", "verify_hosting", "core_session_preserved"),
              "sites": ("debian_sites_acceptance.py", "verify_debian_sites", "same_session_and_core")}
MAX_REPLY = 4 * 1024 * 1024


class Failure(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise Failure(message)


def unique_json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, "duplicate JSON key in QA input or HTTP response")
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=pairs)


def read_file(path, maximum, *, private=True, owner=0):
    path = Path(path)
    for parent in path.parents:
        info = parent.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid in (0, owner) and not info.st_mode & 0o022,
                "QA input has an untrusted ancestor")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == owner
                and not info.st_mode & (0o077 if private else 0o022) and info.st_size <= maximum,
                "QA input is not a protected bounded regular file")
        raw = stream.read(maximum + 1)
    require(len(raw) <= maximum, "QA input exceeded its bound while reading")
    return raw


def run(argv, *, env=None, cwd=None, timeout=60, codes=(0,)):
    completed = subprocess.run(argv, env=env or ENV, cwd=cwd, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout, check=False)
    require(len(completed.stdout) + len(completed.stderr) <= MAX_REPLY, "QA subprocess exceeded its output bound")
    require(completed.returncode in codes, "QA command failed: " + Path(argv[0]).name)
    return completed.returncode, completed.stdout


def state(unit):
    require(unit in {"felice-panel.service", "felice-agent.service", "felice-gitea.service", "felice-mariadb.service",
                     "felice-nginx.service", "felice-php.service"},
            "unknown QA service")
    _, raw = run(["/usr/bin/systemctl", "show", "--no-pager", "--property=ActiveState", unit])
    return raw.decode().strip() == "ActiveState=active"


def response(browser, path, *, data=None, headers=None, method=None, timeout=30):
    require(path.startswith("/") and not path.startswith("//") and "\\" not in path
            and not any(ord(c) < 32 for c in path), "QA request left the local panel")
    request_headers = {"Origin": browser.origin, "Sec-Fetch-Site": "same-origin"}
    request_headers.update(headers or {})
    request = urllib.request.Request(browser.origin + path, data=data, method=method, headers=request_headers)
    try:
        reply = browser.opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as error:
        reply = error
    with reply:
        raw = reply.read(MAX_REPLY + 1)
        require(len(raw) <= MAX_REPLY, "QA HTTP response exceeded its bound")
        return reply.status, reply.headers, raw


class Forms(HTMLParser):
    """Read the actual server-rendered forms; never execute returned scripts."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.forms = []
        self.current = None
        self.token_depth = 0
        self.tokens = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "form":
            require(self.current is None, "nested HTML form in QA response")
            self.current = {"action": attributes.get("action", ""),
                            "method": attributes.get("method", "get").lower(), "fields": {}}
            self.forms.append(self.current)
        if tag == "input" and self.current is not None and attributes.get("name") and "disabled" not in attributes:
            kind = attributes.get("type", "text").lower()
            if kind in {"submit", "button", "file"} or kind in {"checkbox", "radio"} and "checked" not in attributes:
                return
            name = attributes["name"]
            require(name not in self.current["fields"], "duplicate form field in QA response")
            self.current["fields"][name] = attributes.get("value", "on" if kind in {"checkbox", "radio"} else "")
        if tag == "code" and attributes.get("id") == "new-access-token-value":
            self.token_depth += 1
            self.tokens.append("")

    def handle_endtag(self, tag):
        if tag == "form":
            self.current = None
        if tag == "code" and self.token_depth:
            self.token_depth -= 1

    def handle_data(self, data):
        if self.token_depth:
            self.tokens[-1] += data

    @classmethod
    def parse(cls, raw):
        parser = cls()
        parser.feed(raw.decode("utf-8"))
        parser.close()
        return parser

    def one(self, *, action=None, field=None, value=None):
        matches = [f for f in self.forms if f["method"] == "post"
                   and (action is None or f["action"] == action)
                   and (field is None or field in f["fields"] and (value is None or f["fields"][field] == value))]
        require(len(matches) == 1, "expected one concrete HTML form")
        return dict(matches[0]["fields"]), matches[0]["action"]


def form_page(browser, path):
    code, _, raw = response(browser, path)
    require(code == 200, "expected panel or native application form is unavailable")
    return Forms.parse(raw), raw


def post_form(browser, path, form, *, fetch=False):
    headers = {"Content-Type": "application/x-www-form-urlencoded"}
    if path == "/api/module-action":
        headers["Accept"] = "application/json"
    if fetch:
        headers["X-Gitea-Fetch-Action"] = "1"
    return response(browser, path, data=urllib.parse.urlencode(form).encode(), headers=headers, timeout=90)


def csrf_cookie(browser):
    values = [c.value for c in browser.cookies if c.name == "felice_csrf"]
    require(len(values) == 1 and len(values[0]) == 43, "module page did not issue one CSRF cookie")
    return values[0]


def fixture_packages(directory, *, include_helpers=False):
    root = Path(directory)
    require(root.is_absolute() and root.parent == Path("/root/qa"), "module fixtures must live in the private disposable QA directory")
    value = unique_json(read_file(root / "fixtures.json", 65536))
    require(isinstance(value, dict) and set(value) in ({"schema", "packages"}, {"schema", "packages", "helpers"}) and value["schema"] == 1,
            "unexpected module fixture schema")
    packages = value["packages"]
    require(isinstance(packages, dict) and {"mariadb", "gitea"} <= set(packages) <= set(VERSIONS)
            and ("migration" not in packages or "hosting" in packages), "unexpected signed provider fixture set")
    helpers = value.get("helpers", {})
    require(isinstance(helpers, dict) and set(helpers) == (set(QA_HELPERS) if "hosting" in packages else set()),
            "hosting fixtures require exact baseline and site helper pins")
    for name, spec in helpers.items():
        require(isinstance(spec, dict) and set(spec) == {"file", "sha256"} and spec["file"] == QA_HELPERS[name][0]
                and isinstance(spec["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", spec["sha256"]),
                "unexpected pinned provider acceptance helper")
    result = {}
    for name in ("mariadb", "hosting", "gitea", "migration"):
        if name not in packages:
            continue
        spec = packages[name]
        require(isinstance(spec, dict) and set(spec) == {"file", "sha256", "bytes", "version"}
                and spec["file"] == name + ".tar.gz" and spec["version"] == VERSIONS[name]
                and isinstance(spec["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", spec["sha256"])
                and type(spec["bytes"]) is int and 0 < spec["bytes"] <= 64 * 1024 * 1024,
                "unexpected signed module fixture metadata")
        raw = read_file(root / spec["file"], 64 * 1024 * 1024)
        require(len(raw) == spec["bytes"] and hashlib.sha256(raw).hexdigest() == spec["sha256"],
                "signed module fixture differs from workflow pin")
        result[name] = {**spec, "path": root / spec["file"]}
    return (result, helpers) if include_helpers else result


def provider_gate(name, spec, browser, *, progress=None, after_reboot=False):
    require(name in QA_HELPERS and (not after_reboot or name == "sites"), "unexpected provider QA callback")
    filename, callback, session_field = QA_HELPERS[name]
    path = Path(__file__).with_name(filename)
    raw = read_file(path, 128 * 1024)
    require(path.lstat().st_mode & 0o777 == 0o600 and hashlib.sha256(raw).hexdigest() == spec["sha256"],
            "provider QA helper differs from the frozen workflow pin")
    module_name = "felice_disposable_" + name + "_gate"
    require(module_name not in sys.modules, "provider QA callback is already loaded")
    module = types.ModuleType(module_name)
    module.__file__ = str(path)
    sys.modules[module_name] = module
    try:
        exec(compile(raw, str(path), "exec"), module.__dict__)
        arguments = {"disposable_vm": True, "progress": progress}
        if name == "sites":
            arguments["after_reboot"] = after_reboot
        try:
            report = getattr(module, callback)(browser, **arguments)
        except module.Failure as error:
            raise Failure(str(error)) from None
        require(isinstance(report, dict) and report.get("status") == "passed" and report.get(session_field) is True,
                "provider QA did not verify the existing core session")
        return report
    finally:
        sys.modules.pop(module_name, None)


def registry_record(module_id, *, installed, enabled, package_id=None, job_id=None):
    value = unique_json(read_file(REGISTRY, 1024 * 1024))
    records = [r for r in value.get("records", []) if r.get("descriptor", {}).get("id") == module_id]
    require(value.get("schema") == 1 and len(records) == 1, "module has no unique protected registry record")
    record = records[0]
    require(record.get("installed") is installed and record.get("enabled") is enabled,
            "installed/enabled state differs from the module lifecycle")
    require(record["descriptor"].get("version") == VERSIONS[module_id], "registry module version differs from signed fixture")
    if package_id is not None:
        require(record.get("proof") == {"package_id": package_id, "job_id": job_id}, "registry proof differs from the real HTTP job")
    return value["generation"]


def extension_form(browser, module_id, *, enable):
    forms, _ = form_page(browser, "/manage?tab=modules")
    fields, path = forms.one(action="/api/module-action", field="extension_id", value=module_id)
    operation = "module_extension_enable" if enable else "module_extension_disable"
    require(fields.get("action") == operation and fields.get("confirm") == module_id
            and re.fullmatch(r"[0-9]+", fields.get("expected_generation", "")), "extension form did not expose the expected transition")
    return fields, path


def set_enabled(browser, module_id, *, enable):
    fields, path = extension_form(browser, module_id, enable=enable)
    code, _, raw = post_form(browser, path, fields)
    try:
        value = unique_json(raw)
    except (ValueError, UnicodeError, Failure):
        value = None
    if code != 200 or not isinstance(value, dict) or value.get("ok") is not True:
        # A provider may return paths, SQL diagnostics or sensitive data in a
        # future error. Emit only this fixed classification, never raw replies.
        reason = extension_rejection_code(value)
        status = code if type(code) is int and 100 <= code <= 599 else 0
        name = module_id if module_id in VERSIONS else "unknown"
        raise Failure("extension transition was rejected: " + name + "; http=" + str(status) + "; reason=" + reason)
    registry_record(module_id, installed=True, enabled=enable)


def extension_rejection_code(value):
    if not isinstance(value, dict):
        return "invalid_reply"
    message = value.get("error")
    if not isinstance(message, str):
        return "unknown"
    known = {
        "Не подтверждены квитанция, закрытая конфигурация или состояние Debian-провайдера; данные сохранены": "provider_evidence",
        "extension registry changed; reload its current generation": "registry_generation",
        "an active or uncertain host operation blocks extension changes": "host_operation_busy",
        "Доказательство установки изменилось": "installation_proof",
        "декларация расширения не совпадает с подписанным пакетом": "signed_descriptor",
        "Агент не подтвердил результат. Обновите историю заданий перед повторной отправкой.": "agent_reply_unconfirmed",
        "Недействительная форма CSRF. Обновите страницу модулей.": "csrf",
        "Форма расширения устарела или содержит неверное подтверждение; обновите страницу": "stale_form",
        "Возможность отключена профилем панели": "core_policy",
    }
    return known.get(message, "unknown")


def install_module(browser, module_id, spec, progress):
    form_page(browser, "/manage?tab=modules")
    csrf = csrf_cookie(browser)
    raw = read_file(spec["path"], 64 * 1024 * 1024)
    code, _, body = response(browser, "/api/module-upload", data=raw,
                            headers={"Content-Type": "application/gzip", "X-CSRF-Token": csrf}, timeout=180)
    raw = None
    require(code == 201, "signed module upload or root verification failed")
    uploaded = unique_json(body)
    package = uploaded.get("modules", {}).get("package", {})
    package_id = package.get("id", "")
    require(uploaded.get("ok") is True and isinstance(package_id, str) and re.fullmatch(r"[0-9a-f]{64}", package_id)
            and package.get("module_id") == module_id and package.get("version") == VERSIONS[module_id],
            "root preview did not confirm the signed module")
    kind = "native_panel" if module_id == "gitea" else "none"
    require(package.get("parameters_contract") == {"schema": 1, "kind": kind}, "signed parameter contract differs from provider")
    forms, _ = form_page(browser, "/manage?tab=modules&package=" + package_id)
    fields, path = forms.one(action="/api/module-action", field="action", value="module_install")
    expected_fields = {"csrf", "action", "package_id", "request_id"}
    if module_id == "gitea":
        expected_fields.add("admin_email")
    require(set(fields) == expected_fields and fields["package_id"] == package_id,
            "module UI exposed fields outside its signed parameter kind")
    # Actual HTTP negative case: even an empty, caller-supplied LAN field is not
    # accepted for the none/native contract. The valid form remains unchanged.
    code, _, _ = post_form(browser, path, {**fields, "listen": ""})
    require(code == 400, "module accepted a forbidden caller-supplied endpoint field")
    code, _, body = post_form(browser, path, fields)
    require(code == 202, "signed module install was not admitted")
    job = unique_json(body).get("modules", {}).get("job", {})
    job_id = job.get("id", "")
    require(isinstance(job_id, str) and re.fullmatch(r"[0-9a-f]{32}", job_id), "module admission did not return a job")
    deadline, next_notice = time.monotonic() + 1800, 0
    seen = []
    while time.monotonic() < deadline:
        code, _, body = response(browser, "/api/module-status?job=" + job_id)
        require(code == 200, "module job status is unavailable")
        job = unique_json(body).get("job", {})
        require(job.get("id") == job_id and job.get("module_id") == module_id and job.get("package_id") == package_id,
                "module job identity changed")
        status, percent = job.get("state"), job.get("percent")
        require(status in {"queued", "running", "installed", "installed_with_warnings", "failed", "interrupted"}
                and type(percent) is int and 0 <= percent <= 100, "module progress is malformed")
        if not seen or seen[-1] != status:
            seen.append(status)
        if status in {"failed", "interrupted"}:
            # Never include arbitrary provider messages or credential details.
            stage = job.get("stage", "")
            stage = stage if isinstance(stage, str) and re.fullmatch(r"[a-z_]{1,40}", stage) else "unknown"
            raise Failure("signed " + module_id + " job stopped at " + stage)
        if status in {"installed", "installed_with_warnings"}:
            require(percent == 100, "installed module progress did not complete")
            break
        if time.monotonic() >= next_notice:
            progress("signed " + module_id + " installation is running; private worker output suppressed")
            next_notice = time.monotonic() + 30
        time.sleep(2)
    else:
        raise Failure("module installation exceeded its QA deadline")
    # moduleOverview reconciles the registry before its final job read. A
    # worker may finish between those two reads, so a first terminal response
    # can precede registry promotion. Start a new synchronous overview after
    # observing the durable terminal job; it must now reconcile that result.
    code, _, body = response(browser, "/api/module-status?job=" + job_id)
    confirmed = unique_json(body).get("job", {}) if code == 200 else {}
    require(confirmed.get("id") == job_id and confirmed.get("package_id") == package_id
            and confirmed.get("state") in {"installed", "installed_with_warnings"}
            and confirmed.get("percent") == 100,
            "completed module job did not survive registry reconciliation")
    registry_record(module_id, installed=True, enabled=False, package_id=package_id, job_id=job_id)
    set_enabled(browser, module_id, enable=True)
    return {"upload": "signed archive verified by root", "parameter_kind": kind,
            "forbidden_fields": "rejected before job admission", "states": seen,
            "installed": True, "enabled": True, "proof": "real package and job match protected registry"}


def wait_native(browser):
    for _ in range(60):
        try:
            code, _, raw = response(browser, "/gitea/user/settings/applications")
            if code == 200:
                parsed = Forms.parse(raw)
                parsed.one(action="/gitea/user/settings/applications", field="name")
                return parsed, raw
        except (OSError, urllib.error.URLError, Failure):
            pass
        time.sleep(1)
    raise Failure("native Gitea settings did not open with the existing panel session")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def isolated_browser(origin):
    class Client:
        pass
    client = Client()
    client.origin = origin
    client.cookies = http.cookiejar.CookieJar()
    client.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
        urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(CERT))),
        urllib.request.HTTPCookieProcessor(client.cookies), NoRedirect())
    return client


def git_roundtrip(browser, token, repository):
    require(re.fullmatch(r"[0-9a-f]{40}", token) is not None, "native application returned an unexpected PAT")
    require(re.fullmatch(r"qa-[0-9a-f]{16}", repository) is not None, "unexpected QA repository name")
    qa_root = Path("/root/qa")
    with tempfile.TemporaryDirectory(prefix="git-native-", dir=qa_root) as temporary:
        root = Path(temporary)
        token_path, askpass = root / "token", root / "askpass.py"
        token_path.write_text(token + "\n"); token_path.chmod(0o600)
        askpass.write_text("#!/usr/bin/python3\nimport sys\nfrom pathlib import Path\n"
                          "prompt = sys.argv[1] if len(sys.argv) == 2 else ''\n"
                          "if prompt.startswith('Username'): print('felice-admin')\n"
                          "elif prompt.startswith('Password'): print(Path(__file__).with_name('token').read_text().strip())\n"
                          "else: raise SystemExit(1)\n")
        askpass.chmod(0o700)
        env = {**ENV, "HOME": str(root), "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
               "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": str(askpass), "GIT_SSL_CAINFO": str(CERT)}
        url = browser.origin + "/gitea/felice-admin/" + repository + ".git"
        # No Cookie header, cookie file or panel session is supplied to Git.
        run(["/usr/bin/git", "-c", "credential.helper=", "clone", url, str(root / "first")], env=env, timeout=120)
        content = "FELICE disposable native Git acceptance " + secrets.token_hex(16) + "\n"
        (root / "first/QA.txt").write_text(content)
        run(["/usr/bin/git", "add", "QA.txt"], env=env, cwd=root / "first")
        run(["/usr/bin/git", "-c", "user.name=FELICE QA", "-c", "user.email=qa@felice.invalid",
             "commit", "-m", "Disposable native Git acceptance"], env=env, cwd=root / "first")
        run(["/usr/bin/git", "-c", "credential.helper=", "push", "origin", "HEAD:main"], env=env, cwd=root / "first", timeout=120)
        run(["/usr/bin/git", "-c", "credential.helper=", "clone", "--branch", "main", url, str(root / "second")], env=env, timeout=120)
        require((root / "second/QA.txt").read_text() == content, "clone after push returned different content")
        no_credentials = {k: v for k, v in env.items() if k != "GIT_ASKPASS"}
        code, _ = run(["/usr/bin/git", "-c", "credential.helper=", "ls-remote", url], env=no_credentials,
                      timeout=30, codes=(0, 128))
        require(code != 0, "private repository was readable without a Git credential")
    return "verified TLS; PAT-only clone, commit, push and second clone; anonymous access rejected"


def native_roundtrip(browser):
    forms, raw = wait_native(browser)
    fields, action = forms.one(action="/gitea/user/settings/applications", field="name")
    require(b"write:repository" in raw, "native application did not advertise repository token permission")
    fields.update({"name": "FELICE-disposable-" + secrets.token_hex(8), "scope-public-only": "", "scope-repository": "write:repository"})
    code, _, raw = post_form(browser, action, fields, fetch=True)
    require(code == 200, "native Gitea token form was rejected")
    tokens = Forms.parse(raw).tokens
    require(len(tokens) == 1 and re.fullmatch(r"[0-9a-f]{40}", tokens[0].strip()), "native Gitea did not return one access token")
    token = tokens[0].strip()
    try:
        forms, _ = form_page(browser, "/gitea/repo/create")
        fields, action = forms.one(action="/gitea/repo/create", field="repo_name")
        require(re.fullmatch(r"[1-9][0-9]*", fields.get("uid", "")), "native repository form lacks its SSO owner")
        repository = "qa-" + secrets.token_hex(8)
        fields.update({"repo_name": repository, "private": "on", "auto_init": "on", "readme": "Default",
                       "default_branch": "main", "object_format_name": "sha1"})
        code, headers, _ = post_form(browser, action, fields)
        require(code in (302, 303) and headers.get("Location", "").rstrip("/") == "/gitea/felice-admin/" + repository,
                "native Gitea repository creation did not reach its local repository")
        outsider = isolated_browser(browser.origin)
        code, _, _ = response(outsider, "/gitea/user/settings/applications")
        require(code == 401, "native settings accepted a browser without the panel session")
        authorization = "Basic " + base64.b64encode(("felice-admin:" + token).encode()).decode()
        code, _, _ = response(outsider, "/gitea/user/settings/applications", headers={"Authorization": authorization})
        require(code == 401, "Git PAT unexpectedly opened an interactive native settings route")
        code, _, _ = response(browser, "/gitea/repo/create", data=b"", headers={
            "Content-Type": "application/x-www-form-urlencoded", "Origin": "https://qa.invalid"})
        require(code == 403, "native POST accepted a foreign browser origin")
        return {"sso": "actual Gitea forms opened using the established panel session",
                "repository": "private repository created through native application form",
                "http_git": git_roundtrip(browser, token, repository),
                "route_boundary": "interactive native routes require panel session; foreign-origin POST rejected"}
    finally:
        token = authorization = tokens = None


def fault_isolation(browser, session):
    for unit in ("felice-gitea.service", "felice-mariadb.service"):
        try:
            run(["/usr/bin/systemctl", "stop", unit], timeout=120)
            require(not state(unit), "provider did not stop for fault-isolation acceptance")
            browser.assert_authenticated()
            require(browser.session() == session and state("felice-panel.service") and state("felice-agent.service"),
                    "provider outage damaged the core or established session")
        finally:
            run(["/usr/bin/systemctl", "start", unit], timeout=120)
            # Requires=MariaDB means explicitly stopping the database also
            # stops Gitea. Starting a dependency does not restart its consumers.
            if unit == "felice-mariadb.service":
                run(["/usr/bin/systemctl", "start", "felice-gitea.service"], timeout=120)
        wait_native(browser)
    return "core login/settings and same session survived each application service outage"


def native_process_isolation():
    account = pwd.getpwnam("felice-gitea")
    panel_gid = grp.getgrnam("felice-panel").gr_gid
    require(account.pw_uid != 0 and account.pw_gid != panel_gid
            and panel_gid not in os.getgrouplist("felice-gitea", account.pw_gid),
            "Gitea process account can read panel-group secrets")
    for path in ("/etc/felice-panel/config.json", "/var/lib/felice-root/git-service.json"):
        code, _ = run(["/usr/sbin/runuser", "-u", "felice-gitea", "--", "/usr/bin/test", "-r", path], codes=(0, 1))
        require(code == 1, "Gitea daemon account can read a protected core configuration")
    runtime = Path("/run/felice-gitea").lstat()
    socket = Path("/run/felice-gitea/gitea.sock").lstat()
    require(stat.S_ISDIR(runtime.st_mode) and runtime.st_uid == account.pw_uid and runtime.st_gid == panel_gid
            and stat.S_IMODE(runtime.st_mode) == 0o2750, "native Gitea runtime did not retain the shared-socket group")
    require(stat.S_ISSOCK(socket.st_mode) and socket.st_uid == account.pw_uid and socket.st_gid == panel_gid
            and stat.S_IMODE(socket.st_mode) == 0o660, "native Gitea Unix socket ownership differs from its fixed contract")
    _, raw = run(["/usr/bin/systemctl", "show", "--value", "--property=MainPID", "felice-gitea.service"])
    require(re.fullmatch(rb"[1-9][0-9]*\s*", raw), "native Gitea service has no main process")
    pid = int(raw)
    status = Path("/proc", str(pid), "status").read_bytes()
    for label, expected in ((b"Uid", account.pw_uid), (b"Gid", account.pw_gid)):
        value = re.search(rb"^" + label + rb":\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*$", status, re.M)
        require(value is not None and tuple(map(int, value.groups())) == (expected,) * 4,
                "running Gitea does not use its isolated daemon identity")
    groups = re.search(rb"^Groups:\s*([0-9 ]*)$", status, re.M)
    require(groups is not None and set(map(int, groups[1].split())).issubset({account.pw_gid}),
            "running Gitea inherited an unrelated supplementary group")
    _, listeners = run(["/usr/bin/ss", "-H", "-ltnp"])
    require(re.search(rb"\bpid=" + str(pid).encode() + rb"\b", listeners) is None,
            "native Gitea unexpectedly exposes its own TCP listener")
    return "daemon cannot read core secrets; exact shared Unix socket; no Gitea TCP listener"


def exercise_modules(directory, browser, *, disposable_vm=False, progress=None):
    require(disposable_vm and os.geteuid() == 0, "signed-module acceptance requires an explicitly disposable root VM")
    require(Path("/proc/1/comm").read_text().strip() == "systemd", "signed-module acceptance requires real systemd")
    os_release = Path("/etc/os-release").read_text()
    require('\nID=debian\n' in '\n' + os_release and '\nVERSION_ID="13"\n' in '\n' + os_release,
            "signed-module acceptance requires Debian 13")
    require(browser.origin == "https://192.168.0.10:8443", "unexpected disposable panel origin")
    progress = progress or (lambda message: None)
    packages, helpers = fixture_packages(directory, include_helpers=True)
    browser.assert_authenticated()
    session = browser.session()
    before = {str(path): hashlib.sha256(read_file(path, 1024 * 1024, private=False,
              owner=pwd.getpwnam("felice-panel").pw_uid if path == MFA_STATE else 0)).hexdigest()
              for path in (CORE_CONFIG, MFA_STATE)}
    report = {"schema": "felice-debian-signed-modules-acceptance/v1", "status": "running",
              "scope": "real signed provider module manager and native HTTPS Git", "checks": {}}
    for name in ("mariadb", "hosting", "gitea", "migration"):
        if name not in packages:
            continue
        progress("real HTTP upload and signed " + name + " module installation")
        report["checks"][name] = install_module(browser, name, packages[name], progress)
        browser.assert_authenticated()
        require(browser.session() == session and all(state(unit) for unit in PROVIDER_UNITS[name]),
                "installed provider or existing panel session is unavailable")
        if name == "hosting":
            report["checks"]["hosting_baseline"] = provider_gate("hosting", helpers["hosting"], browser, progress=progress)
    progress("native Gitea SSO, private repository and PAT-authenticated HTTPS Git")
    report["checks"]["native_gitea"] = native_roundtrip(browser)
    report["checks"]["native_process_isolation"] = native_process_isolation()
    fields, path = extension_form(browser, "mariadb", enable=False)
    code, _, _ = post_form(browser, path, fields)
    require(code == 400, "MariaDB management disabled while enabled Gitea still depends on it")
    registry_record("mariadb", installed=True, enabled=True)
    registry_record("gitea", installed=True, enabled=True)
    set_enabled(browser, "gitea", enable=False)
    code, _, _ = response(browser, "/gitea/user/settings/applications")
    require(code == 404 and state("felice-gitea.service"), "management disable failed to close the route or stopped the application")
    set_enabled(browser, "gitea", enable=True)
    wait_native(browser)
    report["checks"]["dependencies_and_disable"] = "dependency disable rejected; Gitea management toggle retained service and data"
    progress("application outages leave core and session available")
    report["checks"]["fault_isolation"] = fault_isolation(browser, session)
    native_process_isolation()
    if "migration" in packages:
        fields, path = extension_form(browser, "hosting", enable=False)
        code, _, _ = post_form(browser, path, fields)
        require(code == 400, "hosting management disabled while migration depends on it")
        registry_record("hosting", installed=True, enabled=True)
        set_enabled(browser, "migration", enable=False)
        browser.assert_authenticated()
        set_enabled(browser, "migration", enable=True)
        report["checks"]["migration_dependency_toggle"] = "verified metadata provider remains optional; hosting dependency enforced"
    if "hosting" in packages:
        report["checks"]["sites"] = provider_gate("sites", helpers["sites"], browser, progress=progress)
    for path in (CORE_CONFIG, MFA_STATE):
        after = hashlib.sha256(read_file(path, 1024 * 1024, private=False,
                    owner=pwd.getpwnam("felice-panel").pw_uid if path == MFA_STATE else 0)).hexdigest()
        require(before[str(path)] == after, "module work modified core authentication configuration or MFA state")
    browser.assert_authenticated()
    require(browser.session() == session, "module lifecycle replaced the established session")
    report["status"] = "passed"
    report["live_session_verified"] = True
    report["limitations"] = ["No production server or release feed changed", "No application upgrade, schema downgrade or power-loss test"]
    return report


def exercise_modules_after_reboot(directory, browser, *, disposable_vm=False, progress=None):
    require(disposable_vm and os.geteuid() == 0, "application reboot acceptance requires an explicitly disposable root VM")
    require(Path("/proc/1/comm").read_text().strip() == "systemd" and browser.origin == "https://192.168.0.10:8443",
            "unexpected application reboot QA environment")
    packages, helpers = fixture_packages(directory, include_helpers=True)
    browser.assert_authenticated()
    session = browser.session()
    for module_id in packages:
        registry_record(module_id, installed=True, enabled=True)
        require(all(state(unit) for unit in PROVIDER_UNITS[module_id]), "application service did not recover after real VM reboot")
    if progress:
        progress("native application and PAT Git roundtrip after actual Debian reboot")
    checks = {"process_isolation": native_process_isolation(), "native_gitea": native_roundtrip(browser)}
    if "hosting" in packages:
        checks["sites"] = provider_gate("sites", helpers["sites"], browser, progress=progress, after_reboot=True)
    browser.assert_authenticated()
    require(browser.session() == session, "application reboot acceptance replaced the existing session")
    return {"schema": "felice-debian-signed-modules-acceptance/v1", "status": "passed", "live_session_verified": True,
            "scope": "installed signed applications after a real reboot; boot identity checked by core harness", "checks": checks}
