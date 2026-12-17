from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta, timezone
from math import isfinite
from typing import Any


_HIGH_RISK_STATUSES = {'high risk', 'suspicious', 'fraud', 'fraudulent'}
_ANALYZED_STATUSES = _HIGH_RISK_STATUSES | {'review', 'legitimate', 'low risk', 'medium risk'}


def risk_score(transaction: dict[str, Any]) -> float | None:
    value = transaction.get('riskScore')
    if value is None:
        value = transaction.get('risk_score')
    try:
        score = float(value)
    except (TypeError, ValueError):
        return None
    return score if isfinite(score) else None


def _fraud_status(transaction: dict[str, Any]) -> str:
    return str(transaction.get('fraudStatus') or transaction.get('fraud_status') or '').strip().lower()


def is_high_risk(transaction: dict[str, Any]) -> bool:
    outcome = str(transaction.get('fraudOutcome') or '').strip().lower()
    if outcome == 'not fraud':
        return False
    if outcome == 'fraud':
        return True
    score = risk_score(transaction)
    return (score is not None and score >= 75) or _fraud_status(transaction) in _HIGH_RISK_STATUSES


def is_confirmed_fraud(transaction: dict[str, Any]) -> bool:
    outcome = str(transaction.get('fraudOutcome') or '').strip().lower()
    return outcome == 'fraud' or _fraud_status(transaction) in {'fraud', 'fraudulent'}


def is_analyzed(transaction: dict[str, Any]) -> bool:
    return (
        risk_score(transaction) is not None
        or str(transaction.get('fraudOutcome') or '').strip().lower() in {'fraud', 'not fraud'}
        or _fraud_status(transaction) in _ANALYZED_STATUSES
    )


def risk_distribution(transactions: list[dict[str, Any]]) -> list[dict[str, int | str]]:
    buckets = {'Low': 0, 'Medium': 0, 'High': 0, 'Critical': 0, 'Not analyzed': 0}
    for transaction in transactions:
        outcome = str(transaction.get('fraudOutcome') or '').strip().lower()
        if outcome == 'fraud':
            buckets['Critical'] += 1
            continue
        if outcome == 'not fraud':
            buckets['Low'] += 1
            continue
        score = risk_score(transaction)
        status = _fraud_status(transaction)
        if score is not None:
            if score >= 90:
                buckets['Critical'] += 1
            elif score >= 75:
                buckets['High'] += 1
            elif score >= 50:
                buckets['Medium'] += 1
            else:
                buckets['Low'] += 1
        elif status in {'fraud', 'fraudulent'}:
            buckets['Critical'] += 1
        elif status in {'high risk', 'suspicious'}:
            buckets['High'] += 1
        elif status == 'review':
            buckets['Medium'] += 1
        elif status in {'legitimate', 'low risk'}:
            buckets['Low'] += 1
        else:
            buckets['Not analyzed'] += 1
    return [{'name': name, 'value': count} for name, count in buckets.items()]


def _transaction_datetime(transaction: dict[str, Any]) -> datetime | None:
    value = transaction.get('timestamp') or transaction.get('date')
    if isinstance(value, datetime):
        parsed = value
    elif value:
        try:
            parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def daily_transaction_trend(
    transactions: list[dict[str, Any]],
    days: int = 30,
    today: date | None = None,
) -> list[dict[str, int | str]]:
    last_day = today or datetime.now(timezone.utc).date()
    start_day = last_day - timedelta(days=days - 1)
    buckets: dict[date, dict[str, int]] = {
        start_day + timedelta(days=offset): {'transactions': 0, 'high_risk': 0, 'confirmed_fraud': 0}
        for offset in range(days)
    }

    for transaction in transactions:
        timestamp = _transaction_datetime(transaction)
        if timestamp is None or timestamp.date() not in buckets:
            continue
        counts = buckets[timestamp.date()]
        counts['transactions'] += 1
        if is_high_risk(transaction):
            counts['high_risk'] += 1
        if is_confirmed_fraud(transaction):
            counts['confirmed_fraud'] += 1

    return [
        {
            'date': day.isoformat(),
            'label': day.strftime('%b %d'),
            **counts,
        }
        for day, counts in buckets.items()
    ]


def monthly_transaction_trend(
    transactions: list[dict[str, Any]],
    months: int = 12,
    current_month: date | None = None,
) -> list[dict[str, int | str]]:
    month_anchor = current_month or datetime.now(timezone.utc).date()
    month_index = month_anchor.year * 12 + month_anchor.month - 1
    buckets: dict[tuple[int, int], dict[str, int]] = {}
    for offset in reversed(range(months)):
        index = month_index - offset
        year, month = divmod(index, 12)
        buckets[(year, month + 1)] = {'transactions': 0, 'high_risk': 0, 'confirmed_fraud': 0}

    for transaction in transactions:
        timestamp = _transaction_datetime(transaction)
        if timestamp is None:
            continue
        key = (timestamp.year, timestamp.month)
        counts = buckets.get(key)
        if counts is None:
            continue
        counts['transactions'] += 1
        if is_high_risk(transaction):
            counts['high_risk'] += 1
        if is_confirmed_fraud(transaction):
            counts['confirmed_fraud'] += 1

    return [
        {
            'month': datetime(year, month, 1, tzinfo=timezone.utc).strftime('%b %Y'),
            'transactions': counts['transactions'],
            'high_risk': counts['high_risk'],
            'confirmed_fraud': counts['confirmed_fraud'],
        }
        for (year, month), counts in buckets.items()
    ]


def high_risk_counts_by(
    transactions: list[dict[str, Any]],
    field: str,
    fallback_field: str | None = None,
) -> list[dict[str, int | str]]:
    counts: Counter[str] = Counter()
    for transaction in transactions:
        if not is_high_risk(transaction):
            continue
        value = transaction.get(field)
        if not value and fallback_field:
            value = transaction.get(fallback_field)
        counts[str(value or 'Unknown')] += 1
    return [{'name': name, 'value': count} for name, count in counts.most_common(8)]


def confirmed_fraud_counts_by(
    transactions: list[dict[str, Any]],
    field: str,
    fallback_field: str | None = None,
) -> list[dict[str, int | str]]:
    counts: Counter[str] = Counter()
    for transaction in transactions:
        if not is_confirmed_fraud(transaction):
            continue
        value = transaction.get(field)
        if not value and fallback_field:
            value = transaction.get(fallback_field)
        counts[str(value or 'Unknown')] += 1
    return [{'name': name, 'value': count} for name, count in counts.most_common(8)]
