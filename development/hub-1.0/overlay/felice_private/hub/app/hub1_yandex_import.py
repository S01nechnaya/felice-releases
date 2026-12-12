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
import json
import re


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


def direct_rows(raw, start, end, *, search=False, geography=False):
    """Read the exact native TSV fields. A header-only report is not a zero row."""
    required = {'Date', 'CampaignId', 'Impressions', 'Clicks', 'Cost', 'Conversions'}
    if search and geography:
        raise ValueError('query and geography reports are distinct')
    if geography:
        required |= {'LocationOfPresenceId', 'LocationOfPresenceName'}
    if search:
        required |= {'AdGroupId', 'Query', 'MatchedKeyword', 'MatchType'}
    label = 'Direct geography' if geography else ('Direct search queries' if search else 'Direct daily campaigns')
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
            elif geography:
                rid = row.get('LocationOfPresenceId')
                name = row.get('LocationOfPresenceName')
                if rid in ('--', '0'):
                    rid, name = 'unknown', None
                elif (not isinstance(rid, str) or not re.fullmatch(r'[1-9][0-9]{0,18}', rid)
                      or not isinstance(name, str) or not name.strip() or len(name) > 160
                      or any(ord(ch) < 32 for ch in name)):
                    raise IncompleteReport(f'{label}: invalid presence region')
                row['LocationOfPresenceId'], row['LocationOfPresenceName'] = rid, name
                key = (day, cid, rid)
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


# Only the active documented branch of each native BiddingStrategy is a
# current setting. Other branches, DailyBudget, bid ceilings and actual
# spend are NOT campaign budget limits. No transport is introduced here.
_BUDGET_BRANCHES = {
    'AVERAGE_CPC': 'AverageCpc', 'AVERAGE_CPA': 'AverageCpa',
    'AVERAGE_CPA_MULTIPLE_GOALS': 'AverageCpaMultipleGoals',
    'AVERAGE_CRR': 'AverageCrr', 'PAY_FOR_CONVERSION': 'PayForConversion',
    'PAY_FOR_CONVERSION_MULTIPLE_GOALS': 'PayForConversionMultipleGoals',
    'PAY_FOR_CONVERSION_CRR': 'PayForConversionCrr',
    'WB_MAXIMUM_CLICKS': 'WbMaximumClicks',
    'WB_MAXIMUM_CONVERSION_RATE': 'WbMaximumConversionRate',
    'MAX_PROFIT': 'MaxProfit', 'PAY_FOR_CONVERSION_MAX_PROFIT': 'PayForConversionMaxProfit',
    'HIGHEST_POSITION': 'HighestPosition',
}
_BUDGET_SCHEMA = 'felice.hub.direct_channel_limits.v1'


def _budget_currency(value):
    # Explicit provider currency, not the daily report's default currency.
    return value if isinstance(value, str) and re.fullmatch(r'[A-Z]{3}', value) else None


def _positive_micros(raw):
    # API long: reject floats, bools, nulls and zero rather than rounding.
    if type(raw) is int and 0 < raw <= int(MAX_COUNT):
        return raw
    return None


def _period_budget(raw):
    if not isinstance(raw, dict):
        return None
    amount = _positive_micros(raw.get('SpendLimit'))
    start, end = raw.get('StartDate'), raw.get('EndDate')
    auto = raw.get('AutoContinue')
    try:
        if (date.fromisoformat(start).isoformat() != start or
                date.fromisoformat(end).isoformat() != end or start > end):
            return None
    except (ValueError, TypeError):
        return None
    if amount is None or auto not in ('YES', 'NO'):
        return None
    return {'amount_micros': amount, 'from': start, 'to': end, 'auto_continue': auto}


def campaign_budget_snapshot(campaign):
    """Project a current observation, never a sum or an executable setting.

    Null/unsupported/conflicting limits remain absent. A valid independent
    channel survives the other channel being unknown. The native upsert
    replaces the whole snapshot, so fallback replies do not retain stale limits.
    """
    if not isinstance(campaign, dict):
        return None
    currency = _budget_currency(campaign.get('Currency'))
    campaign_type = campaign.get('Type')
    key = {'TEXT_CAMPAIGN': 'TextCampaign', 'UNIFIED_CAMPAIGN': 'UnifiedCampaign'}.get(campaign_type) if isinstance(campaign_type, str) else None
    body = campaign.get(key) if key else None
    bidding = body.get('BiddingStrategy') if isinstance(body, dict) else None
    if not currency or not isinstance(bidding, dict):
        return None
    limits = []
    for channel in ('Search', 'Network'):
        mode = bidding.get(channel)
        strategy = mode.get('BiddingStrategyType') if isinstance(mode, dict) else None
        branch = mode.get(_BUDGET_BRANCHES.get(strategy, '')) if isinstance(strategy, str) else None
        if not isinstance(branch, dict):
            continue
        weekly = branch.get('WeeklySpendLimit')
        period = branch.get('CustomPeriodBudget')
        declared = branch.get('BudgetType')
        # Even with a declared type, contradictory non-null fields are not
        # evidence for one unambiguous budget. No inference from NETWORK_DEFAULT.
        if weekly is not None and period is not None:
            continue
        if weekly is not None and declared in (None, 'WEEKLY_BUDGET'):
            amount = _positive_micros(weekly)
            if amount is None:
                continue
            value = {'kind': 'weekly', 'amount_micros': amount}
        elif period is not None and declared in (None, 'CUSTOM_PERIOD_BUDGET'):
            value = _period_budget(period)
            if value is None:
                continue
            value['kind'] = 'custom_period'
        else:
            continue
        limits.append(dict(value, channel=channel, strategy_type=strategy))
    return {'schema': _BUDGET_SCHEMA, 'currency': currency, 'limits': limits} if limits else None


def saved_budget_snapshot(raw):
    """Validate persisted JSON before exposing only the known bounded fields."""
    if not isinstance(raw, dict) or raw.get('schema') != _BUDGET_SCHEMA:
        return None
    currency = _budget_currency(raw.get('currency'))
    limits = raw.get('limits')
    if not currency or not isinstance(limits, list) or not 1 <= len(limits) <= 2:
        return None
    seen, safe = set(), []
    for item in limits:
        if not isinstance(item, dict):
            return None
        channel, strategy, kind = (item.get(k) for k in ('channel', 'strategy_type', 'kind'))
        amount = _positive_micros(item.get('amount_micros'))
        if (channel not in ('Search', 'Network') or channel in seen or
                not isinstance(strategy, str) or strategy not in _BUDGET_BRANCHES or amount is None):
            return None
        if kind == 'weekly':
            value = {'kind': kind, 'amount_micros': amount}
        elif kind == 'custom_period':
            value = _period_budget({'SpendLimit': amount, 'StartDate': item.get('from'),
                                    'EndDate': item.get('to'), 'AutoContinue': item.get('auto_continue')})
            if value is None:
                return None
            value['kind'] = kind
        else:
            return None
        seen.add(channel)
        safe.append(dict(value, channel=channel, strategy_type=strategy))
    return {'schema': _BUDGET_SCHEMA, 'currency': currency, 'limits': safe}


def project_campaign_budget(row):
    """Do not leak arbitrary native campaign settings into management evidence."""
    raw = row.pop('settings_json', None)
    try:
        settings = json.loads(raw) if isinstance(raw, str) else raw
    except (ValueError, TypeError):
        settings = None
    snapshot = saved_budget_snapshot(settings.get('direct_budget_snapshot')) if (
        isinstance(settings, dict) and settings.get('live_api') is True) else None
    # Keep one scalar for the existing native record serializer.
    row['budget_observation_json'] = json.dumps(snapshot, separators=(',', ':')) if snapshot else None
    geography = saved_geography_snapshot(settings.get('direct_geography_snapshot')) if (
        isinstance(settings, dict) and settings.get('live_api') is True) else None
    row['geography_observation_json'] = json.dumps(geography, ensure_ascii=False, separators=(',', ':')) if geography else None
    return row


def budget_observation_lines(snapshot):
    """Human-readable channel limits, without combining them or claiming spend."""
    snapshot = saved_budget_snapshot(snapshot)
    if not snapshot:
        return []
    lines = []
    for item in snapshot['limits']:
        channel = 'Поиск' if item['channel'] == 'Search' else 'РСЯ'
        amount = format(Decimal(item['amount_micros']).scaleb(-6), 'f').rstrip('0').rstrip('.')
        # rstrip must not strip integer zeroes: scaleb(-6) always has six fractional digits.
        period = 'в неделю' if item['kind'] == 'weekly' else (
            f"за {item['from']} — {item['to']}; автопродление: " +
            ('да' if item['auto_continue'] == 'YES' else 'нет'))
        lines.append(f"{channel}: {amount} {snapshot['currency']} {period} ({item['strategy_type']})")
    return lines


# The region dimension is LocationOfPresenceId, NOT the configured target
# regions. Persist a latest exact-window observation in native settings_json,
# not extra daily campaign totals (which could contaminate native reports).
_GEOGRAPHY_SCHEMA = 'felice.hub.direct_presence_regions.v1'
_GEOGRAPHY_FIELDS = ('Impressions', 'Clicks', 'Cost', 'Conversions')
_GEOGRAPHY_LIMIT = 40000


def geography_snapshots(raw, daily, start, end):
    """Validate and reconcile segmented rows with the same daily report.

    No absent day/region is inferred to have zero traffic. Only the exact
    requested window can be used; reconciliation is not provider completeness.
    """
    rows = direct_rows(raw, start, end, geography=True)
    daily_by = {(r['Date'], r['CampaignId']): [r[k] for k in _GEOGRAPHY_FIELDS] for r in daily}
    actual, groups, names = {}, {}, {}
    for r in rows:
        day, cid, rid = (r[k] for k in ('Date', 'CampaignId', 'LocationOfPresenceId'))
        name = r['LocationOfPresenceName']
        if rid in names and names[rid] != name:
            raise IncompleteReport('Direct geography: conflicting region names')
        names[rid] = name
        sums = actual.setdefault((day, cid), [0, 0, Decimal(0), Decimal(0)])
        total = groups.setdefault(cid, {}).setdefault(rid, [0, 0, Decimal(0), Decimal(0)])
        for i, key in enumerate(_GEOGRAPHY_FIELDS):
            sums[i] += r[key]
            total[i] += r[key]
    if set(actual) != set(daily_by) or any(actual[k] != daily_by[k] for k in actual):
        raise IncompleteReport('Direct geography: segmented totals differ from daily campaigns')
    snapshots = {}
    for cid, regions in groups.items():
        snap = {'schema': _GEOGRAPHY_SCHEMA, 'dimension': 'LocationOfPresenceId',
                'currency': 'RUB', 'from': str(start), 'to': str(end),
                'saved_days': sorted(day for day, c in actual if c == cid),
                'regions': [{'region_id': rid, 'region_name': names[rid],
                             'impressions': values[0], 'clicks': values[1],
                             'spend': format(values[2], 'f'),
                             'conversions': format(values[3], 'f')}
                            for rid, values in sorted(regions.items())]}
        safe = saved_geography_snapshot(snap)
        if safe is None:
            raise IncompleteReport('Direct geography: snapshot exceeds safe storage or invalid aggregate')
        snapshots[cid] = safe
    return snapshots


def saved_geography_snapshot(raw):
    """Validate the persisted projection; reject rather than truncate."""
    if (not isinstance(raw, dict) or raw.get('schema') != _GEOGRAPHY_SCHEMA
            or raw.get('dimension') != 'LocationOfPresenceId' or raw.get('currency') != 'RUB'):
        return None
    start, end, days, regions = (raw.get(k) for k in ('from', 'to', 'saved_days', 'regions'))
    try:
        _day(start, start, end, 'Direct geography')
        _day(end, start, end, 'Direct geography')
        if not isinstance(days, list) or not days or not isinstance(regions, list) or not regions:
            return None
        if days != sorted(set(days)):
            return None
        for day in days:
            _day(day, start, end, 'Direct geography')
        seen, safe = set(), []
        for row in regions:
            if not isinstance(row, dict):
                return None
            rid, name = row.get('region_id'), row.get('region_name')
            if not isinstance(rid, str) or rid in seen:
                return None
            if rid == 'unknown':
                if name is not None:
                    return None
            elif (not re.fullmatch(r'[1-9][0-9]{0,18}', rid) or not isinstance(name, str)
                  or not name.strip() or len(name) > 160 or any(ord(ch) < 32 for ch in name)):
                return None
            seen.add(rid)
            safe.append({'region_id': rid, 'region_name': name,
                         'impressions': _number(row.get('impressions'), 'region impressions', integer=True),
                         'clicks': _number(row.get('clicks'), 'region clicks', integer=True),
                         'spend': format(_number(row.get('spend'), 'region spend', maximum=MAX_COST, scale=2), 'f'),
                         'conversions': format(_number(row.get('conversions'), 'region conversions',
                                                        maximum=MAX_CONVERSIONS, scale=4), 'f')})
        value = {'schema': _GEOGRAPHY_SCHEMA, 'dimension': 'LocationOfPresenceId',
                 'currency': 'RUB', 'from': start, 'to': end, 'saved_days': days,
                 'regions': sorted(safe, key=lambda x: x['region_id'])}
        if len(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')) > _GEOGRAPHY_LIMIT:
            return None
        return value
    except (IncompleteReport, TypeError, ValueError):
        return None
