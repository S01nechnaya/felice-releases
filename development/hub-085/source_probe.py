#!/usr/bin/env python3
"""FELICE HUB source metadata probe, read-only and no personal data.

Uses local MariaDB CLI (socket or configured login). Reads only
INFORMATION_SCHEMA.COLUMNS and INFORMATION_SCHEMA.TABLES metadata.
Does NOT read data rows, client records, API credentials or FINANCE.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

VERSION = 'felice.hub.source_probe.v1'
EXACT = {
    'hub_metrics_daily',
    'hub_yandex_search_query_daily',
    'hub_yandex_metrica_daily',
    'hub_yandex_metrica_counters',
    'hub_sales_lines',
    'hub_sales_products',
    'hub_purchase_price_history',
    'inventory_history',
    'hub_sales_sync_state',
    'hub_source_connections',
    'hub_sources',
    'hub_avito_metric_coverage',
}
RELEVANT = re.compile(
    r'(inventory|warehouse|stock|movement|transfer|receipt|purchase|goods|sales|direct|metrica|call|quiz|form|lead|application|site_request)',
    re.I,
)
SAFE_COLUMNS = re.compile(
    r'(?:^id$|^date$|^source$|^site$|^name$|^status$|^type$|_id$|_at$|_date$|^created|^updated|^last|^source_|^scope_|^date_|^account_|^campaign_|^counter_|^metric_|^event_|^movement_|^product_|^article$|^warehouse|^stock_|^free_|^reserve_|^quantity$|^unit$|^item_|^lead_|^call_|^form_|^quiz_|^utm_|^yclid$)',
    re.I,
)
SECRET_COLUMNS = re.compile(
    r'(password|passwd|secret|token|key|credential|private|auth|cookie|session|phone|mobile|email|address|body|content|text|message|full_name|ip_address)',
    re.I,
)
SQL = """SELECT c.TABLE_NAME,c.COLUMN_NAME,c.DATA_TYPE,t.TABLE_ROWS
FROM information_schema.COLUMNS AS c
JOIN information_schema.TABLES AS t
 ON t.TABLE_SCHEMA=c.TABLE_SCHEMA AND t.TABLE_NAME=c.TABLE_NAME
WHERE c.TABLE_SCHEMA=DATABASE() AND t.TABLE_TYPE='BASE TABLE'
ORDER BY c.TABLE_NAME,c.ORDINAL_POSITION
LIMIT 15000"""


def parse_rows(tsv: str) -> dict:
    tables = {}
    count = 0
    for line in tsv.splitlines():
        if not line.strip():
            continue
        count += 1
        parts = line.rstrip('\r').split('\t')
        if len(parts) != 4:
            raise ValueError('Malformed metadata row (expected four fields)')
        table, column, kind, estimate = parts
        if not (re.fullmatch(r'[A-Za-z0-9_]{1,64}', table)
                and re.fullmatch(r'[A-Za-z0-9_]{1,64}', column)
                and re.fullmatch(r'[A-Za-z0-9_]{1,64}', kind)):
            raise ValueError('Non-identifier metadata field')
        if table not in EXACT and not RELEVANT.search(table):
            continue
        if not SAFE_COLUMNS.search(column) or SECRET_COLUMNS.search(column):
            continue
        entry = tables.setdefault(
            table, {'table': table, 'estimated_rows': None, 'fields': {}})
        if estimate.isdigit():
            entry['estimated_rows'] = int(estimate)
        entry['fields'][column] = kind
    if count == 0:
        raise ValueError(
            'No metadata was returned; verify database access before interpreting missing sources')
    if count >= 15000:
        raise ValueError('Metadata was truncated; no claims about absent tables')
    return tables


def identify(tables: dict) -> dict:
    def entry(table):
        item = tables.get(table)
        return {'present': bool(item),
                'fields': item['fields'] if item else {},
                'estimated_rows': item['estimated_rows'] if item else None}
    candidates = sorted(n for n in tables if RELEVANT.search(n) and any(
        token in n.lower() for token in
        ('lead', 'form', 'quiz', 'call', 'request', 'application')))
    stock_candidates = sorted(n for n in tables if RELEVANT.search(n) and any(
        token in n.lower() for token in
        ('inventory', 'stock', 'movement', 'warehouse', 'transfer', 'receipt', 'purchase')))
    return {
        'schema': VERSION,
        'inspection': 'metadata only; no business rows read',
        'known_tables': {name: entry(name) for name in sorted(EXACT)},
        'possible_contact_source_tables': candidates[:90],
        'possible_inventory_movement_tables': stock_candidates[:90],
        'warnings': [
            'TABLE_ROWS is a rough storage-engine estimate, NOT a proven count.',
            'Column presence does NOT establish accuracy, event type, ownership, dates, source attribution or completeness.',
            'Source identity and user permissions must be checked separately before any HUB reader is added.',
            'No FELICE FINANCE, payment or client content is inspected.',
        ],
    }


def run_cli(database: str, defaults_file: str | None = None,
            binary: str = 'mariadb', timeout: int = 20) -> str:
    if not re.fullmatch(r'[A-Za-z0-9_]{1,64}', database):
        raise ValueError('Database must be an unquoted SQL identifier')
    if binary not in ('mariadb', 'mysql'):
        raise ValueError('Only mysql or mariadb client is supported')
    cmd = [binary]
    if defaults_file:
        path = Path(defaults_file).expanduser().resolve()
        if not path.is_file():
            raise ValueError('Credentials file unavailable')
        cmd.append('--defaults-extra-file=' + str(path))
    cmd.extend([
        '--batch', '--raw', '--silent', '--skip-column-names',
        '--connect-timeout=5', '--database=' + database, '--execute=' + SQL,
    ])
    result = subprocess.run(
        cmd, check=False, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        # Never reproduce client error output (may contain connection identifiers).
        raise RuntimeError(
            'MariaDB read-only metadata query failed; check local authentication/database name')
    return result.stdout


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Read-only HUB source metadata (no customer data)')
    parser.add_argument(
        '--database', required=True, help='The HUB database selected on the server')
    parser.add_argument(
        '--defaults-file', help='Optional EXISTING MariaDB client credentials file; never printed')
    parser.add_argument('--binary', choices=('mariadb', 'mysql'), default='mariadb')
    parser.add_argument('--output', help='Local JSON report path; default stdout')
    args = parser.parse_args(argv)
    report = identify(parse_rows(
        run_cli(args.database, args.defaults_file, args.binary)))
    payload = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + '\n'
    if args.output:
        Path(args.output).write_text(payload, encoding='utf-8')
        print('Saved metadata-only report:', args.output)
    else:
        print(payload, end='')
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print('Source probe failed:',
              exc if not isinstance(exc, subprocess.TimeoutExpired)
              else 'metadata timeout', file=sys.stderr)
        raise SystemExit(2)
