#!/usr/bin/env python3
"""FELICE HUB 0.9.85 preflight: read-only metadata/coverage diagnostics.

No import of unified_agent, no synchronization, no API access, no writes.
Only bounded aggregate SELECTs and information_schema reads.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = 'felice.hub.source-preflight.v1'
VERSION = '0.9.85-preflight.1'
EARLIEST = '2026-09-01'
DEFAULT_CONFIG = '/home/dima/sites/felice_private/config/avito_mariadb.ini'
MAX_REPORT_ROWS = 100
MAX_SCHEMA_ROWS = 5000

# Business source fields only. These names are metadata, never row values.
FIELDS = {
    'date': ('metric_date', 'movement_date', 'receipt_date', 'event_date', 'occurred_at',
             'created_at', 'date_added', 'transaction_at', 'posted_at', 'date', 'timestamp'),
    'product': ('product_id', 'sku', 'article', 'catalog_id', 'item_id', 'product_external_id'),
    'warehouse': ('warehouse_id', 'warehouse', 'store_id', 'stock_id', 'location_id'),
    'movement_kind': ('movement_type', 'operation_type', 'movement_kind', 'direction', 'operation_kind'),
    'quantity': ('qty', 'quantity', 'qty_delta', 'quantity_delta', 'stock_qty', 'free_total'),
    'unit': ('unit', 'unit_id', 'uom'),
    'record': ('event_id', 'movement_id', 'source_id', 'source_line_id', 'line_id', 'document_id', 'id'),
    'attribution': ('utm_source', 'utm_medium', 'utm_campaign', 'campaign_id',
                    'campaign_external_id', 'source_code', 'source', 'channel', 'traffic_source'),
    'lead_kind': ('kind', 'event_type', 'lead_type', 'request_type', 'form_type', 'call_type'),
    'account': ('account_id', 'account_external_id', 'counter_id'),
}
PROBE_TABLES = frozenset({
    'hub_metrics_daily', 'hub_yandex_search_query_daily', 'hub_yandex_metrica_daily',
    'hub_yandex_metrica_goal_daily', 'hub_accounts', 'hub_source_connections',
    'hub_customer_lead_cards', 'hub_sales_lines', 'hub_sales_products',
    'hub_purchase_price_history', 'hub_sales_sync_state', 'inventory_history',
    'entity30_sales', 'entity27_catalog_cache', 'entity32_purchase_lines_cache',
})


def _identifier(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[A-Za-z0-9_]{1,64}', value))


def public_source_table(table):
    """Avoid FINANCE or unrelated CRM tables entirely."""
    return (_identifier(table) and not re.search(r'(finance|payroll|salary|cashflow|dds)', table, re.I)
            and (table.startswith('hub_') or table in PROBE_TABLES or
        any(table.endswith('__' + t) for t in
            ('entity30_sales', 'entity27_catalog_cache', 'entity32_purchase_lines_cache'))))


def anonymize(value, secret):
    if value is None or str(value) == '':
        return None
    # The per-run secret never leaves this process; equal IDs compare within one report.
    return 'id_' + hmac.new(secret, str(value).encode('utf-8'), hashlib.sha256).hexdigest()[:12]


def field_groups(columns):
    cols = {str(c).lower() for c in columns}
    return {group: sorted(cols.intersection(names)) for group, names in FIELDS.items()}


def classify_sources(tables, stats):
    """Business status only; never infer leads from goals or stock moves from sales."""
    known = set(tables)
    day = stats.get('direct_metrics', [])
    account_rows = sum(int(r.get('rows') or 0) for r in day if
        r.get('source_code') == 'yandex_direct' and r.get('scope_type') == 'account')
    other_rows = sum(int(r.get('rows') or 0) for r in day if
        r.get('source_code') == 'yandex_direct' and r.get('scope_type') != 'account')
    query_rows = sum(int(r.get('rows') or 0) for r in stats.get('direct_queries', []))
    # Generic Avito lead cards are NOT evidence of Direct/site events.
    event_tables = [name for name, info in tables.items() if name.startswith('hub_') and
        not name.startswith('hub_avito_') and name != 'hub_customer_lead_cards' and
        any(k in name.lower() for k in ('lead', 'form', 'quiz', 'call', 'request', 'conversion', 'event'))
        and info.get('fields', {}).get('date')]
    if 'hub_metrics_daily' not in known:
        metrics_status, metrics_reason = 'missing', 'hub_metrics_daily_missing'
    elif account_rows:
        metrics_status, metrics_reason = 'source_available', 'account_daily_rows_present'
    elif other_rows:
        metrics_status, metrics_reason = 'partial', 'account_scope_missing_other_scopes_present'
    else:
        metrics_status, metrics_reason = 'missing', 'direct_daily_rows_not_found'
    if not event_tables:
        events_status, events_reason = 'missing', 'no_attributed_event_reader_source_verified'
    else:
        events_status, events_reason = 'ambiguous', 'event_table_structure_only_attribution_unverified'

    movement_candidates = []
    for name, info in tables.items():
        if name == 'hub_sales_lines' or not (name == 'inventory_history' or name.startswith('hub_')):
            continue
        groups = info.get('fields', {})
        if all(groups.get(k) for k in ('date','product','warehouse','movement_kind','quantity','record')):
            movement_candidates.append(name)
    if not movement_candidates:
        stock_status, stock_reason = 'missing', 'no_warehouse_movement_schema_verified'
    else:
        stock_status, stock_reason = 'ambiguous', 'movement_fields_exist_semantics_unverified'
    return {
        'avito': {'status': 'not_reassessed', 'reason_code': 'account_contacts_must_be_preserved_from_0_9_84'},
        'direct_daily': {'status': metrics_status, 'reason_code': metrics_reason,
                         'account_rows': account_rows, 'other_scope_rows': other_rows,
                         'search_query_rows': query_rows},
        'direct_confirmed_contacts': {'status': events_status, 'reason_code': events_reason,
                                      'event_table_candidates': event_tables,
                                      'confirmed_contacts': None},
        'sales_stock_movements': {'status': stock_status, 'reason_code': stock_reason,
                                  'candidate_tables': movement_candidates,
                                  'forecast_14d': None, 'forecast_30d': None},
        'sales_snapshots_only': {'status': 'partial' if 'hub_sales_products' in known else 'missing',
                                 'reason_code': 'stocks_snapshot_is_not_movement_history'},
    }


def _read_config(path):
    data = {}
    for raw in Path(path).read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line[0] in ';#[' or '=' not in line:
            continue
        key, value = line.split('=', 1)
        data[key.strip()] = value.strip()
    return {
        'host': data.get('host') or '127.0.0.1',
        'port': int(data.get('port') or '3306'),
        'user': data['user'],
        'password': base64.b64decode(data['password_b64'], validate=True).decode('utf-8'),
        'database': data['database'],
    }


def connect(config, app_dir):
    vendor = app_dir / '_vendor'
    if vendor.exists():
        sys.path.insert(0, str(vendor))
    import pymysql  # local vendored dependency; no unified_agent import
    c = _read_config(config)
    conn = pymysql.connect(**c, charset='utf8mb4', autocommit=True,
                           cursorclass=pymysql.cursors.DictCursor, connect_timeout=4,
                           read_timeout=8, write_timeout=8)
    try:
        with conn.cursor() as cur:
            # Fail closed if server cannot enforce a per-statement execution bound.
            cur.execute('SET SESSION max_statement_time = 3')
            # All data reads share one consistent read-only transaction.
            cur.execute('START TRANSACTION READ ONLY')
        return conn
    except Exception:
        conn.close()
        raise


def select(conn, sql, params=(), limit=MAX_REPORT_ROWS):
    """Static, bounded SELECT-only query execution; errors are sanitized upstream."""
    stripped = sql.strip()
    if not re.match(r'^SELECT\s', stripped, re.I) or ';' in stripped or '--' in stripped or '/*' in stripped:
        raise ValueError('query_not_read_only')
    if limit > MAX_SCHEMA_ROWS or limit < 1:
        raise ValueError('invalid_limit')
    with conn.cursor() as cur:
        cur.execute(stripped, tuple(params))
        rows = cur.fetchmany(limit + 1)
    return rows[:limit], len(rows) > limit


def discover_schema(conn):
    sql = '''SELECT TABLE_NAME AS table_name, COLUMN_NAME AS column_name,
                    DATA_TYPE AS data_type, COLUMN_KEY AS column_key
             FROM information_schema.COLUMNS
             WHERE TABLE_SCHEMA=DATABASE() AND
                  (LEFT(TABLE_NAME,4)='hub_' OR TABLE_NAME='inventory_history'
                   OR TABLE_NAME IN ('entity30_sales','entity27_catalog_cache','entity32_purchase_lines_cache')
                   OR TABLE_NAME LIKE '%\\_\\_entity30_sales'
                   OR TABLE_NAME LIKE '%\\_\\_entity27_catalog_cache'
                   OR TABLE_NAME LIKE '%\\_\\_entity32_purchase_lines_cache')
             ORDER BY TABLE_NAME,ORDINAL_POSITION LIMIT 5001'''
    # Whitelist information_schema before returning a table or field name.
    rows, _ = select(conn, sql, limit=MAX_SCHEMA_ROWS)
    tables = {}
    for row in rows:
        table, col = row.get('table_name'), row.get('column_name')
        if not public_source_table(table) or not _identifier(col):
            continue
        entry = tables.setdefault(table, {'columns': [], 'primary_key': [], 'fields': {}})
        entry['columns'].append({'name': col, 'type': str(row.get('data_type') or '')[:32]})
        if row.get('column_key') == 'PRI':
            entry['primary_key'].append(col)
    for entry in tables.values():
        entry['fields'] = field_groups(c['name'] for c in entry['columns'])
    return tables, len(rows) == MAX_SCHEMA_ROWS


def aggregate(conn, table, sql, params=(), limit=MAX_REPORT_ROWS):
    if table is not None and table not in PROBE_TABLES:
        raise ValueError('table_not_allowlisted')
    return select(conn, sql, params, limit)


def query_stats(conn, tables, start=EARLIEST, secret=None):
    secret = secret or secrets.token_bytes(32)
    stats, flags = {}, {}
    if 'hub_metrics_daily' in tables:
        q = '''SELECT source_code, scope_type, account_external_id, scope_external_id,
                     COUNT(*) AS `rows`, COUNT(DISTINCT metric_date) AS days,
                     MIN(metric_date) AS first_day, MAX(metric_date) AS last_day
               FROM hub_metrics_daily WHERE source_code IN ('avito','yandex_direct')
                 AND metric_date >= %s
               GROUP BY source_code,scope_type,account_external_id,scope_external_id
               ORDER BY source_code,scope_type,account_external_id LIMIT 101'''
        rows, trunc = aggregate(conn, 'hub_metrics_daily', q, (start,))
        stats['direct_metrics'] = [{**{k: row.get(k) for k in ('source_code','scope_type','rows','days','first_day','last_day')},
                                    'account_key': anonymize(row.get('account_external_id'),secret),
                                    'scope_key': anonymize(row.get('scope_external_id'),secret)} for row in rows]
        flags['direct_metrics_truncated'] = trunc
    else:
        stats['direct_metrics'] = []
    for label, table, datecol, ids in (
        ('direct_queries','hub_yandex_search_query_daily','metric_date',('account_id',)),
        ('metrica_goals','hub_yandex_metrica_daily','metric_date',('account_id','counter_id')),
        ('sales_lines','hub_sales_lines','movement_date',()),
        ('purchase_prices','hub_purchase_price_history','receipt_date',()),
    ):
        stats[label] = []
        if table not in tables or any(c not in {x['name'] for x in tables[table]['columns']} for c in (datecol,*ids)):
            continue
        cols = ','.join(ids)
        q = (f'SELECT {cols+"," if cols else ""} COUNT(*) AS `rows`, '
             f'MIN({datecol}) AS first_day,MAX({datecol}) AS last_day FROM {table} '
             f'WHERE {datecol}>=%s ' + (f'GROUP BY {cols} ' if cols else '') + 'LIMIT 101')
        rows, trunc = aggregate(conn, table, q, (start,))
        stats[label] = [{**{k:v for k,v in row.items() if k not in ids},
                         **{key+'_key': anonymize(row.get(key),secret) for key in ids}} for row in rows]
        flags[label+'_truncated'] = trunc
    return stats, flags


def build_report(conn):
    tables, truncated = discover_schema(conn)
    error_codes = []
    try:
        stats, flags = query_stats(conn, tables)
    except Exception:
        # Do not log raw database exceptions: they may contain connection data.
        stats, flags = {}, {'data_aggregates_error': 'metadata_or_aggregate_query_failed'}
        error_codes.append('bounded_aggregate_read_unavailable')
    scopes = classify_sources(tables, stats)
    if error_codes:
        scopes['direct_daily'] = {'status': 'ambiguous', 'reason_code': 'aggregate_read_unavailable'}
    if truncated:
        for key in ('direct_confirmed_contacts', 'sales_stock_movements'):
            if scopes[key]['status'] == 'missing':
                scopes[key]['status'] = 'ambiguous'
                scopes[key]['reason_code'] = 'schema_metadata_truncated'
    return {
        'schema': SCHEMA, 'tool_version': VERSION,
        'created_at_utc': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'mode': 'saved_only/read_only/no_api/no_changes',
        'data_start': EARLIEST, 'client_rows_exported': 0,
        'sql_changes_performed': 0, 'finance_inspected': False,
        'metadata_truncated': truncated,
        'table_count': len(tables), 'tables': tables,
        'coverage': stats, 'coverage_flags': flags,
        'business_readiness': scopes, 'error_codes': error_codes,
        'warning': ('Отсутствие агрегата не означает ноль обращений; присутствие поля или таблицы '
                    'не доказывает полноценный счётчик обращений или складских движений.'),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description='FELICE HUB 0.9.85: source metadata preflight (read-only)')
    parser.add_argument('--config', default=DEFAULT_CONFIG)
    parser.add_argument('--app-dir', default='/home/dima/sites/felice_private/hub/app')
    parser.add_argument('--output', default='FELICE_HUB_0_9_85_SOURCE_DIAG.json')
    args = parser.parse_args(argv)
    os.umask(0o077)
    conn = None
    try:
        conn = connect(args.config, Path(args.app_dir))
        report = build_report(conn)
        output = Path(args.output).expanduser().resolve()
        # Exclusive creation: never overwrite existing reports, configs or symlinks.
        with output.open('x', encoding='utf-8') as fp:
            fp.write(json.dumps(report, ensure_ascii=False, indent=2, default=str) + '\n')
        print(json.dumps({'status':'ok','output':str(output),'tables':report['table_count'],
                          'business_readiness':{k:v['status'] for k,v in report['business_readiness'].items()}},
                         ensure_ascii=False))
        return 0
    except Exception:
        # Deliberately never print raw exception text, configuration or SQL results.
        print('PRECHECK_BLOCKED: read-only database access/configuration/query failed; no data modified.',file=sys.stderr)
        return 2
    finally:
        if conn is not None:
            try:
                with conn.cursor() as cur:
                    cur.execute('ROLLBACK')
            except Exception:
                pass
            conn.close()


if __name__ == '__main__':
    raise SystemExit(main())