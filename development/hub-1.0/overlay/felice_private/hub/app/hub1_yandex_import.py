"""Validate existing Yandex collector inputs before non-null daily writes.

The published SQL schema cannot encode an unknown numeric cell as zero.
Validate a report in memory first; reject an incomplete batch with an explicit
diagnostic instead of refreshing old rows or fabricating a zero. This does not
assert that days omitted by the provider are zero, or that conversions are leads.
"""
from __future__ import annotations

import csv
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
import io


class IncompleteReport(RuntimeError):
    """Report cannot be faithfully represented by the native collector."""


MAX_COUNT = Decimal(9223372036854775807)
MAX_CONVERSIONS = Decimal('99999999999999.9999')
MAX_COST = Decimal('9999999999999999.99')


def _number(raw, field, *, integer=False, maximum=MAX_COUNT, scale=None):
    if raw is None or isinstance(raw, bool):
        raise IncompleteReport(f'missing or invalid {field}')
    try:
        value = Decimal(str(raw))
        if (not value.is_finite() or value < 0 or value > maximum or
                (integer and value != value.to_integral_value())):
            raise IncompleteReport(f'missing or invalid {field}')
        if scale is not None and value != value.quantize(Decimal(1).scaleb(-scale)):
            raise IncompleteReport(f'unrepresentable precision: {field}')
    except (InvalidOperation, ValueError, TypeError, OverflowError) as exc:
        raise IncompleteReport(f'missing or invalid {field}') from exc
    return int(value) if integer else value


def _day(raw, start, end, label):
    try:
        day = date.fromisoformat(raw)
        if day.isoformat() != raw or not str(start) <= raw <= str(end):
            raise ValueError()
    except (TypeError, ValueError) as exc:
        raise IncompleteReport(f'invalid or out-of-period date: {label}') from exc
    return raw


def direct_rows(raw, start, end, *, search=False):
    """Read the exact native TSV fields. A header-only report is not a zero row."""
    required = {'Date', 'CampaignId', 'Impressions', 'Clicks', 'Cost', 'Conversions'}
    if search:
        required |= {'AdGroupId', 'Query', 'MatchedKeyword', 'MatchType'}
    label = 'Direct search queries' if search else 'Direct daily campaigns'
    if not isinstance(raw, str):
        raise IncompleteReport(f'{label}: response is not TSV')
    try:
        reader = csv.DictReader(io.StringIO(raw.lstrip('\ufeff')), delimiter='\t', strict=True)
        headers = reader.fieldnames or []
        if not required <= set(headers) or len(headers) != len(set(headers)):
            raise IncompleteReport(f'{label}: missing or duplicate report columns')
        rows, seen = [], set()
        for row in reader:
            if None in row:
                raise IncompleteReport(f'{label}: unexpected cells')
            day = _day(row.get('Date'), start, end, label)
            cid = str(row.get('CampaignId') or '').strip()
            if not cid or not cid.isascii() or not cid.isdecimal() or int(cid) < 1:
                raise IncompleteReport(f'{label}: invalid campaign identity')
            row['CampaignId'] = cid
            if search:
                query = str(row.get('Query') or '').strip()[:1024]
                gid = row.get('AdGroupId')
                if not query or not gid or row.get('MatchedKeyword') is None or row.get('MatchType') is None:
                    raise IncompleteReport(f'{label}: missing query identity')
                # Same stored identity as the native row_hash (including truncation).
                identity = '|'.join((cid, str(gid), query,
                    str(row['MatchedKeyword'])[:1024], str(row['MatchType'])[:64])).lower()
                key = (day, identity)
            else:
                key = (day, cid)
            if key in seen:
                raise IncompleteReport(f'{label}: duplicate stored row identity')
            seen.add(key)
            row['Impressions'] = _number(row.get('Impressions'), label + ' Impressions', integer=True)
            row['Clicks'] = _number(row.get('Clicks'), label + ' Clicks', integer=True)
            row['Conversions'] = _number(row.get('Conversions'), label + ' Conversions',
                                         maximum=MAX_CONVERSIONS, scale=4)
            # Preserve the native two-decimal storage contract without a float round-trip.
            cost = _number(row.get('Cost'), label + ' Cost', maximum=MAX_COST)
            row['Cost'] = cost.quantize(Decimal('0.01'), rounding=ROUND_HALF_EVEN)
            rows.append(row)
        return rows
    except csv.Error as exc:
        raise IncompleteReport(f'{label}: malformed TSV') from exc


def metrica_goals(response):
    """An explicitly empty goals list differs from a missing response field."""
    if not isinstance(response, dict) or not isinstance(response.get('goals'), list):
        raise IncompleteReport('Metrica: missing goal definitions')
    goals, seen = [], set()
    for raw in response['goals']:
        if not isinstance(raw, dict):
            raise IncompleteReport('Metrica: invalid goal definition')
        gid = _number(raw.get('id'), 'Metrica goal id', integer=True)
        if gid < 1 or gid in seen:
            raise IncompleteReport('Metrica: invalid or duplicate goal id')
        seen.add(gid)
        goals.append(dict(raw, id=gid))
    return goals


def _metrica_days(response, fields, start, end, *, bounce=False):
    if not isinstance(response, dict) or not isinstance(response.get('data'), list):
        raise IncompleteReport('Metrica: missing daily report data')
    if response.get('sampled') not in (None, False) or (
            'sample_share' in response and _number(response['sample_share'], 'Metrica sample_share',
                                                     maximum=Decimal(1)) != 1):
        raise IncompleteReport('Metrica: sampled daily report')
    rows = response['data']
    if 'total_rows' in response and _number(response['total_rows'], 'Metrica total_rows',
                                            integer=True) != len(rows):
        raise IncompleteReport('Metrica: incomplete report pages')
    values = {}
    for row in rows:
        if not isinstance(row, dict):
            raise IncompleteReport('Metrica: invalid daily row')
        dims, metrics = row.get('dimensions'), row.get('metrics')
        if (not isinstance(dims, list) or len(dims) != 1 or
                not isinstance(dims[0], dict) or not isinstance(metrics, list) or
                len(metrics) != len(fields)):
            raise IncompleteReport('Metrica: missing daily metric cells')
        day = _day(dims[0].get('name'), start, end, 'Metrica')
        if day in values:
            raise IncompleteReport('Metrica: duplicate daily row')
        values[day] = [
            _number(raw, 'Metrica ' + field,
                    integer=not (bounce and idx == 3),
                    maximum=Decimal(100) if bounce and idx == 3 else MAX_COUNT)
            for idx, (field, raw) in enumerate(zip(fields, metrics))]
    return values


def metrica_daily(report, goals, start, end):
    """Validate all goal batches before any daily or per-goal SQL write.

    Only explicitly returned days are stored. Missing days/cells in a goal
    batch are not proof of zero; the entire daily batch stays unrefreshed.
    A known empty goal set has an empty sum, not a confirmed contact count.
    """
    base_fields = ['ym:s:visits', 'ym:s:users', 'ym:s:pageviews', 'ym:s:bounceRate']
    base = _metrica_days(report(base_fields), base_fields, start, end, bounce=True)
    by = {day: dict(zip(('visits', 'users', 'pageviews', 'bounce_rate'), values),
                    goal_reaches=0) for day, values in base.items()}
    goals_rows = []
    gids = [g['id'] for g in goals]
    for offset in range(0, len(gids), 15):
        chunk = gids[offset:offset+15]
        fields = [f'ym:s:goal{gid}reaches' for gid in chunk]
        observations = _metrica_days(report(fields), fields, start, end)
        if set(observations) != set(base):
            raise IncompleteReport('Metrica: goal report days do not match base report days')
        for day in sorted(observations):
            for gid, reaches in zip(chunk, observations[day]):
                by[day]['goal_reaches'] += reaches
                if by[day]['goal_reaches'] > MAX_COUNT:
                    raise IncompleteReport('Metrica: aggregate goal reaches exceed storage range')
                goals_rows.append((day, gid, reaches))
    return by, goals_rows
