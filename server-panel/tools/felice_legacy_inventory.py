#!/usr/bin/env python3
"""FELICE source server discovery v0.1. Read-only except one private JSON report.

No network connections, DB content, passwords, private keys, or config body output.
Standard library only. Designed to run locally on the existing source server.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import ipaddress
import os
import pathlib
import re
import socket
import subprocess
import sys
import tempfile
from typing import Optional

VERSION = "0.1.0"
MAX_OUTPUT = 4_000_000
DOMAIN = re.compile(r"^(?=.{4,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")
NAME = re.compile(r"^\s*server_name\s+([^;{}]+);", re.I)
NGINX_CONFIG = re.compile(r"^#\s+configuration file\s+([^:]{1,400}):\s*$", re.I)
APACHE_NAME = re.compile(r"\bnamevhost\s+([^\s(]+)", re.I)
APACHE_DEFAULT = re.compile(r"\bdefault server\s+([^\s(]+)", re.I)
SERVICE_UNITS = ("nginx", "httpd", "apache2", "php-fpm", "mariadb", "mysqld", "mysql", "exim", "postfix", "dovecot", "named", "redis", "sshd", "firewalld")


def clean_domain(value: str) -> Optional[str]:
    domain = value.strip().rstrip(".").lower()
    if not domain or not DOMAIN.fullmatch(domain) or domain.endswith(".local"):
        return None
    try:
        ipaddress.ip_address(domain)
    except ValueError:
        return domain
    return None


def clean_config_ref(raw: str) -> str:
    """Only a short filesystem reference for orientation. Never output config body."""
    v = raw.strip()
    if not v.startswith("/") or "\x00" in v or len(v) > 400:
        return "(неизвестный путь)"
    return v


def run(cmd: list[str], timeout: int = 12) -> dict:
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, check=False)
        stdout = p.stdout[:MAX_OUTPUT].decode("utf-8", "replace")
        stderr = p.stderr[:MAX_OUTPUT].decode("utf-8", "replace")
        return {"ok": p.returncode == 0, "stdout": stdout, "stderr": stderr,
                "truncated": len(p.stdout) > MAX_OUTPUT or len(p.stderr) > MAX_OUTPUT}
    except (OSError, subprocess.TimeoutExpired):
        return {"ok": False, "stdout": "", "stderr": "", "truncated": False}


def nginx_domains(config_dump: str) -> list[dict]:
    records = {}
    current_config = "(неизвестный путь)"
    for line in config_dump.splitlines():
        m = NGINX_CONFIG.match(line)
        if m:
            current_config = clean_config_ref(m.group(1))
            continue
        # All comments removed; never persist original line.
        text = line.split("#", 1)[0].strip()
        m = NAME.match(text)
        if not m:
            continue
        for candidate in m.group(1).split():
            name = clean_domain(candidate)
            if name is None:
                continue
            item = records.setdefault((name, current_config), {
                "domain": name, "origin": "nginx", "config": current_config
            })
            if len(records) >= 500:
                break
        if len(records) >= 500:
            break
    return sorted(records.values(), key=lambda x: (x["domain"], x["config"]))


def apache_domains(text: str) -> list[dict]:
    names = set()
    for line in text.splitlines():
        for pattern in (APACHE_NAME, APACHE_DEFAULT):
            found = pattern.search(line)
            if found:
                name = clean_domain(found.group(1))
                if name:
                    names.add(name)
    return [{"domain": domain, "origin": "apache", "config": "(по выводу apachectl -S)"}
            for domain in sorted(names)[:500]]


def read_system() -> dict:
    path = pathlib.Path("/etc/os-release")
    os_name = "не определена"
    if path.is_file():
        try:
            for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith("PRETTY_NAME="):
                    os_name = line.split("=", 1)[1].strip().strip('"')[:120]
                    break
        except OSError:
            pass
    return {"hostname": socket.gethostname()[:150], "os": os_name,
            "kernel": os.uname().release[:120]}


def read_services() -> list[dict]:
    result = []
    for service in SERVICE_UNITS:
        out = run(["systemctl", "show", "--no-pager", "--property=LoadState,ActiveState,UnitFileState", f"{service}.service"], timeout=3)
        fields = {}
        if out["ok"]:
            for line in out["stdout"].splitlines():
                key, sep, val = line.partition("=")
                if sep and key in ("LoadState", "ActiveState", "UnitFileState") and len(val) < 70:
                    fields[key] = val
        result.append({"unit": f"{service}.service", "load": fields.get("LoadState", "unknown"),
                       "active": fields.get("ActiveState", "unknown"),
                       "enabled": fields.get("UnitFileState", "unknown")})
    return result


def read_versions() -> dict:
    tools = {"nginx": ["nginx", "-v"], "apache": ["httpd", "-v"],
             "php_cli": ["php", "-v"], "database_client": ["mariadb", "--version"]}
    versions = {}
    for name, cmd in tools.items():
        output = run(cmd, timeout=4)
        first = (output["stdout"] + "\n" + output["stderr"]).strip().splitlines()
        if first and len(first[0]) < 200:
            versions[name] = first[0]
    return versions


def read_databases(include: bool) -> dict:
    if not include:
        return {"status": "не запрашивались", "names": []}
    # Metadata only. No credentials; socket authentication may be unavailable.
    raw = run(["mariadb", "--batch", "--skip-column-names", "-e", "SHOW DATABASES;"], timeout=6)
    if not raw["ok"]:
        return {"status": "нет доступа через локальный сокет", "names": []}
    skip = {"information_schema", "performance_schema", "mysql", "sys"}
    names = sorted({line.strip() for line in raw["stdout"].splitlines()
                    if 0 < len(line.strip()) < 128 and line.strip() not in skip
                    and re.fullmatch(r"[A-Za-z0-9_$-]+", line.strip())})[:500]
    return {"status": "имена доступны", "names": names}


def make_report(include_db: bool = True) -> dict:
    nginx = run(["nginx", "-T"], timeout=20)
    nginx_found = nginx_domains(nginx["stdout"]) if nginx["ok"] else []
    apache = run(["apachectl", "-S"], timeout=12)
    if not apache["ok"]:
        apache = run(["httpd", "-S"], timeout=12)
    apache_found = apache_domains(apache["stdout"] + "\n" + apache["stderr"]) if apache["ok"] else []
    warnings = []
    if not nginx["ok"]:
        warnings.append("nginx -T недоступен или конфигурация не прошла проверку; список Nginx может быть неполным")
    if nginx["truncated"]:
        warnings.append("Вывод nginx -T превышает ограничение; инвентаризация Nginx частичная")
    if not apache["ok"]:
        warnings.append("apachectl -S недоступен; Apache-сайты могут не отображаться")
    if apache["truncated"]:
        warnings.append("Вывод apachectl -S превышает ограничение; инвентаризация Apache частичная")
    all_sites = sorted(nginx_found + apache_found, key=lambda x: (x["domain"], x["origin"], x["config"]))
    return {
        "schema": "felice-legacy-inventory/v1", "collector_version": VERSION,
        "created_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "source": read_system(), "services": read_services(), "versions": read_versions(),
        "site_configurations": all_sites, "databases": read_databases(include_db),
        "limitations": ["Только инвентаризация: не создаёт сайты, не копирует данные и не меняет службы",
                        "Nginx: анализ имени server_name из nginx -T; Apache: имена виртуальных хостов из apachectl -S",
                        "Пустой список не доказывает отсутствие сайтов: возможны нестандартные конфигурации",
                        "Доступность HTTP, DNS и состояние TLS отдельно не подтверждались",
                        "В отчёт не включаются пароли, закрытые ключи, содержимое файлов, базы данных или логи"],
        "warnings": warnings,
    }


def safe_write(report: dict, output: pathlib.Path, overwrite: bool = False) -> None:
    output = output.expanduser().absolute()
    if output.exists() and not overwrite:
        raise FileExistsError("Файл отчёта уже существует. Выберите другой путь либо --overwrite")
    if not output.parent.is_dir():
        raise FileNotFoundError("Каталог для отчёта не существует")
    fd, tempname = tempfile.mkstemp(prefix=".felice-inventory-", suffix=".json.tmp", dir=str(output.parent))
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        if output.exists() and not overwrite:
            raise FileExistsError("Файл отчёта уже существует")
        os.replace(tempname, output)
        os.chmod(output, 0o600)
    finally:
        if os.path.exists(tempname):
            os.unlink(tempname)


def main() -> int:
    p = argparse.ArgumentParser(description="FELICE: безопасная инвентаризация существующего сервера без изменений")
    p.add_argument("--output", default="/root/FELICE_LEGACY_SITE_INVENTORY.json", help="Путь к приватному JSON-отчёту")
    p.add_argument("--no-databases", action="store_true", help="Не собирать имена баз данных")
    p.add_argument("--overwrite", action="store_true", help="Перезаписать существующий отчёт")
    args = p.parse_args()
    report = make_report(include_db=not args.no_databases)
    try:
        safe_write(report, pathlib.Path(args.output), overwrite=args.overwrite)
    except (OSError, ValueError) as e:
        print(f"Не удалось сохранить отчёт: {e}", file=sys.stderr)
        return 2
    domains = {x["domain"] for x in report["site_configurations"]}
    print(f"FELICE inventory: {len(domains)} уникальных доменов, "
          f"{len(report['site_configurations'])} записей конфигурации.\n"
          f"Отчёт: {args.output}\nОтчёт приватный (0600); не размещайте его в публичном GitHub.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
