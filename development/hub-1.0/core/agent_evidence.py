"""FELICE HUB 1.0: source-neutral *read-only* business evidence contracts.

This is not a connector or executor. It contains no database/API calls.
Never translate missing evidence to zero; never execute a draft.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
import hashlib
import json
from typing import Any, Iterable, Mapping


SCHEMA = "felice.hub.agent_evidence.v1"
VALID_SOURCE_STATES = frozenset({"available", "missing", "ambiguous", "partial"})
DIRECT_KINDS = frozenset({"form", "quiz", "attributed_call"})
QUANTITATIVE_DEMAND_KIND = "issue_to_customer"


class EvidenceError(ValueError):
    """Invalid input contract; the caller must not treat it as missing metric = 0."""


def _date(value: str | date) -> date:
    if isinstance(value, datetime):
        raise EvidenceError("Use an explicit calendar date, not an implicit datetime timezone")
    try:
        return value if isinstance(value, date) else date.fromisoformat(value)
    except (ValueError, TypeError) as exc:
        raise EvidenceError("Invalid ISO calendar date") from exc


def _days(start: str | date, end: str | date) -> tuple[date, ...]:
    a, b = _date(start), _date(end)
    if b < a or (b - a).days > 730:
        raise EvidenceError("Invalid or oversized reporting period")
    return tuple(a + timedelta(days=n) for n in range((b - a).days + 1))


def _whole_nonnegative(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int) and value >= 0:
        return value
    # No implicit rounding of source counters or strings like '37.41 руб.'
    return None


def _nonnegative_decimal(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        n = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return n if n.is_finite() and n >= 0 else None


def _state(value: str) -> str:
    if value not in VALID_SOURCE_STATES:
        raise EvidenceError("Unknown source state")
    return value


def _dates_covered(coverage_days: Iterable[str | date] | None, expected: tuple[date, ...]) -> set[date]:
    # Coverage is explicit from an authorized reader, NEVER inferred from event dates.
    if coverage_days is None:
        return set()
    covered = {_date(day) for day in coverage_days}
    if not covered.issubset(set(expected)):
        raise EvidenceError("Coverage days lie outside the requested period")
    return covered


def _counter_result(metric: str, state: str, count: int | None,
                    covered: set[date], expected: tuple[date, ...],
                    problems: Iterable[str]) -> dict[str, Any]:
    problems = sorted(set(problems))
    complete = state == "available" and len(covered) == len(expected) and not problems and count is not None
    status = "verified" if complete else (
        "missing" if state == "missing" else "ambiguous" if state == "ambiguous" else "partial")
    return {
        "schema": SCHEMA, "metric": metric, "status": status,
        "confirmed_value": count if state == "available" else None,
        "complete_value": count if complete else None,
        "coverage_days": len(covered), "expected_days": len(expected),
        "complete": complete, "reasons": problems or ([] if complete else ["source_or_coverage_incomplete"]),
    }


def avito_account_contacts(rows: Iterable[Mapping[str, Any]], *, account_id: str,
                            period_start: str, period_end: str,
                            coverage_days: Iterable[str] | None,
                            source_state: str = "available") -> dict[str, Any]:
    """Read a trusted per-account daily counter; never fabricate item-level coverage."""
    expected = _days(period_start, period_end)
    covered = _dates_covered(coverage_days, expected)
    state = _state(source_state)
    seen: dict[date, int] = {}
    issues: set[str] = set()
    if not account_id:
        raise EvidenceError("Avito account must be explicit")
    for row in rows:
        if row.get("source_code") != "avito" or row.get("scope_type") != "account":
            continue
        if str(row.get("account_external_id")) != account_id:
            continue
        try:
            d = _date(row.get("metric_date"))
        except EvidenceError:
            issues.add("invalid_metric_date")
            continue
        if d not in expected:
            continue
        n = _whole_nonnegative(row.get("contacts"))
        if n is None:
            issues.add("contacts_missing_or_invalid")
            continue
        if d in seen and seen[d] != n:
            issues.add("conflicting_daily_rows")
            continue
        seen[d] = n
    if covered - set(seen):
        issues.add("day_claimed_covered_without_counter")
    if set(seen) - covered:
        issues.add("unverified_daily_coverage")
    count = sum(seen[d] for d in covered if d in seen) if state == "available" else None
    result = _counter_result("avito_contacts", state, count, covered, expected, issues)
    result["account_id"] = account_id
    result["period"] = {"start": period_start, "end": period_end}
    return result


def compare_avito_periods(previous: Mapping[str, Any], current: Mapping[str, Any]) -> dict[str, Any]:
    """Strictly compare counters of the same account and equal-length windows."""
    if previous.get("account_id") != current.get("account_id") or not previous.get("account_id"):
        raise EvidenceError("Avito accounts cannot be mixed")
    if previous.get("expected_days") != current.get("expected_days"):
        raise EvidenceError("Comparison windows must have equal lengths")
    if not previous.get("complete") or not current.get("complete"):
        return {"status": "partial", "growth_pct": None,
                "reason": "one_or_both_periods_not_complete"}
    a, b = previous["complete_value"], current["complete_value"]
    delta = b - a
    return {
        "status": "verified", "account_id": current["account_id"],
        "before": a, "after": b, "delta": delta,
        "growth_pct": None if a == 0 else round(100 * delta / a, 2),
        "reason": "zero_denominator" if a == 0 else None,
    }


def _event_day(value: Any) -> date | None:
    """Attribution events require an offset-aware timestamp; never guess local TZ."""
    if not isinstance(value, str):
        return None
    try:
        tm = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return tm.date() if tm.tzinfo is not None and tm.utcoffset() is not None else None
    except (ValueError, TypeError):
        return None


def direct_confirmed_contacts(events: Iterable[Mapping[str, Any]], *,
                              account_id: str, period_start: str, period_end: str,
                              coverage_days: Iterable[str] | None,
                              source_state: str = "available") -> dict[str, Any]:
    """Count verified Direct-origin events, deduplicating only provider event deliveries.

    Metrica goal reaches, Direct conversion totals and search queries are NOT events.
    Separate contacts from the same person are separate if they have distinct IDs.
    """
    expected = _days(period_start, period_end)
    covered = _dates_covered(coverage_days, expected)
    state = _state(source_state)
    if not account_id:
        raise EvidenceError("Direct account must be explicit")
    seen: dict[tuple[str, str], tuple] = {}
    issues: set[str] = set()
    for event in events:
        if str(event.get("account_id")) != account_id:
            continue
        d = _event_day(event.get("occurred_at"))
        if d not in expected:
            if d is None:
                issues.add("event_has_no_trusted_timezone")
            continue
        kind = event.get("kind")
        if kind not in DIRECT_KINDS:
            # Attribution / conversion counters are not contact events.
            if kind in ("goal_reach", "conversion", "click", "query"):
                continue
            issues.add("event_kind_unclassified")
            continue
        # All three are needed: true attribution, traceable evidence and source label.
        if (event.get("source") != "yandex_direct"
                or event.get("attribution_verified") is not True
                or not event.get("attribution_evidence_id")):
            issues.add("direct_attribution_not_verified")
            continue
        provider = event.get("provider")
        event_id = event.get("event_id")
        if not isinstance(provider, str) or not provider or not isinstance(event_id, str) or not event_id:
            issues.add("event_id_missing")
            continue
        key = (provider, event_id)
        signature = (d, kind, event.get("attribution_evidence_id"))
        if key in seen and seen[key] != signature:
            issues.add("conflicting_event_delivery")
            continue
        seen[key] = signature
        if d not in covered:
            issues.add("event_outside_verified_coverage")
    count = sum(1 for (d, _, _) in seen.values() if d in covered) if state == "available" else None
    result = _counter_result("direct_confirmed_contacts", state, count, covered, expected, issues)
    result["account_id"] = account_id
    result["period"] = {"start": period_start, "end": period_end}
    # This is known *verified event count*, not proof that all sources are connected.
    result["count_semantics"] = "unique_verified_provider_events_only"
    return result


def direct_cost_per_contact(contacts: Mapping[str, Any], spend: Any, *,
                            spend_proven: bool, spend_account_id: str,
                            spend_period_start: str, spend_period_end: str) -> dict[str, Any]:
    """Cost only with matched scope, period, known spend and complete contact coverage."""
    period = contacts.get("period") or {}
    n = contacts.get("complete_value")
    s = _nonnegative_decimal(spend)
    if not (contacts.get("complete") and spend_proven is True
            and spend_account_id == contacts.get("account_id")
            and spend_period_start == period.get("start")
            and spend_period_end == period.get("end") and s is not None):
        return {"status": "unavailable", "cost_per_contact": None,
                "reason": "spend_or_contact_scope_not_verified"}
    if n == 0:
        return {"status": "unavailable", "cost_per_contact": None,
                "reason": "zero_confirmed_contacts"}
    return {"status": "verified", "cost_per_contact": str((s / Decimal(n)).quantize(Decimal("0.01"))),
            "currency": "RUB"}


def quantitative_demand(movements: Iterable[Mapping[str, Any]], *,
                        sku: str, warehouse_id: str, unit: str,
                        period_start: str, period_end: str,
                        coverage_days: Iterable[str] | None,
                        source_state: str = "available") -> dict[str, Any]:
    """Only verified issue-to-customer can count as physical demand.

    Receipts, transfers, adjustments, returns, sales revenue lines and stock
    snapshots MUST NOT be classified as demand quantities.
    """
    expected = _days(period_start, period_end)
    covered = _dates_covered(coverage_days, expected)
    state = _state(source_state)
    if not sku or not warehouse_id or not unit:
        raise EvidenceError("SKU, warehouse and unit are required")
    seen: dict[str, tuple[date, Decimal]] = {}
    issues: set[str] = set()
    for row in movements:
        if str(row.get("sku")) != sku or str(row.get("warehouse_id")) != warehouse_id:
            continue
        if row.get("movement_type") != QUANTITATIVE_DEMAND_KIND:
            continue
        if row.get("is_primary_verified") is not True or not row.get("source_id"):
            issues.add("movement_not_primary_verified")
            continue
        if row.get("unit") != unit:
            issues.add("movement_unit_mismatch")
            continue
        d = None
        try:
            d = _date(row.get("movement_date"))
        except EvidenceError:
            issues.add("movement_date_invalid")
            continue
        if d not in expected:
            continue
        qty = _nonnegative_decimal(row.get("qty"))
        if qty is None or qty <= 0:
            issues.add("quantity_invalid")
            continue
        record_id = str(row.get("source_id"))
        signature = (d, qty)
        if record_id in seen and seen[record_id] != signature:
            issues.add("conflicting_movement_id")
            continue
        seen[record_id] = signature
        if d not in covered:
            issues.add("movement_outside_verified_coverage")
    total = sum((qty for day, qty in seen.values() if day in covered), Decimal(0)) if state == "available" else None
    result = _counter_result("verified_issue_quantity", state, len(seen) if total is not None else None,
                             covered, expected, issues)
    # Clear separation between record count (audit) and quantity (units).
    result["record_count"] = result.pop("confirmed_value")
    result.pop("complete_value")
    result["quantity_observed"] = str(total) if total is not None else None
    result["quantity_complete"] = str(total) if result["complete"] else None
    result["sku"] = sku
    result["warehouse_id"] = warehouse_id
    result["unit"] = unit
    result["period"] = {"start": period_start, "end": period_end}
    result["movement_count"] = len(seen) if state == "available" else None
    result["issue_daily"] = {day.isoformat(): str(sum((q for d, q in seen.values() if d == day), Decimal(0)))
                             for day in expected} if result["complete"] else None
    return result


def baseline_demand_forecast(demand: Mapping[str, Any], *,
                             stock_available: Any, stock_verified: bool,
                             stock_unit: str, min_covered_days: int = 28) -> dict[str, Any]:
    """A reproducible 14/30-day baseline; NOT an approved purchase order.

    Backtest uses the last 14 known days when enough verified history exists.
    No lead-time, safety-stock or supplier values are invented.
    """
    stock = _nonnegative_decimal(stock_available)
    if (not demand.get("complete") or demand.get("metric") != "verified_issue_quantity"
            or demand.get("expected_days", 0) < min_covered_days
            or stock_verified is not True or stock is None or stock_unit != demand.get("unit")
            or not isinstance(demand.get("issue_daily"), dict)):
        return {"status": "unavailable", "reason": "quantity_coverage_or_stock_not_verified",
                "expected_14d": None, "expected_30d": None, "purchase_order": None}
    vals = [Decimal(q) for _, q in sorted(demand["issue_daily"].items())]
    mean = sum(vals, Decimal(0)) / Decimal(len(vals))
    projection = lambda n: str((mean * Decimal(n)).quantize(Decimal("0.01")))
    backtest = None
    if len(vals) >= 42:
        training, holdout = vals[:-14], vals[-14:]
        baseline = sum(training, Decimal(0)) / Decimal(len(training))
        projected = baseline * 14
        actual = sum(holdout, Decimal(0))
        backtest = {"holdout_days": 14,
                    "predicted_units": str(projected.quantize(Decimal("0.01"))),
                    "actual_units": str(actual),
                    "absolute_error_units": str(abs(projected - actual).quantize(Decimal("0.01")))}
    return {
        "status": "baseline_verified_inputs", "sku": demand["sku"],
        "warehouse_id": demand["warehouse_id"], "unit": demand["unit"],
        "covered_days": len(vals), "available_units": str(stock),
        "expected_14d": projection(14), "expected_30d": projection(30),
        "backtest": backtest, "purchase_order": None,
        "limitations": ["simple_daily_mean_not_seasonal_forecast",
                        "supplier_lead_time_and_safety_stock_not_established",
                        "no_automatic_purchase_or_warehouse_write"],
    }


def make_draft(*, domain: str, account_id: str, object_id: str,
               action_kind: str, before: Mapping[str, Any], after: Mapping[str, Any],
               evidence_refs: Iterable[str], expected_kpi: str,
               rationale: str, risks: Iterable[str] = ()) -> dict[str, Any]:
    """Draft is deliberately not executable, not approvable by old task buttons."""
    if domain not in {"avito", "direct", "sales"}:
        raise EvidenceError("Unsupported HUB domain")
    refs = sorted(set(evidence_refs))
    if not (account_id and object_id and action_kind and expected_kpi and rationale and refs):
        raise EvidenceError("A draft needs exact scope, object, KPI, rationale and evidence")
    if before == after:
        raise EvidenceError("Draft change must contain a real before/after diff")
    canonical = {"domain": domain, "account_id": account_id, "object_id": object_id,
                 "kind": action_kind, "before": dict(before), "after": dict(after),
                 "evidence_refs": refs}
    digest = hashlib.sha256(json.dumps(canonical, ensure_ascii=False,
                                       sort_keys=True, default=str).encode("utf-8")).hexdigest()[:20]
    return {
        "schema": SCHEMA, "proposal_id": "hubdraft_" + digest,
        **canonical, "expected_kpi": expected_kpi, "rationale": rationale,
        "risks": sorted(set(risks)), "approval_status": "draft",
        "execution_status": "not_supported", "execution_enabled": False,
        "approval_token": None, "external_attempts": 0,
    }