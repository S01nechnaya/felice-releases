#!/usr/bin/env python3
"""Candidate Debian 13 MariaDB provider. Not yet an admitted/signed panel module.

Fixed resources, no shell command construction, no client supplied SQL or paths.
Only this executable's own matching receipt permits a conservative --resume.
The v1 runner invokes --request/--result for a NEW installation only; it has no
recovery transition. Tests inject Host/Paths in process, never through the CLI.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import fcntl
import grp
import hashlib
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
import uuid


PROVIDER = "mariadb"
VERSION = "0.1.0-debian13"
ACCOUNT = "felice-mariadb"
UNIT = "felice-mariadb.service"
PACKAGES = ("mariadb-server-core", "mariadb-client-core")
STEPS = ("packages", "identity", "configuration", "database", "service", "verify")
MAX_JSON = 64 * 1024
MAX_OUTPUT = 2 * 1024 * 1024
MIN_FREE = 2 * 1024**3
DEFAULT_UNITS = ("mariadb.service", "mysql.service", "mysqld.service")
HEX64 = re.compile(r"[a-f0-9]{64}\Z")
HEX32 = re.compile(r"[a-f0-9]{32}\Z")
PACKAGE_VERSION = re.compile(r"(?:[0-9]+:)?11\.8\.[0-9]+[A-Za-z0-9.+:~\-]*\Z")
ERRORS = {
    "unsupported_host": "Нужны Debian 13, amd64, root и запущенный systemd.",
    "unsafe_path": "Обнаружен неожиданный тип, владелец, права или ссылка в служебном пути.",
    "state_invalid": "Закрытая квитанция установки повреждена или относится к другой версии провайдера.",
    "already_exists": "Ресурсы MariaDB уже существуют; новая установка их не присваивает.",
    "resume_required": "Есть квитанция установки; сначала проверьте отдельный план --resume.",
    "resume_missing": "Для продолжения нет подходящей квитанции установки.",
    "busy": "Установка этого провайдера уже выполняется.",
    "disk_space": "Для установки MariaDB требуется не менее 2 ГиБ свободного места.",
    "command_failed": "Системная команда завершилась ошибкой; изменения и данные сохранены.",
    "command_timeout": "Превышено время системной команды; продолжение требует проверки квитанции.",
    "command_output": "Системная команда превысила допустимый объём вывода.",
    "command_missing": "Не найден доверенный исполняемый файл или обязательный файл пакета.",
    "package_state": "Состояние пакетов не соответствует выбранной установке Debian MariaDB 11.8.",
    "package_plan": "APT предлагает неподдерживаемые пакеты или удаление; установка остановлена.",
    "apt_policy": "Не подтверждены официальные подписанные источники Debian trixie без ослабляющих настроек APT.",
    "service_conflict": "Обнаружена другая служба MySQL/MariaDB или переопределение службы провайдера.",
    "port_conflict": "TCP-порт 3306 занят либо слушается вне 127.0.0.1 службой провайдера.",
    "identity_conflict": "Учётная запись службы не соответствует сохранённым параметрам.",
    "config_changed": "Конфигурация службы изменена; установщик не перезаписывает её.",
    "bootstrap_uncertain": "Инициализация базы могла прерваться: непустой каталог сохранён, повторная инициализация запрещена.",
    "database_health": "Не подтверждены параметры, владельцы процесса или локальная аутентификация MariaDB.",
    "request_invalid": "Запрос модуля не соответствует фиксированному контракту MariaDB.",
    "interrupted": "Установка прервана; данные и квитанция сохранены.",
    "internal_error": "Внутренняя ошибка провайдера; данные сохранены, требуется проверка.",
}


class Blocked(Exception):
    def __init__(self, code: str):
        self.code = code if code in ERRORS else "internal_error"
        super().__init__(ERRORS[self.code])


class Interrupted(Exception):
    pass


@dataclass(frozen=True)
class Paths:
    config: Path = Path("/etc/felice-mariadb")
    base: Path = Path("/var/lib/felice-mariadb")
    runtime: Path = Path("/run/felice-mariadb")
    control: Path = Path("/var/lib/felice-root/providers/mariadb/v1")
    unit_dir: Path = Path("/etc/systemd/system")
    run_unit_dir: Path = Path("/run/systemd/system")
    vendor_unit_dir: Path = Path("/usr/lib/systemd/system")
    os_release: Path = Path("/etc/os-release")
    proc: Path = Path("/proc")
    default_data: Path = Path("/var/lib/mysql")
    share: Path = Path("/usr/share/mariadb")
    apt: Path = Path("/etc/apt")
    keyrings: Path = Path("/usr/share/keyrings")

    @property
    def data(self):
        return self.base / "data"

    @property
    def imports(self):
        return self.base / "import"

    @property
    def socket(self):
        return self.runtime / "mariadb.sock"

    @property
    def cnf(self):
        return self.config / "server.cnf"

    @property
    def unit(self):
        return self.unit_dir / UNIT

    @property
    def receipt(self):
        return self.control / "receipt.json"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def digest(blob: bytes):
    return hashlib.sha256(blob).hexdigest()


def exists(path: Path):
    return os.path.lexists(path)


def strict_json(raw: bytes):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate key")
            result[key] = value
        return result

    if not raw or len(raw) > MAX_JSON:
        raise Blocked("state_invalid")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs,
                           parse_constant=lambda value: (_ for _ in ()).throw(ValueError()))
    except (ValueError, UnicodeError, RecursionError):
        raise Blocked("state_invalid") from None
    if not isinstance(value, dict):
        raise Blocked("state_invalid")
    return value


def trusted_parents(path: Path):
    """No symlink / writable ancestor for our own paths. Root may administer them."""
    for parent in reversed(path.parents):
        try:
            info = parent.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise Blocked("unsafe_path")


def checked_directory(path: Path, uid=0, gid=0, mode=0o700):
    trusted_parents(path)
    try:
        info = path.lstat()
    except OSError:
        raise Blocked("unsafe_path") from None
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_gid != gid
            or stat.S_IMODE(info.st_mode) != mode):
        raise Blocked("unsafe_path")


def private_read(path: Path, mode=0o600, gid=0, maximum=MAX_JSON):
    trusted_parents(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != 0
                    or info.st_gid != gid or stat.S_IMODE(info.st_mode) != mode or info.st_size > maximum):
                raise Blocked("unsafe_path")
            raw = stream.read(maximum + 1)
    except OSError:
        raise Blocked("unsafe_path") from None
    if len(raw) > maximum:
        raise Blocked("unsafe_path")
    return raw


def owned_public_read(path: Path, maximum: int):
    trusted_parents(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != 0
                    or info.st_mode & 0o022 or not 0 < info.st_size <= maximum):
                raise Blocked("apt_policy")
            raw = stream.read(maximum + 1)
    except OSError:
        raise Blocked("apt_policy") from None
    if len(raw) > maximum:
        raise Blocked("apt_policy")
    return raw


def ensure_directory(path: Path, uid=0, gid=0, mode=0o700):
    trusted_parents(path)
    try:
        path.mkdir(mode=mode)
    except FileExistsError:
        checked_directory(path, uid, gid, mode)
    else:
        os.chown(path, uid, gid, follow_symlinks=False)
        os.chmod(path, mode, follow_symlinks=False)
        checked_directory(path, uid, gid, mode)


def atomic_write(path: Path, raw: bytes, mode=0o600, gid=0, *, replace=False):
    trusted_parents(path)
    if len(raw) > MAX_JSON:
        raise Blocked("state_invalid")
    if exists(path):
        old = private_read(path, mode, gid)
        if not replace:
            if old != raw:
                raise Blocked("config_changed")
            return
    temporary = path.parent / ("." + path.name + "." + uuid.uuid4().hex)
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
        with os.fdopen(fd, "wb") as stream:
            os.fchown(stream.fileno(), 0, gid)
            os.fchmod(stream.fileno(), mode)
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if exists(temporary):
            temporary.unlink()


@contextmanager
def locked(paths: Paths):
    """Only our private hierarchy is created; plan never calls this."""
    for path in (paths.control.parents[2], paths.control.parents[1], paths.control.parent, paths.control):
        ensure_directory(path)
    lock = paths.control / "install.lock"
    trusted_parents(lock)
    try:
        fd = os.open(lock, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    except OSError:
        raise Blocked("unsafe_path") from None
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != 0
                or info.st_gid != 0 or stat.S_IMODE(info.st_mode) != 0o600):
            raise Blocked("unsafe_path")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Blocked("busy") from None
        yield
    finally:
        os.close(fd)


@dataclass(frozen=True)
class CommandResult:
    code: int
    output: str


class Host:
    """Small bounded executor. Output stays private and is never echoed to reports."""
    def executable(self, path: str):
        try:
            resolved = Path(path).resolve(strict=True)
            trusted_parents(resolved)
            info = resolved.stat()
        except OSError:
            raise Blocked("command_missing") from None
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or not info.st_mode & 0o111:
            raise Blocked("command_missing")
        # Preserve invocation/argv[0]; Debian alternatives may have alias semantics.
        return path

    def run(self, args, *, timeout=30, stdin=None, ok=(0,)):
        if not args or not str(args[0]).startswith("/") or stdin is not None and len(stdin) > 4096:
            raise Blocked("internal_error")
        self.executable(args[0])
        environment = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "LANG": "C",
                       "HOME": "/nonexistent", "DEBIAN_FRONTEND": "noninteractive", "NEEDRESTART_MODE": "l"}
        process = None
        selector = selectors.DefaultSelector()
        output = bytearray()
        try:
            process = subprocess.Popen(args, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       env=environment, start_new_session=True, close_fds=True)
            if stdin is not None:
                # All SQL inputs are fixed and < PIPE_BUF; no unbounded write.
                process.stdin.write(stdin)
                process.stdin.close()
            os.set_blocking(process.stdout.fileno(), False)
            selector.register(process.stdout, selectors.EVENT_READ)
            deadline = time.monotonic() + timeout
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise Blocked("command_timeout")
                for key, _ in selector.select(min(0.25, remaining)):
                    chunk = os.read(key.fd, 65536)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        break
                    output.extend(chunk)
                    if len(output) > MAX_OUTPUT:
                        raise Blocked("command_output")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise Blocked("command_timeout")
            try:
                code = process.wait(timeout=remaining)
            except subprocess.TimeoutExpired:
                raise Blocked("command_timeout") from None
            if code not in ok:
                raise Blocked("command_failed")
            return CommandResult(code, output.decode("utf-8", errors="replace"))
        except OSError:
            raise Blocked("command_failed") from None
        finally:
            selector.close()
            if process is not None:
                # The runner can cancel us. Always reap this command's process
                # group, including descendants retaining stdout after leader exit.
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
                if process.stdin is not None and not process.stdin.closed:
                    process.stdin.close()
                if process.stdout is not None:
                    process.stdout.close()

    def account(self):
        try:
            account = pwd.getpwnam(ACCOUNT)
            user = {"uid": account.pw_uid, "gid": account.pw_gid,
                    "home": account.pw_dir, "shell": account.pw_shell,
                    "groups": sorted(set(os.getgrouplist(ACCOUNT, account.pw_gid)))}
        except KeyError:
            user = None
        try:
            group = grp.getgrnam(ACCOUNT)
            group = {"gid": group.gr_gid, "members": list(group.gr_mem)}
        except KeyError:
            group = None
        return user, group

    def platform(self, paths: Paths):
        if os.geteuid() != 0:
            raise Blocked("unsupported_host")
        # /etc/os-release is normally a root-owned link to /usr/lib/os-release.
        try:
            path = paths.os_release.resolve(strict=True)
            trusted_parents(path)
            info = path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or info.st_size > 16384:
                raise Blocked("unsupported_host")
            entries = {}
            for line in path.read_text().splitlines():
                if not line or line.startswith("#"):
                    continue
                name, separator, value = line.partition("=")
                if not separator or name in entries:
                    raise Blocked("unsupported_host")
                entries[name] = value.strip('"\'')
            arch = self.run(["/usr/bin/dpkg", "--print-architecture"]).output.strip()
        except OSError:
            raise Blocked("unsupported_host") from None
        if (entries.get("ID") != "debian" or not re.fullmatch(r"13(?:\.[0-9]+)*", entries.get("VERSION_ID", ""))
                or arch != "amd64" or not paths.run_unit_dir.is_dir()):
            raise Blocked("unsupported_host")

    def source_policy(self, paths: Paths):
        documents, mirrors = {}, {}
        candidates = [paths.apt / "sources.list"] if exists(paths.apt / "sources.list") else []
        parts = paths.apt / "sources.list.d"
        if exists(parts):
            trusted_parents(parts)
            info = parts.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                raise Blocked("apt_policy")
            for index, path in enumerate(parts.iterdir()):
                if index >= 64:
                    raise Blocked("apt_policy")
                if path.suffix in (".list", ".sources"):
                    candidates.append(path)
        try:
            for path in candidates:
                # Empty main sources.list is common on stock Deb822 systems.
                if path.is_file() and not path.is_symlink() and path.stat().st_size == 0:
                    trusted_parents(path)
                    info = path.stat()
                    if info.st_uid != 0 or info.st_mode & 0o022 or info.st_nlink != 1:
                        raise Blocked("apt_policy")
                    continue
                documents[str(path)] = owned_public_read(path, 256 * 1024).decode("utf-8")
            for name in ("debian.list", "debian-security.list"):
                path = paths.apt / "mirrors" / name
                if exists(path):
                    mirrors["/etc/apt/mirrors/" + name] = owned_public_read(path, 64 * 1024).decode("utf-8")
        except (OSError, UnicodeError):
            raise Blocked("apt_policy") from None
        config = self.run(["/usr/bin/apt-config", "dump"]).output
        selected = validate_apt_sources(documents, config, mirrors)
        for name in selected:
            path = paths.keyrings / name
            trusted_parents(path)
            try:
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode):
                    target = os.readlink(path)
                    if (name != "debian-archive-keyring.gpg" or info.st_uid != 0 or info.st_nlink != 1
                            or target not in ("debian-archive-keyring.pgp", "/usr/share/keyrings/debian-archive-keyring.pgp")):
                        raise Blocked("apt_policy")
                    path = paths.keyrings / "debian-archive-keyring.pgp"
                owned_public_read(path, 1024 * 1024)
            except OSError:
                raise Blocked("apt_policy") from None

    def free_bytes(self, path: Path):
        while not exists(path):
            path = path.parent
        info = os.statvfs(path)
        return info.f_bavail * info.f_frsize

    def process_identity(self, paths: Paths, pid: int):
        try:
            with (paths.proc / str(pid) / "status").open("rb") as stream:
                raw = stream.read(16385)
        except OSError:
            raise Blocked("database_health") from None
        if len(raw) > 16384:
            raise Blocked("database_health")
        uid = re.search(rb"^Uid:\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*$", raw, re.MULTILINE)
        gid = re.search(rb"^Gid:\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s*$", raw, re.MULTILINE)
        if uid is None or gid is None:
            raise Blocked("database_health")
        return tuple(map(int, uid.groups())), tuple(map(int, gid.groups()))

    def database_processes(self, paths: Paths):
        """Reject another known server even if it uses a non-default TCP port."""
        found, scanned = set(), 0
        try:
            for entry in paths.proc.iterdir():
                scanned += 1
                if scanned > 32768:
                    raise Blocked("service_conflict")
                if not entry.name.isdecimal():
                    continue
                try:
                    target = os.readlink(entry / "exe").removesuffix(" (deleted)")
                except FileNotFoundError:
                    continue  # Exited process/kernel thread, no executable.
                if Path(target).name in ("mariadbd", "mysqld"):
                    found.add(int(entry.name))
        except OSError:
            raise Blocked("service_conflict") from None
        return found


def configuration(paths: Paths):
    return ("[mariadbd]\n"
            f"user={ACCOUNT}\ndatadir={paths.data}\nsocket={paths.socket}\n"
            f"pid-file={paths.runtime}/mariadb.pid\n"
            "port=3306\nbind-address=127.0.0.1\nskip-name-resolve\nlocal-infile=0\n"
            f"secure-file-priv={paths.imports}\n"
            "skip-log-bin\ninnodb-buffer-pool-size=128M\nmax-connections=64\ntable-open-cache=256\n").encode()


def service_unit(paths: Paths):
    return ("[Unit]\nDescription=FELICE local MariaDB provider\nAfter=local-fs.target network.target\n"
            "\n[Service]\nType=notify\n"
            f"User={ACCOUNT}\nGroup={ACCOUNT}\n"
            f"ExecStart=/usr/sbin/mariadbd --defaults-file={paths.cnf}\n"
            "RuntimeDirectory=felice-mariadb\nRuntimeDirectoryMode=0700\nUMask=0077\n"
            "Restart=on-failure\nRestartSec=5\nTimeoutStartSec=90\nTimeoutStopSec=120\n"
            "KillMode=control-group\nNoNewPrivileges=yes\nPrivateTmp=yes\nPrivateDevices=yes\n"
            "ProtectSystem=strict\nProtectHome=yes\nProtectKernelTunables=yes\nProtectKernelModules=yes\n"
            "ProtectControlGroups=yes\nRestrictSUIDSGID=yes\nRestrictRealtime=yes\n"
            "CapabilityBoundingSet=\nRestrictAddressFamilies=AF_UNIX AF_INET AF_INET6\n"
            f"ReadWritePaths={paths.data} {paths.imports} {paths.runtime}\n"
            "\n[Install]\nWantedBy=multi-user.target\n").encode()


def parse_properties(output: str):
    result = {}
    for line in output.splitlines():
        if not line:
            continue
        key, separator, value = line.partition("=")
        if not separator or not re.fullmatch(r"[A-Za-z]+", key) or key in result:
            raise Blocked("service_conflict")
        result[key] = value
    return result


def parse_listeners(output: str):
    listeners = []
    for line in output.splitlines():
        cells = line.split()
        if len(cells) < 5 or cells[0] != "LISTEN" or not cells[1].isdigit() or not cells[2].isdigit():
            raise Blocked("port_conflict")
        address = cells[3]
        if not address.endswith(":3306"):
            raise Blocked("port_conflict")
        listeners.append((address, set(map(int, re.findall(r"\bpid=([0-9]+)", " ".join(cells[5:]))))))
    return listeners


def candidate(output: str):
    found = re.findall(r"^\s*Candidate:\s*(\S+)\s*$", output, re.MULTILINE)
    if len(found) != 1 or not PACKAGE_VERSION.fullmatch(found[0]):
        raise Blocked("package_state")
    return found[0]


def validate_apt_plan(output: str):
    """Bound the dependency surface. New non-library dependencies need review."""
    for line in output.splitlines():
        if line.startswith("Remv "):
            raise Blocked("package_plan")
        if line.startswith("Inst "):
            parts = line.split()
            if len(parts) < 3:
                raise Blocked("package_plan")
            name = parts[1].split(":", 1)[0]
            if not re.fullmatch(r"[a-z0-9][a-z0-9+.-]*", name):
                raise Blocked("package_plan")
            if name not in (*PACKAGES, "mariadb-common", "mysql-common", "zlib1g") and not name.startswith("lib"):
                raise Blocked("package_plan")


def apt_config_policy_valid(config: str) -> bool:
    """Shared pure policy for apt-config dump; keep both installer copies equal.

    RootDir prefixes even absolute paths. Binary scopes are applied separately
    by each APT executable, so no scoped directory overrides are supported.
    Root-owned package-manager hooks remain administrator configuration.
    """
    if not isinstance(config, str) or len(config.encode("utf-8")) > 2 * 1024 * 1024:
        return False
    paths = {"rootdir": {"", "/"}, "dir": {"/"},
             "dir::etc": {"etc/apt", "/etc/apt"},
             "dir::etc::sourcelist": {"sources.list", "/etc/apt/sources.list"},
             "dir::etc::sourceparts": {"sources.list.d", "/etc/apt/sources.list.d"}}
    auth = {"allowunauthenticated", "allowinsecurerepositories",
            "allowdowngradetoinsecurerepositories", "allowweakrepositories"}
    dates = {"check-valid-until", "check-date"}
    for line in config.splitlines():
        line = line.strip()
        key_match = re.match(r"^([A-Za-z0-9/_.:+-]+)(?:\s|$)", line)
        if key_match is None:
            continue
        key = key_match[1].lower()
        parts = key.split("::")
        if parts[0] == "binary" and len(parts) >= 3 and ({"dir", "rootdir"} & set(parts[2:])):
            return False
        is_auth, is_date = bool(auth & set(parts)), bool(dates & set(parts))
        if key not in paths and not is_auth and not is_date:
            continue
        value_match = re.fullmatch(r'[A-Za-z0-9/_.:+-]+\s+"([^"\r\n]*)";', line)
        if value_match is None:
            return False
        value = value_match[1]
        if key in paths and value not in paths[key]:
            return False
        if is_auth and value.lower() not in {"false", "0", "no", "off"}:
            return False
        if is_date and value.lower() not in {"true", "1", "yes", "on"}:
            return False
    return True


def validate_apt_sources(documents, config="", mirrors=None):
    """Same narrow source policy as the Debian core bootstrap, local copy.

    Root-configured trusted=yes bypasses APT authentication; command-line
    AllowUnauthenticated=false alone does not establish a signed-only source.
    """
    if not apt_config_policy_valid(config):
        raise Blocked("apt_policy")
    official = re.compile(r"https?://(?:deb\.debian\.org/debian(?:-security)?|security\.debian\.org(?:/debian-security)?)/?\Z")
    names = ("debian-archive-keyring.gpg", "debian-archive-keyring.pgp")
    keyrings = {"/usr/share/keyrings/" + name: name for name in names}
    selected, enabled = set(), 0
    mirrors = mirrors or {}
    aliases = {prefix + path: path for path in ("/etc/apt/mirrors/debian.list", "/etc/apt/mirrors/debian-security.list")
               for prefix in ("mirror+file:", "mirror+file://")}
    for name, raw in documents.items():
        if not isinstance(raw, str) or len(raw.encode()) > 256 * 1024:
            raise Blocked("apt_policy")
        entries = []
        if name.endswith(".sources"):
            for block in re.split(r"\n\s*\n", raw.strip()):
                fields, previous = {}, None
                for line in block.splitlines():
                    if not line.strip() or line.lstrip().startswith("#"):
                        continue
                    if line[:1].isspace() and previous:
                        fields[previous] += " " + line.strip()
                        continue
                    key, separator, value = line.partition(":")
                    key = key.strip().lower()
                    if not separator or key in fields:
                        raise Blocked("apt_policy")
                    fields[key], previous = value.strip(), key
                if not fields or fields.get("enabled", "yes").lower() == "no":
                    continue
                allowed = {"types", "uris", "suites", "components", "signed-by", "enabled", "architectures"}
                if (set(fields) - allowed or fields.get("signed-by") not in keyrings
                        or not fields.get("types") or set(fields["types"].split()) - {"deb", "deb-src"}
                        or fields.get("enabled", "yes").lower() != "yes"):
                    raise Blocked("apt_policy")
                selected.add(keyrings[fields["signed-by"]])
                entries.append((fields.get("uris", "").split(), fields.get("suites", "").split()))
        else:
            for line in raw.splitlines():
                line = line.split("#", 1)[0].strip()
                if not line:
                    continue
                match = re.fullmatch(r"deb(?:-src)?\s+\[([^]]+)\]\s+(\S+)\s+(\S+)\s+.+", line)
                if not match:
                    raise Blocked("apt_policy")
                options = match[1].split()
                signing = [value.removeprefix("signed-by=") for value in options if value.startswith("signed-by=")]
                if (len(signing) != 1 or signing[0] not in keyrings
                        or any(value not in ("signed-by=" + signing[0], "arch=amd64") for value in options)):
                    raise Blocked("apt_policy")
                selected.add(keyrings[signing[0]])
                entries.append(([match[2]], [match[3]]))
        for urls, suites in entries:
            if not urls or not suites or any(suite not in {"trixie", "trixie-updates", "trixie-security", "trixie-backports"} for suite in suites):
                raise Blocked("apt_policy")
            for url in urls:
                if official.fullmatch(url):
                    continue
                mirror = mirrors.get(aliases.get(url, ""))
                if not isinstance(mirror, str) or len(mirror.encode()) > 64 * 1024:
                    raise Blocked("apt_policy")
                values = [line.split("#", 1)[0].strip() for line in mirror.splitlines()]
                values = [value for value in values if value]
                if not values or any(not official.fullmatch(value) for value in values):
                    raise Blocked("apt_policy")
            enabled += 1
    if not enabled:
        raise Blocked("apt_policy")
    return selected


class Provider:
    def __init__(self, paths=None, host=None, progress=None, *, source_hash=None):
        self.paths = paths or Paths()
        self.host = host or Host()
        self.progress = progress or (lambda *args: None)
        self.source_hash = source_hash or digest(Path(__file__).read_bytes())
        self.spec_hash = digest(configuration(self.paths) + b"\x00" + service_unit(self.paths))
        self.receipt = None

    def save(self):
        self.receipt["updated_at"] = now()
        raw = (json.dumps(self.receipt, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
        atomic_write(self.paths.receipt, raw, replace=True)

    def load(self):
        if not exists(self.paths.receipt):
            return None
        checked_directory(self.paths.control)
        value = strict_json(private_read(self.paths.receipt))
        fields = {"schema", "provider", "version", "platform", "architecture", "source_sha256", "spec_sha256",
                  "install_id", "package_sha256", "job_id", "created_at", "updated_at", "status", "phase",
                  "completed", "packages", "identity", "error_code", "sql_version"}
        if set(value) != fields or type(value["schema"]) is not int or value["schema"] != 1:
            raise Blocked("state_invalid")
        if (value["provider"] != PROVIDER or value["version"] != VERSION or value["platform"] != "debian:13"
                or value["architecture"] != "amd64" or value["source_sha256"] != self.source_hash
                or value["spec_sha256"] != self.spec_hash):
            raise Blocked("state_invalid")
        for key, pattern, empty in (("install_id", HEX32, False), ("job_id", HEX32, True), ("package_sha256", HEX64, True)):
            if not isinstance(value[key], str) or not (empty and value[key] == "") and not pattern.fullmatch(value[key]):
                raise Blocked("state_invalid")
        completed = value["completed"]
        if (not isinstance(completed, list) or len(completed) > len(STEPS)
                or completed != list(STEPS[:len(completed)]) or value["phase"] not in (*STEPS, "complete")
                or value["status"] not in ("installing", "failed", "interrupted", "installed")):
            raise Blocked("state_invalid")
        expected = STEPS[len(completed)] if len(completed) < len(STEPS) else "complete"
        if value["phase"] != expected and not (completed and value["phase"] == completed[-1]):
            raise Blocked("state_invalid")
        if value["status"] == "installed" and (completed != list(STEPS) or value["phase"] != "complete"):
            raise Blocked("state_invalid")
        packages = value["packages"]
        if (not isinstance(packages, dict) or set(packages) not in (set(), set(PACKAGES))
                or any(not isinstance(v, str) or not PACKAGE_VERSION.fullmatch(v) for v in packages.values())
                or completed and not packages):
            raise Blocked("state_invalid")
        identity = value["identity"]
        if identity is not None and (not isinstance(identity, dict) or set(identity) != {"uid", "gid"}
                                     or any(type(v) is not int or v <= 0 or v >= 1000 for v in identity.values())):
            raise Blocked("state_invalid")
        if "identity" in completed and identity is None:
            raise Blocked("state_invalid")
        if value["error_code"] not in ("", *ERRORS) or not isinstance(value["sql_version"], str) or len(value["sql_version"]) > 120:
            raise Blocked("state_invalid")
        for key in ("created_at", "updated_at"):
            try:
                timestamp = datetime.fromisoformat(value[key])
                if timestamp.utcoffset() is None:
                    raise ValueError()
            except (TypeError, ValueError):
                raise Blocked("state_invalid") from None
        return value

    def unit_state(self, unit=UNIT):
        properties = "LoadState,ActiveState,User,Group,MainPID,FragmentPath,DropInPaths,SupplementaryGroups"
        answer = self.host.run(["/usr/bin/systemctl", "show", "--no-pager", "--property=" + properties, unit], ok=(0, 1))
        values = parse_properties(answer.output)
        if values.get("LoadState") == "not-found" and values.get("ActiveState") in ("inactive", "failed"):
            return values
        if answer.code != 0 or values.get("LoadState") not in ("loaded", "masked", "error") or "ActiveState" not in values:
            raise Blocked("service_conflict")
        return values

    def listeners(self):
        return parse_listeners(self.host.run(["/usr/bin/ss", "-H", "-ltnp", "sport = :3306"]).output)

    def check_packages(self, versions):
        for name in PACKAGES:
            result = self.host.run(["/usr/bin/dpkg-query", "-W", "-f=${Status}\t${Version}\t${Architecture}\n", name])
            cells = result.output.strip().split("\t")
            if cells != ["install ok installed", versions[name], "amd64"]:
                raise Blocked("package_state")
        for binary in ("/usr/sbin/mariadbd", "/usr/bin/mariadb", "/usr/bin/mariadb-install-db",
                       "/usr/bin/my_print_defaults", "/usr/bin/resolveip"):
            self.host.executable(binary)
        assets = ("mariadb_system_tables.sql", "mariadb_system_tables_data.sql", "mariadb_performance_tables.sql",
                  "mariadb_sys_schema.sql", "fill_help_tables.sql", "maria_add_gis_sp_bootstrap.sql",
                  "mariadb_test_db.sql", "english/errmsg.sys", "charsets/Index.xml")
        for name in assets:
            path = self.paths.share / name
            trusted_parents(path)
            try:
                info = path.lstat()
            except OSError:
                raise Blocked("command_missing") from None
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022 or info.st_size == 0:
                raise Blocked("command_missing")

    def check_identity(self, receipt):
        user, group = self.host.account()
        if user is None or group is None:
            raise Blocked("identity_conflict")
        if (not 0 < user["uid"] < 1000 or not 0 < group["gid"] < 1000 or user["gid"] != group["gid"]
                or user["home"] != str(self.paths.base) or user["shell"] != "/usr/sbin/nologin" or group["members"]
                or user["groups"] != [group["gid"]]):
            raise Blocked("identity_conflict")
        identity = {"uid": user["uid"], "gid": user["gid"]}
        if receipt["identity"] is not None and receipt["identity"] != identity:
            raise Blocked("identity_conflict")
        return identity

    def verify_files(self, receipt, *, required=False):
        identity = receipt["identity"]
        if identity is None:
            if any(exists(path) for path in (self.paths.base, self.paths.config, self.paths.unit, self.paths.runtime)):
                raise Blocked("already_exists")
            return
        uid, gid = identity["uid"], identity["gid"]
        for path, owner, group, mode in ((self.paths.base, 0, gid, 0o750), (self.paths.config, 0, gid, 0o750),
                                         (self.paths.data, uid, gid, 0o700), (self.paths.imports, uid, gid, 0o700)):
            if exists(path):
                checked_directory(path, owner, group, mode)
            elif required:
                raise Blocked("unsafe_path")
        for path, blob, mode, group in ((self.paths.cnf, configuration(self.paths), 0o640, gid),
                                        (self.paths.unit, service_unit(self.paths), 0o644, 0)):
            if exists(path):
                if private_read(path, mode, group) != blob:
                    raise Blocked("config_changed")
            elif required:
                raise Blocked("unsafe_path")

    def preflight(self, *, resume=False):
        self.host.platform(self.paths)
        for command in ("/usr/bin/apt-get", "/usr/bin/apt-cache", "/usr/bin/apt-config", "/usr/bin/dpkg", "/usr/bin/dpkg-query",
                        "/usr/bin/systemctl", "/usr/bin/systemd-analyze", "/usr/bin/ss",
                        "/usr/sbin/groupadd", "/usr/sbin/useradd", "/usr/sbin/nologin"):
            self.host.executable(command)
        self.host.source_policy(self.paths)
        if self.host.run(["/usr/bin/dpkg", "--audit"]).output.strip():
            raise Blocked("package_state")
        for path in (self.paths.base, self.paths.config, self.paths.unit, self.paths.runtime, self.paths.control):
            trusted_parents(path)
        if self.host.free_bytes(self.paths.base.parent) < MIN_FREE:
            raise Blocked("disk_space")
        receipt = self.load()
        if receipt is not None and not resume:
            raise Blocked("resume_required")
        if receipt is None and resume:
            raise Blocked("resume_missing")
        if exists(self.paths.control):
            checked_directory(self.paths.control)
            if set(p.name for p in self.paths.control.iterdir()) - {"receipt.json", "install.lock"}:
                raise Blocked("state_invalid")
        if exists(self.paths.default_data):
            raise Blocked("service_conflict")
        for unit in DEFAULT_UNITS:
            if self.unit_state(unit).get("LoadState") != "not-found":
                raise Blocked("service_conflict")
        for directory in (self.paths.unit_dir, self.paths.run_unit_dir, self.paths.vendor_unit_dir):
            if exists(directory / (UNIT + ".d")):
                raise Blocked("service_conflict")
            if directory != self.paths.unit_dir and exists(directory / UNIT):
                raise Blocked("service_conflict")
        state = self.unit_state()
        listeners = self.listeners()
        processes = self.host.database_processes(self.paths)
        user, group = self.host.account()
        if receipt is None:
            if (user is not None or group is not None or state.get("LoadState") != "not-found"
                    or any(exists(path) for path in (self.paths.base, self.paths.config, self.paths.unit, self.paths.runtime))):
                raise Blocked("already_exists")
            if listeners:
                raise Blocked("port_conflict")
            if processes:
                raise Blocked("service_conflict")
            return None
        completed = receipt["completed"]
        if "packages" in completed:
            self.check_packages(receipt["packages"])
        if "identity" in completed:
            self.check_identity(receipt)
        elif user is not None or group is not None:
            if receipt["phase"] != "identity" or "packages" not in completed:
                raise Blocked("identity_conflict")
            if user is not None:
                self.check_identity(receipt)
            elif group is None or not 0 < group["gid"] < 1000 or group["members"]:
                raise Blocked("identity_conflict")
        self.verify_files(receipt, required="configuration" in completed)
        if "database" not in completed and exists(self.paths.data) and any(self.paths.data.iterdir()):
            raise Blocked("bootstrap_uncertain")
        if "database" in completed:
            self.check_initialized(receipt)
        elif exists(self.paths.runtime):
            raise Blocked("already_exists")
        if state.get("LoadState") != "not-found":
            owns_configuration = "configuration" in completed or (receipt["phase"] == "configuration" and "identity" in completed)
            if (not owns_configuration or state.get("FragmentPath") != str(self.paths.unit)
                    or state.get("DropInPaths", "") or state.get("LoadState") != "loaded"):
                raise Blocked("service_conflict")
            self.verify_files(receipt, required=True)
        if listeners or state.get("ActiveState") == "active":
            if "database" not in completed:
                raise Blocked("port_conflict")
            self.verify_service(receipt, state, listeners)
        try:
            owned_pid = int(state.get("MainPID", "0"))
        except ValueError:
            raise Blocked("service_conflict") from None
        if processes - ({owned_pid} if state.get("ActiveState") == "active" else set()):
            raise Blocked("service_conflict")
        return receipt

    def plan(self, *, resume=False):
        try:
            receipt = self.preflight(resume=resume)
            blockers = []
        except Blocked as error:
            receipt = None
            blockers = [{"code": error.code, "message": str(error)}]
        return {"schema": 1, "mode": "plan", "provider": PROVIDER, "version": VERSION,
                "ready": not blockers, "resume": resume, "blockers": blockers,
                "packages": list(PACKAGES), "package_versions": receipt["packages"] if receipt else {},
                "package_repository_reachability": "Checked with signed APT metadata during apply only",
                "service": UNIT, "listen": "127.0.0.1:3306", "socket": str(self.paths.socket),
                "data": str(self.paths.data), "receipt": str(self.paths.receipt),
                "completed": receipt["completed"] if receipt else [],
                "planned_changes": ["Install Debian MariaDB 11.8 server/client core packages",
                                    "Create dedicated service account, private configuration and data",
                                    "Initialize new data only; root administration uses Unix socket",
                                    "Verify service UID, private socket, loopback listener and SQL health"],
                "not_performed": ["No hosting, PHP, mail, SQLite or Gitea installation",
                                  "No firewall, panel capability or extension registry changes",
                                  "No adoption, deletion or reinitialization of existing databases"],
                "release_status": "candidate; panel integration and real Debian VM acceptance required"}

    def packages(self):
        options = ["-o", "APT::Get::AllowUnauthenticated=false", "-o", "Acquire::AllowInsecureRepositories=false",
                   "-o", "Acquire::AllowDowngradeToInsecureRepositories=false", "-o", "Acquire::Check-Valid-Until=true",
                   "-o", "Acquire::Check-Date=true", "-o", "Acquire::AllowWeakRepositories=false",
                   "-o", "Acquire::Retries=2", "-o", "DPkg::Lock::Timeout=60"]
        if not self.receipt["packages"]:
            self.host.run(["/usr/bin/apt-get", *options, "-o", "APT::Update::Error-Mode=any", "update"], timeout=600)
            versions = {}
            for name in PACKAGES:
                versions[name] = candidate(self.host.run(["/usr/bin/apt-cache", "policy", name]).output)
            if len(set(versions.values())) != 1:
                raise Blocked("package_state")
            self.receipt["packages"] = versions
            self.save()
        targets = [name + "=" + self.receipt["packages"][name] for name in PACKAGES]
        arguments = ["/usr/bin/apt-get", *options, "--no-install-recommends", "--no-remove"]
        simulation = self.host.run([*arguments, "--simulate", "install", *targets], timeout=120)
        validate_apt_plan(simulation.output)
        self.host.run([*arguments, "--yes", "install", *targets], timeout=1800)
        self.check_packages(self.receipt["packages"])

    def identity(self):
        user, group = self.host.account()
        if group is None:
            self.host.run(["/usr/sbin/groupadd", "--system", ACCOUNT])
        elif not 0 < group["gid"] < 1000 or group["members"]:
            raise Blocked("identity_conflict")
        if user is None:
            self.host.run(["/usr/sbin/useradd", "--system", "--gid", ACCOUNT, "--home-dir", str(self.paths.base),
                           "--shell", "/usr/sbin/nologin", "--no-create-home", "--no-user-group", ACCOUNT])
        self.receipt["identity"] = self.check_identity(self.receipt)

    def configuration(self):
        uid, gid = self.receipt["identity"]["uid"], self.receipt["identity"]["gid"]
        ensure_directory(self.paths.config, 0, gid, 0o750)
        ensure_directory(self.paths.base, 0, gid, 0o750)
        ensure_directory(self.paths.data, uid, gid, 0o700)
        ensure_directory(self.paths.imports, uid, gid, 0o700)
        atomic_write(self.paths.cnf, configuration(self.paths), 0o640, gid)
        atomic_write(self.paths.unit, service_unit(self.paths), 0o644)
        self.verify_files(self.receipt, required=True)

    def check_initialized(self, receipt):
        uid, gid = receipt["identity"]["uid"], receipt["identity"]["gid"]
        checked_directory(self.paths.data, uid, gid, 0o700)
        mysql = self.paths.data / "mysql"
        try:
            info = mysql.lstat()
            marker = (self.paths.data / "mariadb_upgrade_info").lstat()
        except OSError:
            raise Blocked("database_health") from None
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_gid != gid or info.st_mode & 0o022
                or not stat.S_ISREG(marker.st_mode) or marker.st_nlink != 1 or marker.st_uid not in (0, uid)
                or marker.st_mode & 0o022):
            raise Blocked("database_health")

    def database(self):
        if any(self.paths.data.iterdir()):
            raise Blocked("bootstrap_uncertain")
        # No global my.cnf or client home config is read. No TCP listener is
        # created during bootstrap. The second privileged socket user is root,
        # not the Unix daemon account; exact auth is verified after first start.
        self.host.run(["/usr/bin/mariadb-install-db", "--no-defaults", "--basedir=/usr",
                       "--datadir=" + str(self.paths.data), "--user=" + ACCOUNT,
                       "--auth-root-authentication-method=socket", "--auth-root-socket-user=root",
                       "--skip-test-db", "--skip-name-resolve", "--skip-networking", "--force"], timeout=180)
        self.check_initialized(self.receipt)

    def service(self):
        self.verify_files(self.receipt, required=True)
        self.host.run(["/usr/bin/systemd-analyze", "verify", str(self.paths.unit)], timeout=30)
        self.host.run(["/usr/bin/systemctl", "daemon-reload"])
        # Inspect the effective manager configuration before enabling/starting.
        # This also observes global service.d drop-ins, which are not covered
        # by checking only the provider's UNIT.d directories in preflight.
        state = self.unit_state()
        if (state.get("LoadState") != "loaded" or state.get("User") != ACCOUNT
                or state.get("Group") != ACCOUNT or state.get("FragmentPath") != str(self.paths.unit)
                or state.get("DropInPaths", "") or state.get("SupplementaryGroups", "")
                or state.get("ActiveState") not in ("inactive", "failed", "active")):
            raise Blocked("service_conflict")
        self.host.run(["/usr/bin/systemctl", "enable", "--now", UNIT], timeout=120)

    def verify_service(self, receipt, state=None, listeners=None):
        state = state if state is not None else self.unit_state()
        listeners = listeners if listeners is not None else self.listeners()
        try:
            pid = int(state.get("MainPID", "0"))
        except ValueError:
            raise Blocked("database_health") from None
        if (state.get("LoadState") != "loaded" or state.get("ActiveState") != "active"
                or state.get("User") != ACCOUNT or state.get("Group") != ACCOUNT
                or state.get("FragmentPath") != str(self.paths.unit) or state.get("DropInPaths", "")
                or state.get("SupplementaryGroups", "")
                or not 1 < pid < 2**31):
            raise Blocked("database_health")
        uid, gid = receipt["identity"]["uid"], receipt["identity"]["gid"]
        actual_uids, actual_gids = self.host.process_identity(self.paths, pid)
        if actual_uids != (uid,) * 4 or actual_gids != (gid,) * 4:
            raise Blocked("database_health")
        if listeners != [("127.0.0.1:3306", {pid})]:
            raise Blocked("port_conflict")
        checked_directory(self.paths.runtime, uid, gid, 0o700)
        try:
            info = self.paths.socket.lstat()
        except OSError:
            raise Blocked("database_health") from None
        if not stat.S_ISSOCK(info.st_mode) or info.st_uid != uid or info.st_gid != gid:
            raise Blocked("database_health")

    def sql(self, text: str):
        return self.host.run(["/usr/bin/mariadb", "--no-defaults", "--protocol=socket",
                              "--socket=" + str(self.paths.socket), "--user=root", "--batch", "--raw",
                              "--skip-column-names", "--connect-timeout=5"], stdin=text.encode(), timeout=20).output

    def verify(self, *, normalize_root=True):
        self.verify_files(self.receipt, required=True)
        self.check_initialized(self.receipt)
        self.verify_service(self.receipt)
        if normalize_root:
            self.sql("ALTER USER 'root'@'localhost' IDENTIFIED VIA unix_socket;\n")
        result = self.sql(
            "SELECT VERSION(),@@port,@@bind_address,@@datadir,@@socket,@@local_infile,@@skip_networking,@@secure_file_priv;\n"
            "SELECT COUNT(*) FROM mysql.user WHERE User IN ('','felice-mariadb') OR (User='root' AND Host<>'localhost');\n"
            "SELECT plugin FROM mysql.user WHERE User='root' AND Host='localhost';\n"
            "SELECT COUNT(*) FROM information_schema.PLUGINS WHERE PLUGIN_NAME='unix_socket' AND PLUGIN_STATUS='ACTIVE';\n"
            "SELECT COUNT(*) FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='test';\n"
            "SELECT CURRENT_USER();\n").splitlines()
        if len(result) != 6:
            raise Blocked("database_health")
        cells = result[0].split("\t")
        if (len(cells) != 8 or not re.fullmatch(r"11\.8\.[0-9]+[A-Za-z0-9.+:~\-]*", cells[0])
                or cells[1:] != ["3306", "127.0.0.1", str(self.paths.data) + "/", str(self.paths.socket),
                                 "0", "0", str(self.paths.imports) + "/"]
                or result[1:] != ["0", "unix_socket", "1", "0", "root@localhost"]):
            raise Blocked("database_health")
        self.receipt["sql_version"] = cells[0]

    def apply(self, *, resume=False, package_sha256="", job_id=""):
        self.preflight(resume=resume)
        with locked(self.paths):
            self.receipt = self.preflight(resume=resume)
            if self.receipt is None:
                self.receipt = {"schema": 1, "provider": PROVIDER, "version": VERSION,
                                "platform": "debian:13", "architecture": "amd64", "source_sha256": self.source_hash,
                                "spec_sha256": self.spec_hash, "install_id": uuid.uuid4().hex,
                                "package_sha256": package_sha256, "job_id": job_id,
                                "created_at": now(), "updated_at": now(), "status": "installing",
                                "phase": "packages", "completed": [], "packages": {}, "identity": None,
                                "error_code": "", "sql_version": ""}
                self.save()
            try:
                if self.receipt["completed"] == list(STEPS):
                    self.verify(normalize_root=False)
                    if self.receipt["status"] != "installed":
                        self.receipt.update(status="installed", phase="complete", error_code="")
                        self.save()
                    return self.result()
                for index, name in enumerate(STEPS):
                    if name in self.receipt["completed"]:
                        continue
                    self.receipt.update(status="installing", phase=name, error_code="")
                    self.save()  # Durable intent precedes each mutation.
                    self.progress(5 + index * 15, name, {
                        "packages": "Проверка и установка системных пакетов MariaDB",
                        "identity": "Создание отдельной учётной записи службы",
                        "configuration": "Создание закрытой конфигурации и каталогов",
                        "database": "Инициализация нового каталога данных",
                        "service": "Запуск отдельной службы MariaDB",
                        "verify": "Проверка локального доступа, процесса и базы данных",
                    }[name])
                    getattr(self, name)()
                    self.receipt["completed"].append(name)
                    self.save()
                self.receipt.update(status="installed", phase="complete", error_code="")
                self.save()
                self.progress(99, "complete", "MariaDB установлена; локальный доступ проверен")
                return self.result()
            except (Blocked, Interrupted, KeyboardInterrupt) as error:
                code = error.code if isinstance(error, Blocked) else "interrupted"
                self.receipt.update(status="interrupted" if code == "interrupted" else "failed", error_code=code)
                self.save()
                raise Blocked(code) from None
            except Exception:
                self.receipt.update(status="failed", error_code="internal_error")
                self.save()
                raise Blocked("internal_error") from None

    def result(self):
        return {"schema": 1, "status": "installed", "message": "MariaDB установлена с локальным доступом.",
                "warnings": [], "details": ["Служба: " + UNIT, "TCP: 127.0.0.1:3306",
                                             "Unix-сокет: " + str(self.paths.socket), "Данные: " + str(self.paths.data),
                                             "Версия SQL: " + self.receipt["sql_version"],
                                             "Квитанция: " + str(self.paths.receipt)],
                "credential_available": False}


def validate_request(request_path: Path, result_path: Path, *, module_root=None, entry_path=None):
    # Injection is an in-process test seam, not a command-line/manifest option.
    root = module_root or Path("/var/lib/felice-root/modules/v1")
    request_path = request_path.absolute()
    result_path = result_path.absolute()
    job = request_path.parent
    if (request_path.name != "request.json" or result_path != job / "result.json"
            or job.parent != root / "jobs" or not HEX32.fullmatch(job.name)):
        raise Blocked("request_invalid")
    checked_directory(job)
    value = strict_json(private_read(request_path))
    allowed = {"schema", "id", "package_id", "package_sha256", "module_id", "module_version", "payload_dir",
               "entrypoint", "parameters", "created_at", "timeout_seconds"}
    if (set(value) != allowed or type(value["schema"]) is not int or value["schema"] != 1
            or value["id"] != job.name or value["module_id"] != PROVIDER or value["module_version"] != VERSION
            or not isinstance(value["package_id"], str) or not HEX64.fullmatch(value["package_id"])
            or value["package_sha256"] != value["package_id"] or value["entrypoint"] != "payload/install.py"
            or value["payload_dir"] != str(root / "packages" / value["package_id"])
            or type(value["timeout_seconds"]) is not int or not 60 <= value["timeout_seconds"] <= 7200):
        raise Blocked("request_invalid")
    try:
        if datetime.fromisoformat(value["created_at"]).utcoffset() is None:
            raise ValueError()
    except (TypeError, ValueError):
        raise Blocked("request_invalid") from None
    expected_entry = root / "packages" / value["package_id"] / "payload/install.py"
    if (entry_path or Path(__file__).absolute()) != expected_entry:
        raise Blocked("request_invalid")
    parameters = value["parameters"]
    if not isinstance(parameters, dict) or set(parameters) - {"listen", "allow_cidrs", "admin_email", "values"}:
        raise Blocked("request_invalid")
    empty_types = {"listen": str, "allow_cidrs": list, "admin_email": str, "values": dict}
    if any(type(value) is not empty_types[key] or value for key, value in parameters.items()):
        raise Blocked("request_invalid")
    if exists(result_path):
        raise Blocked("request_invalid")
    return value


def progress(percent, stage, message):
    print(json.dumps({"event": "progress", "percent": percent, "stage": stage, "message": message}, ensure_ascii=False), flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--plan", action="store_true")
    action.add_argument("--apply", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--request", type=Path)
    parser.add_argument("--result", type=Path)
    args = parser.parse_args(argv)
    module_mode = args.request is not None or args.result is not None
    if module_mode and (args.request is None or args.result is None or args.plan or args.apply or args.resume):
        parser.error("--request/--result must be used together and cannot be combined with CLI actions")
    if not module_mode and not (args.plan or args.apply):
        parser.error("choose --plan or --apply")
    os.umask(0o077)
    request = None
    try:
        if module_mode:
            request = validate_request(args.request, args.result)
        provider = Provider(progress=progress if module_mode else None)
        if args.plan:
            report = provider.plan(resume=args.resume)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if report["ready"] else 2
        report = provider.apply(resume=args.resume, package_sha256=request["package_sha256"] if request else "",
                                job_id=request["id"] if request else "")
        code = 0
    except (Blocked, Interrupted, KeyboardInterrupt) as error:
        error = error if isinstance(error, Blocked) else Blocked("interrupted")
        report = {"schema": 1, "status": "interrupted" if error.code == "interrupted" else "failed",
                  "message": str(error), "warnings": [], "details": ["Код: " + error.code],
                  "credential_available": False}
        code = 2
    except Exception:
        report = {"schema": 1, "status": "failed", "message": ERRORS["internal_error"],
                  "warnings": [], "details": ["Код: internal_error"], "credential_available": False}
        code = 2
    if request is not None:
        atomic_write(args.result.absolute(), (json.dumps(report, ensure_ascii=False) + "\n").encode())
    else:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    def cancelled(signum, frame):
        raise Interrupted()

    signal.signal(signal.SIGTERM, cancelled)
    signal.signal(signal.SIGINT, cancelled)
    raise SystemExit(main())
