#!/usr/bin/python3
"""FELICE Brainy inventory. Local inspection only. Python 3.6+, run with -I -B -S.
Output goes to stdout. Never evaluates PHP, connects to a DB, or invokes programs.
"""
import argparse
import collections
import errno
import json
import os
import re
import stat
import sys
import time

VERSION = "1.0"
ROOTS = ("/home/", "/srv/", "/var/www/", "/opt/", "/www/", "/usr/share/nginx/")
DIRFLAGS = os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_RDONLY
FILEFLAGS = os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_RDONLY
DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?")
PHP = re.compile(r"(?:^|[/_.:-])php(?:[-_]?fpm)?[-_/.]?([578])[._]?([0-9])(?:[^0-9]|$)", re.I)
MAX_CONFIG = 512 * 1024
MAX_SITES = 300


def domain(value):
    name = value.rstrip(".").lower()
    return name if 4 <= len(name) <= 253 and DOMAIN.fullmatch(name) and not name.endswith(".local") else None


def webroot(path):
    path = path.rstrip("/")
    if not path.startswith(ROOTS) or len(path) > 1024:
        return None
    if not all(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_+.-]{0,254}", part)
               for part in path.split("/")[1:]):
        return None
    return path


def php_version_hint(value):
    m = PHP.search(value)
    return ".".join(m.groups()) if m else None


def mounts_to_skip():
    # Ignore all foreign/network/automount subtrees, including nested bind mounts
    # inside docroots. A locally mounted web volume may itself be a docroot.
    skip, boundaries = set(), set()
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as f:
            for line in f:
                left, sep, right = line.partition(" - ")
                if not sep or len(left.split()) < 6:
                    continue
                path = re.sub(r"\\([0-7]{3})", lambda x: chr(int(x.group(1), 8)), left.split()[4])
                if path == "/":
                    continue
                boundaries.add(path)
                if right.split()[0] not in ("ext2","ext3","ext4","xfs","btrfs","zfs","tmpfs","overlay","f2fs"):
                    skip.add(path)
    except OSError:
        return None, None
    return skip, boundaries


class Reader:
    def __init__(self):
        self.skip, self.mounts = mounts_to_skip()
        self.warnings = collections.Counter()
        self.budget = 96 * 1024 * 1024
        self.end = time.monotonic() + 120.0

    def open(self, path, flags):
        if not path.startswith("/") or ".." in path.split("/") or self.skip is None:
            raise OSError(errno.EINVAL, "unsafe path")
        fd = os.open("/", DIRFLAGS)
        try:
            prefix = ""
            parts = path.strip("/").split("/")
            for pos, part in enumerate(parts):
                prefix += "/" + part
                if prefix in self.skip:
                    raise OSError(errno.EXDEV, "mount")
                child = os.open(part, flags if pos == len(parts)-1 else DIRFLAGS, dir_fd=fd)
                os.close(fd)
                fd = child
            return fd
        except BaseException:
            os.close(fd)
            raise

    def inspect(self, path):
        if self.skip is None or path in self.skip:
            return 0
        directory, name = os.path.split(path)
        try:
            fd = self.open(directory, DIRFLAGS)
            try:
                return os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode
            finally:
                os.close(fd)
        except OSError:
            return 0

    def read(self, path, head=False):
        if self.budget <= 0 or time.monotonic() > self.end:
            self.warnings["budget_exhausted"] += 1
            return ""
        if not stat.S_ISREG(self.inspect(path)):
            return ""
        try:
            with os.fdopen(self.open(path, FILEFLAGS), "rb") as f:
                info = os.fstat(f.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    self.warnings["not_unique_regular_file"] += 1
                    return ""
                raw = f.read(min(self.budget, 65536 if head else MAX_CONFIG + 1))
                self.budget -= len(raw)
                if len(raw) > MAX_CONFIG:
                    self.warnings["large_configs_skipped"] += 1
                    return ""
                return raw.decode("utf-8", "replace")
        except OSError:
            self.warnings["unreadable_files"] += 1
            return ""

    def entries(self, path, limit=2000):
        names = []
        try:
            fd = self.open(path, DIRFLAGS)
            try:
                with os.scandir("/proc/self/fd/%d" % fd) as iterator:
                    for entry in iterator:
                        if len(names) >= limit or time.monotonic() > self.end:
                            self.warnings["truncated_listing"] += 1
                            break
                        if path + "/" + entry.name in self.skip:
                            self.warnings["nonlocal_mount_skipped"] += 1
                            continue
                        try:
                            names.append((entry.name, entry.stat(follow_symlinks=False).st_mode))
                        except OSError:
                            self.warnings["unreadable_entries"] += 1
            finally:
                os.close(fd)
        except OSError as exc:
            if exc.errno not in (errno.ENOENT, errno.ENOTDIR):
                self.warnings["unreadable_directories"] += 1
        return sorted(names)

    def configs(self, base, depth=6):
        pending = [(base, 0)]
        seen = 0
        while pending:
            folder, level = pending.pop()
            for name, mode in self.entries(folder):
                if name.startswith(".") or name.endswith(("~", ".bak", ".orig", ".old", ".save", ".disabled")):
                    continue
                path = folder + "/" + name
                if stat.S_ISDIR(mode) and level < depth:
                    if name.lower() not in ("ssl", "certs", "keys", "private", "backup", "logs", "cache", "log"):
                        pending.append((path, level+1))
                elif stat.S_ISREG(mode) and (name.endswith((".conf", ".vhost", ".inc", ".cfg")) or
                        ("/sites-" in path and re.fullmatch(r"[\w.-]+", name) and not name.endswith((".key", ".pem", ".crt")))):
                    seen += 1
                    if seen > 2500 or self.budget <= 0:
                        self.warnings["configuration_limit"] += 1
                        return
                    yield path

    def sizes(self, path, limit=400000):
        result = dict(entries=0, directories=1, files=0, apparent_bytes=0, allocated_bytes=0,
                      symlinks=0, hardlinked_files=0, special=0, skipped_mounts=0, errors=0, complete=True)
        try:
            fd = self.open(path, DIRFLAGS)
            try:
                st = os.fstatvfs(fd)
                result.update(volume_free_bytes=st.f_bavail * st.f_frsize, volume_free_inodes=st.f_favail)
                dev = os.fstat(fd).st_dev
            finally:
                os.close(fd)
        except OSError:
            return {"complete": False, "errors": 1}
        todo = [(path, 0)]
        while todo:
            directory, level = todo.pop()
            if time.monotonic() > self.end or result["entries"] >= limit:
                result["complete"] = False
                break
            try:
                fd = self.open(directory, DIRFLAGS)
                try:
                    with os.scandir("/proc/self/fd/%d" % fd) as entries:
                        for item in entries:
                            if result["entries"] >= limit or time.monotonic() > self.end:
                                result["complete"] = False
                                break
                            result["entries"] += 1
                            child = directory + "/" + item.name
                            if child in self.mounts:
                                result["skipped_mounts"] += 1
                                continue
                            try:
                                info = item.stat(follow_symlinks=False)
                            except OSError:
                                result["errors"] += 1
                                continue
                            if info.st_dev != dev:
                                result["skipped_mounts"] += 1
                            elif stat.S_ISDIR(info.st_mode):
                                result["directories"] += 1
                                if level >= 64 or len(todo) > 10000:
                                    result["complete"] = False
                                else:
                                    todo.append((child, level+1))
                            elif stat.S_ISLNK(info.st_mode):
                                result["symlinks"] += 1
                            elif stat.S_ISREG(info.st_mode):
                                result["files"] += 1
                                result["hardlinked_files"] += int(info.st_nlink > 1)
                                result["apparent_bytes"] += info.st_size
                                result["allocated_bytes"] += info.st_blocks * 512
                            else:
                                result["special"] += 1
                finally:
                    os.close(fd)
            except OSError:
                result["errors"] += 1
        if result["skipped_mounts"] or result["errors"] or result["symlinks"] or result["special"]:
            result["complete"] = False
        return result


def unquote(text):
    return text.strip().strip("'\"")


def server_blocks(text):
    # Nginx server sections, skip quotes and comments, including braces in them.
    tokens = re.compile(r"""(?m)\#[^\n]*|'(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*"|\bserver\s*\{|[{}]""")
    start = None
    depth = 0
    for m in tokens.finditer(text):
        token = m.group()
        if token.startswith("server"):
            if start is None:
                start, depth = m.end(), 1
            else:
                depth += 1
        elif start is not None:
            if token == "{":
                depth += 1
            elif token == "}":
                depth -= 1
                if depth == 0:
                    yield text[start:m.start()]
                    start = None


def directives(text, key):
    return [m.strip() for m in re.findall(r"(?:^|[;{}])\s*" + key + r"\s+([^;{}\n]+)(?=;)",text,re.M|re.I)]


def vhosts(text, nginx):
    text = re.sub(r"(?m)#.*$", "", text)
    blocks = server_blocks(text) if nginx else re.findall(r"<VirtualHost\b[^>]*>(.*?)</VirtualHost\s*>",text,re.S|re.I)
    for block in blocks:
        if nginx:
            defines = dict(re.findall(r"\bset\s+(\$\w+)\s+([^;\s]+)\s*;", block))
            rawroots = [unquote(defines.get(unquote(v),v)) for v in directives(block,"root")]
            names = directives(block,"server_name")
            backends = directives(block,"fastcgi_pass")
            tls = bool(directives(block,"ssl_certificate") or any(re.search(r"(?:^|:)443\b|\bssl\b", l) for l in directives(block,"listen")))
            proxy = bool(directives(block,"proxy_pass"))
        else:
            rawroots = [unquote(x) for x in re.findall(r"^\s*DocumentRoot\s+(.*)$", block, re.M|re.I)]
            names = re.findall(r"^\s*Server(?:Name|Alias)\s+(.*)$",block,re.M|re.I)
            backends = re.findall(r"^\s*(?:SetHandler|ProxyPassMatch|FcgidWrapper|AddHandler|FastCgiExternalServer)\s+(.*)$",block,re.M|re.I)
            tls = bool(re.search(r"^\s*(?:SSLEngine\s+on|SSLCertificateFile\s+)",block,re.M|re.I))
            proxy = bool(re.search(r"^\s*ProxyPass\s+",block,re.M|re.I))
        domains = {domain(re.sub(r":\d+$", "", unquote(name))) for words in names for name in words.split()}
        domains.discard(None)
        roots = {webroot(r) for r in rawroots}
        if not domains:
            continue
        yield (domains, next(iter(roots)) if len(roots) == 1 else None, backends, tls, proxy)


def fpm_versions(reader):
    by_endpoint = collections.defaultdict(set)
    folders = ["/etc/php","/etc/opt/remi","/etc/php-fpm.d","/opt/alt"]
    folders.extend("/etc/"+n for n, mode in reader.entries("/etc",3000)
                   if stat.S_ISDIR(mode) and re.fullmatch(r"php[578][._]?[0-9]-fpm[.]d",n))
    for folder in folders:
        for path in reader.configs(folder, 5):
            if "pool.d" not in path and "fpm" not in path:
                continue
            version = php_version_hint(path)
            if version:
                for value in re.findall(r"^\s*listen\s*=\s*([^;\s]+)",reader.read(path),re.M):
                    by_endpoint[unquote(value)].add(version)
    return by_endpoint


def extra_roots(reader):
    # Inspect only conventional hosting layouts, without a recursive /home walk.
    templates = (
        "/home/*/www/*", "/home/*/web/*/public_html", "/home/*/domains/*/public_html",
        "/home/*/public_html", "/home/*/sites/*", "/home/*/domains/*",
        "/var/www/*/data/www/*", "/var/www/*/www/*", "/var/www/vhosts/*/httpdocs",
        "/var/www/*", "/srv/www/*", "/www/wwwroot/*")
    cached = {}
    for template in templates:
        if time.monotonic() > reader.end:
            reader.warnings["fallback_limit"] += 1
            return
        paths = [""]
        for part in template.strip("/").split("/"):
            if part == "*":
                expanded = []
                for p in paths:
                    if len(cached) >= 800 or time.monotonic() > reader.end:
                        reader.warnings["fallback_limit"] += 1
                        return
                    if p not in cached:
                        cached[p] = [n for n, mode in reader.entries(p, 500) if not n.startswith(".") and
                                     stat.S_ISDIR(mode) and re.fullmatch(r"[a-zA-Z0-9][\w.-]{0,180}", n)]
                    expanded.extend(p+"/"+n for n in cached[p])
                    if len(expanded)>2000:
                        reader.warnings["fallback_limit"] += 1
                        return
                paths = expanded
            else:
                paths = [p+"/"+part for p in paths]
        for path in paths:
            if webroot(path) and any(stat.S_ISREG(reader.inspect(path+"/"+name))
                                     for name in ("index.php", "index.html","index.htm","wp-config.php","configuration.php")):
                yield path


def cms_info(reader, root):
    def isfile(name):
        return stat.S_ISREG(reader.inspect(root+"/"+name))
    def isdir(name):
        return stat.S_ISDIR(reader.inspect(root+"/"+name))
    def head(name):
        return reader.read(root+"/"+name,head=True)
    cms = "unknown"
    hints = {}
    version = None
    if isfile("version.php") and isfile("occ") and isfile("config/config.php"):
        contents = head("version.php")
        cms = "nextcloud_candidate"
        version = re.search(r"""\$OC_VersionString\s*=\s*['"]([0-9]+(?:\.[0-9]+){1,3})['"]""", contents)
        if "nextcloud" in contents.lower():
            cms = "nextcloud"
        hints["needs_data_storage_review"] = True
        hints["external_storage_not_counted"] = True
    elif isfile("wp-includes/version.php") and isdir("wp-content"):
        cms = "wordpress"
        version = re.search(r"""\$wp_version\s*=\s*['"]([0-9]+(?:\.[0-9]+){1,3})['"]""",head("wp-includes/version.php"))
    elif isfile("configuration.php") and isdir("administrator") and isdir("libraries"):
        cms = "joomla"
        version = re.search(r"<version>\s*([0-9]+(?:\.[0-9]+){1,3})\s*</version>",head("administrator/manifests/files/joomla.xml"))
    elif isfile("config.php") and isdir("catalog") and isdir("system"):
        cms = "opencart"
        version = re.search(r"""define\(\s*['"]VERSION['"]\s*,\s*['"]([0-9]+(?:\.[0-9]+){1,3})['"]""",head("index.php"))
        config = head("config.php")
        match = re.search(r"""define\(\s*['"]DIR_STORAGE['"]\s*,\s*['"](/[-a-zA-Z0-9_+./]{1,1024})['"]\s*\)""",config)
        storage = webroot(match.group(1)) if match else None
        hints["storage"] = ("inside" if storage.startswith(root+"/") else "outside") if storage else "unresolved"
        if storage:
            hints["storage_is_real_directory"] = stat.S_ISDIR(reader.inspect(storage))
            hints["external_storage_not_counted"] = hints["storage"] == "outside"
        hints["local_mysqli_hint"] = bool(re.search(r"""define\(\s*['"]DB_DRIVER['"]\s*,\s*['"]mysqli['"]""",config)
                                            and re.search(r"""define\(\s*['"]DB_HOSTNAME['"]\s*,\s*['"](?:localhost|127\.0\.0\.1|::1)['"]""",config))
    elif (isfile("config/database.php") or isfile("includes/database.php") or isfile("includes/application_top.php")) and isdir("modules") and (isdir("includes") or isdir("plugins")):
        cms = "rukovoditel_candidate"
    elif isfile("bitrix/modules/main/classes/general/version.php") or isfile("bitrix/modules/main/install/version.php"):
        cms = "bitrix"
    elif isfile("artisan") and isdir("bootstrap"):
        cms = "laravel"
    elif root.endswith("/public") and reader.inspect(os.path.dirname(root)+"/artisan") and isfile("index.php"):
        cms = "laravel_public"
    elif isfile("core/lib/Drupal.php"):
        cms = "drupal"
    elif isfile("index.php"):
        cms = "php_unknown"
    elif isfile("index.html") or isfile("index.htm"):
        cms = "html_entry"
    return dict(cms=cms, version_hint=version.group(1) if version else None,
                htaccess=isfile(".htaccess"), user_ini=isfile(".user.ini"),
                archive_dependencies=hints)


def cron_counts(reader):
    paths = ["/etc/crontab"]
    for folder in ("/etc/cron.d", "/var/spool/cron", "/var/spool/cron/crontabs"):
        paths.extend(folder+"/"+name for name, mode in reader.entries(folder, 300)
                     if stat.S_ISREG(mode) and not name.startswith(".") and not name.endswith(("~",".bak")))
    count, web_jobs = 0, 0
    for path in paths:
        for line in reader.read(path).splitlines():
            if re.match(r"^\s*(?:@\w+\s+|[\d*][^\s]*\s+)", line):
                count += 1
                if re.search(r"\.php\b|\bphp[78]?\b|https?://",line,re.I):
                    web_jobs += 1
    return {"job_lines": count, "php_or_http_hints": web_jobs}


def service_hints(reader):
    # Process names are only hints. No cmdline, environment, user or PID is emitted.
    allow = {"nginx", "httpd", "apache2", "php-fpm", "php-fpm8.4", "mariadbd", "mysqld",
             "exim", "exim4", "postfix", "dovecot", "named", "redis-server", "memcached",
             "postgres", "crond", "cron", "unbound", "pdns_server"}
    active = set()
    try:
        with os.scandir("/proc") as entries:
            for i, p in enumerate(entries):
                if i > 10000:
                    reader.warnings["process_limit"] += 1
                    break
                if not p.name.isdigit():
                    continue
                try:
                    with open("/proc/"+p.name+"/comm", "rb") as f:
                        name = f.read(48).decode("ascii","ignore").strip()
                    if name in allow:
                        active.add(name)
                except OSError:
                    pass
    except OSError:
        reader.warnings["process_hint_unavailable"] += 1
    return sorted(active)


def platform_hint(reader):
    text = reader.read("/usr/lib/os-release") or reader.read("/etc/os-release")
    name = re.search(r"""^ID=['"]?([a-z0-9._-]{1,32})['"]?\s*$""",text,re.M)
    version = re.search(r"""^VERSION_ID=['"]?([0-9.]{1,20})['"]?\s*$""",text,re.M)
    known = ("almalinux", "centos", "rocky", "ubuntu", "debian", "fedora", "rhel","cloudlinux")
    os_id = name.group(1) if name and name.group(1) in known else "linux"
    return os_id + ((" "+version.group(1)) if version else "")


def path_label(path, domains):
    known = {"home","opt","www","web","srv","var","usr","share","nginx","data","public",
             "htdocs","public_html","html","domains","sites","vhosts","httpdocs","wwwroot"}
    return "/"+"/".join(item if item in known or item in domains else "_" for item in path.split("/")[1:])


def collect(reader, sizes=True, show_paths=False):
    if reader.skip is None:
        raise RuntimeError("mounts_unavailable")
    rows = []
    sites = {}
    mapped = fpm_versions(reader)
    configs = {("nginx","/etc/nginx"), ("apache","/etc/httpd"), ("apache","/etc/apache2"),
               ("apache","/usr/local/apache/conf"), ("apache","/usr/local/apache2/conf")}
    config_id = 0
    unresolved = set()
    for origin, base in sorted(configs):
        for path in reader.configs(base):
            config_id += 1
            text = reader.read(path)
            for names, root, handlers, tls, proxy in vhosts(text, origin=="nginx"):
                if len(names) > 100:
                    names = set(sorted(names)[:100])
                    reader.warnings["alias_limit"] += 1
                for name in sorted(names):
                    if len(rows) < 300:
                        rows.append(dict(domain=name,origin=origin,config=origin+"-"+str(config_id)))
                    else:
                        reader.warnings["panel_config_limit"] += 1
                if root is None:
                    unresolved.update(names)
                    continue
                if root not in sites and len(sites) >= MAX_SITES:
                    reader.warnings["site_limit"] += 1
                    continue
                info = sites.setdefault(root, dict(names=set(), origins=set(), php=set(), tls=False, proxy=False))
                info["names"].update(names)
                info["origins"].add(origin)
                info["tls"] |= tls
                info["proxy"] |= proxy
                for handler in handlers:
                    endpoint = unquote(handler).split("|")[0]
                    if endpoint.startswith("proxy:"):
                        endpoint = endpoint[6:]
                    if endpoint.startswith("unix:"):
                        endpoint = endpoint[5:]
                    info["php"].update(mapped.get(endpoint, ()))
                    version = php_version_hint(handler)
                    if version:
                        info["php"].add(version)
    for path in extra_roots(reader):
        if len(sites) >= MAX_SITES:
            reader.warnings["site_limit"] += 1
            break
        if path not in sites:
            layout_matches = {part for part in path.split("/") if part in unresolved}
            sites[path] = dict(names=layout_matches, origins={"layout_only"}, php=set(), tls=False, proxy=False)
    report = {
        "schema":"felice-legacy-inventory/v1", "collector_version":VERSION,
        "created_at_utc":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),
        "source":{"hostname":"brainy.invalid", "os":platform_hint(reader), "kernel":""},
        "services":[], "site_configurations":rows,
        "databases":{"status":"Подключение к базам не выполнялось", "names":[]},
        "warnings":[], "sites":[], "process_hints":service_hints(reader), "cron_counts":cron_counts(reader),
        "paths_redacted": not show_paths, "sizes_requested":sizes,
        "unresolved_vhost_domains": sorted(unresolved)[:300],
        "scope":"local_config_candidates_only_no_db_no_dns_no_active_checks"
    }
    plans = []
    for i, (path, info) in enumerate(sorted(sites.items(), key=lambda item:(not bool(item[1]["names"]),item[0])), 1):
        if time.monotonic() > reader.end:
            reader.warnings["budget_exhausted"] += 1
            break
        mode = reader.inspect(path)
        root_state = ("directory" if stat.S_ISDIR(mode) else "symlink" if stat.S_ISLNK(mode) else "unresolved")
        row = dict(id=i, domains=sorted(info["names"]), origins=sorted(info["origins"]),
                   docroot=path if show_paths else path_label(path,info["names"]),
                   root_state=root_state, tls_config_hint=info["tls"], reverse_proxy_hint=info["proxy"],
                   web_php_version_hints=sorted(info["php"]))
        if root_state == "directory":
            row.update(cms_info(reader, path))
            if sizes:
                plans.append((path, row))
        report["sites"].append(row)
    # Complete CMS/vhost discovery first, so one large tree cannot conceal later sites.
    for path, row in plans:
        if time.monotonic() > reader.end:
            row["tree"] = {"complete": False, "time_limit": True}
            reader.warnings["budget_exhausted"] += 1
            continue
        row["tree"] = reader.sizes(path)
        if not row["tree"]["complete"]:
            reader.warnings["incomplete_file_totals"] += 1
    if not rows:
        reader.warnings["no_static_vhosts"] += 1
    if not sizes:
        reader.warnings["size_scan_skipped"] += 1
    if unresolved:
        reader.warnings["missing_or_ambiguous_vhost_root"] = len(unresolved)
    report["warnings"] = sorted(reader.warnings)
    report["warning_counts"] = dict(reader.warnings)
    return report


def serialize(report):
    raw = json.dumps(report,ensure_ascii=False,indent=2).encode("utf-8")+b"\n"
    if len(raw) > 65536:
        raw = json.dumps(report,ensure_ascii=False,separators=(",",":")).encode("utf-8")+b"\n"
    if len(raw) > 65536:
        report["warnings"].append("file_over_64KiB_for_panel_use_quick_mode")
        raw = json.dumps(report,ensure_ascii=False,separators=(",",":")).encode("utf-8")+b"\n"
    return raw


def main():
    parser = argparse.ArgumentParser(description="Local Brainy inventory. JSON on stdout. No DB or network connections.")
    parser.add_argument("--quick",action="store_true",help="skip recursive size estimates")
    parser.add_argument("--show-paths",action="store_true",help="local use only, include full document root paths")
    args = parser.parse_args()
    try:
        reader = Reader()
        report = collect(reader, sizes=not args.quick, show_paths=args.show_paths)
        sys.stdout.buffer.write(serialize(report))
    except (OSError,ValueError,RuntimeError,OverflowError,KeyboardInterrupt):
        sys.stderr.write("Inventory incomplete. Check local permissions, Linux mount information and output destination.\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
