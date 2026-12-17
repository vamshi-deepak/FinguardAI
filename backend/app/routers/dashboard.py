from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.core.dependencies import get_current_user, get_scoped_organization_id
from app.db.store import DataStore
from app.services.analytics_service import (
    confirmed_fraud_counts_by,
    daily_transaction_trend,
    is_analyzed,
    is_confirmed_fraud,
    is_high_risk,
    risk_distribution,
    risk_score,
)

router = APIRouter()


@router.get('/summary')
def dashboard_summary(
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    transactions = DataStore.list_org_items('transactions', org_id, limit=10000)
    customers = DataStore.list_org_items('customers', org_id, limit=10000)
    investigations = DataStore.list_org_items('investigations', org_id, limit=10000)
    alerts = DataStore.list_org_items('alerts', org_id, limit=10000)

    high_risk_tx = [transaction for transaction in transactions if is_high_risk(transaction)]
    confirmed_fraud_tx = [transaction for transaction in transactions if is_confirmed_fraud(transaction)]
    flagged_tx = [
        transaction
        for transaction in transactions
        if str(transaction.get('status_label') or transaction.get('status') or '').strip().lower() == 'flagged'
    ]
    high_risk_customers = [
        customer
        for customer in customers
        if (risk_score(customer) or 0) >= 75
    ]
    active_cases = [
        investigation
        for investigation in investigations
        if str(investigation.get('status') or '').strip().lower() not in {'resolved', 'closed'}
    ]
    alerts.sort(key=lambda alert: str(alert.get('timestamp') or ''), reverse=True)
    investigations.sort(key=lambda item: str(item.get('timestamp') or ''), reverse=True)

    transaction_by_id = {
        str(transaction.get('transaction_id') or transaction.get('id')): transaction
        for transaction in transactions
    }
    recent_alerts = []
    for alert in alerts[:5]:
        current_alert = dict(alert)
        transaction = transaction_by_id.get(str(alert.get('transactionId') or alert.get('transaction_id') or ''))
        score = current_alert.get('riskScore')
        if score is None and transaction:
            score = transaction.get('riskScore')
        current_alert['riskScore'] = score
        recent_alerts.append(current_alert)

    fraud_by_country = [
        {'country': entry['name'], 'fraud': entry['value']}
        for entry in confirmed_fraud_counts_by(confirmed_fraud_tx, 'country', 'customerCountry')
    ]
    fraud_by_merchant = [
        {'merchant': entry['name'], 'value': entry['value']}
        for entry in confirmed_fraud_counts_by(confirmed_fraud_tx, 'merchantName', 'merchant_name')
    ]

    return {
        'status': 'ok',
        'organization_id': org_id,
        'organization_name': current_user.get('organization_name'),
        'summary': {
            'total_transactions': len(transactions),
            'high_risk_transactions': len(high_risk_tx),
            'confirmed_fraud_transactions': len(confirmed_fraud_tx),
            'flagged_transactions': len(flagged_tx),
            'high_risk_customers': len(high_risk_customers),
            'active_cases': len(active_cases),
            'total_alerts': len(alerts),
            'analyzed_transactions': sum(1 for transaction in transactions if is_analyzed(transaction)),
        },
        'risk_distribution': risk_distribution(transactions),
        'transaction_trend': daily_transaction_trend(transactions),
        'fraud_by_country': fraud_by_country,
        'fraud_by_merchant': fraud_by_merchant,
        'recent_alerts': recent_alerts,
        'recent_investigations': investigations[:5],
    }
