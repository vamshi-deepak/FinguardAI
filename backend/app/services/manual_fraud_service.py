from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException

from app.db.store import DataStore


def _record_id(prefix: str, organization_id: str, transaction_id: str) -> str:
    value = uuid.uuid5(uuid.NAMESPACE_URL, f'finguard:{organization_id}:{transaction_id}').hex[:12].upper()
    return f'{prefix}-{value}'


def investigation_id_for(organization_id: str, transaction_id: str) -> str:
    return _record_id('INV', organization_id, transaction_id)


def _find_investigation(organization_id: str, transaction_id: str) -> dict[str, Any] | None:
    records = DataStore.list_org_items('investigations', organization_id, limit=10000)
    return next(
        (
            item for item in records
            if str(item.get('transactionId') or item.get('transaction_id') or '') == transaction_id
        ),
        None,
    )


def _find_manual_alert(organization_id: str, alert_id: str | None) -> dict[str, Any] | None:
    if not alert_id:
        return None
    return DataStore.get_org_item('alerts', 'alert_id', alert_id, organization_id=organization_id)


def flag_transaction_for_investigation(
    transaction_id: str,
    organization_id: str,
    current_user: dict[str, Any],
    reason: str,
) -> dict[str, Any]:
    transaction = DataStore.get_org_item(
        'transactions',
        'transaction_id',
        transaction_id,
        organization_id=organization_id,
    )
    if not transaction:
        raise HTTPException(status_code=404, detail='Transaction not found for your organization.')

    investigation = _find_investigation(organization_id, transaction_id)
    if investigation and str(investigation.get('status') or '').lower() in {'open', 'investigating', 'escalated'}:
        raise HTTPException(status_code=409, detail='This transaction already has an active investigation.')
    if investigation and str(investigation.get('fraudOutcome') or '').lower() == 'fraud':
        raise HTTPException(status_code=409, detail='This transaction has already been confirmed as fraud.')

    now = datetime.now(timezone.utc).isoformat()
    customer_name = str(transaction.get('customerName') or transaction.get('customer_name') or 'Unknown customer')
    investigation_id = investigation_id_for(organization_id, transaction_id)
    alert_id = f"AL-{uuid.uuid4().hex[:12].upper()}"
    transaction.update({
        'status': 'Flagged',
        'status_label': 'Flagged',
        'fraudStatus': 'High Risk',
        'fraudOutcome': None,
        'fraudOutcomeReason': None,
        'fraudOutcomeBy': None,
        'fraudOutcomeByName': None,
        'fraudOutcomeAt': None,
        'manualFlagReason': reason,
        'manualFlaggedBy': current_user['user_id'],
        'manualFlaggedByName': current_user['name'],
        'manualFlaggedAt': now,
        'manualFlagAlertId': alert_id,
    })
    investigation = {
        **(investigation or {}),
        'id': (investigation or {}).get('id') or investigation_id,
        'investigation_id': (investigation or {}).get('investigation_id') or investigation_id,
        'organization_id': organization_id,
        'transactionId': transaction_id,
        'transaction_id': transaction_id,
        'account_id': transaction.get('account_id') or transaction.get('sender_account_id'),
        'customer': customer_name,
        'analyst': 'Unassigned',
        'assigned_analyst_id': None,
        'risk': transaction.get('riskScore'),
        'status': 'Open',
        'reason': reason,
        'outcome': None,
        'outcome_reason': None,
        'claimed_at': None,
        'resolved_by': None,
        'resolved_by_name': None,
        'resolved_at': None,
        'flagged_by': current_user['user_id'],
        'flagged_by_name': current_user['name'],
        'timestamp': now,
        'updated_at': now,
    }
    alert = {
        'id': alert_id,
        'alert_id': alert_id,
        'organization_id': organization_id,
        'type': 'Manual Fraud Flag',
        'priority': 'High',
        'transactionId': transaction_id,
        'customer': customer_name,
        'assignedAnalyst': 'Unassigned',
        'timestamp': now,
        'status': 'New',
        'reason': reason,
        'read_by': [],
    }

    DataStore.upsert_org_item('transactions', 'transaction_id', transaction)
    DataStore.upsert_org_item('investigations', 'investigation_id', investigation)
    DataStore.create_org_item('alerts', 'alert_id', alert)
    return {'transaction': transaction, 'investigation': investigation, 'alert': alert}


def claim_investigation(
    transaction_id: str,
    organization_id: str,
    current_user: dict[str, Any],
    take_over: bool,
) -> dict[str, Any]:
    investigation = _find_investigation(organization_id, transaction_id)
    if not investigation or str(investigation.get('status') or '').lower() in {'resolved', 'closed'}:
        raise HTTPException(status_code=404, detail='Active investigation not found for your organization.')

    assigned_id = investigation.get('assigned_analyst_id')
    status_value = str(investigation.get('status') or '').lower()
    if status_value == 'investigating' and assigned_id != current_user['user_id'] and not take_over:
        raise HTTPException(
            status_code=409,
            detail=f"This investigation is assigned to {investigation.get('analyst') or 'another analyst'}. Choose Take over to reassign it.",
        )

    transaction = DataStore.get_org_item(
        'transactions',
        'transaction_id',
        transaction_id,
        organization_id=organization_id,
    )
    if not transaction:
        raise HTTPException(status_code=404, detail='Transaction not found for your organization.')

    now = datetime.now(timezone.utc).isoformat()
    claimed = DataStore.update_org_item_if_matches(
        'investigations',
        'investigation_id',
        str(investigation.get('investigation_id') or investigation.get('id') or ''),
        organization_id,
        {
            'status': investigation.get('status'),
            'assigned_analyst_id': assigned_id,
        },
        {
            'status': 'Investigating',
            'analyst': current_user['name'],
            'assigned_analyst_id': current_user['user_id'],
            'claimed_at': investigation.get('claimed_at') or now,
            'updated_at': now,
        },
    )
    if not claimed:
        latest = _find_investigation(organization_id, transaction_id)
        if (
            latest
            and str(latest.get('status') or '').lower() == 'investigating'
            and latest.get('assigned_analyst_id') == current_user['user_id']
        ):
            claimed = latest
        elif not latest or str(latest.get('status') or '').lower() in {'resolved', 'closed'}:
            raise HTTPException(status_code=404, detail='Active investigation not found for your organization.')
        else:
            raise HTTPException(status_code=409, detail='Another analyst updated this investigation. Refresh and try again.')
    investigation = claimed
    alert = _find_manual_alert(organization_id, transaction.get('manualFlagAlertId'))
    if alert:
        alert['assignedAnalyst'] = current_user['name']
        alert['status'] = 'Investigating'
        DataStore.upsert_org_item('alerts', 'alert_id', alert)
    return investigation


def resolve_investigation(
    transaction_id: str,
    organization_id: str,
    current_user: dict[str, Any],
    outcome: str,
    reason: str,
) -> dict[str, Any]:
    investigation = _find_investigation(organization_id, transaction_id)
    if not investigation or str(investigation.get('status') or '').lower() != 'investigating':
        raise HTTPException(status_code=404, detail='Investigation is not currently active.')
    if investigation.get('assigned_analyst_id') != current_user['user_id']:
        raise HTTPException(status_code=403, detail='Only the assigned analyst can complete this investigation.')

    transaction = DataStore.get_org_item(
        'transactions',
        'transaction_id',
        transaction_id,
        organization_id=organization_id,
    )
    if not transaction:
        raise HTTPException(status_code=404, detail='Transaction not found for your organization.')

    now = datetime.now(timezone.utc).isoformat()
    confirmed_fraud = outcome == 'Fraud'
    resolved = DataStore.update_org_item_if_matches(
        'investigations',
        'investigation_id',
        str(investigation.get('investigation_id') or investigation.get('id') or ''),
        organization_id,
        {
            'status': 'Investigating',
            'assigned_analyst_id': current_user['user_id'],
        },
        {
            'status': 'Resolved',
            'outcome': outcome,
            'outcome_reason': reason,
            'resolved_by': current_user['user_id'],
            'resolved_by_name': current_user['name'],
            'resolved_at': now,
            'updated_at': now,
        },
    )
    if not resolved:
        latest = _find_investigation(organization_id, transaction_id)
        if not (
            latest
            and latest.get('status') == 'Resolved'
            and latest.get('outcome') == outcome
            and latest.get('resolved_by') == current_user['user_id']
        ):
            raise HTTPException(status_code=409, detail='This investigation was updated by another analyst.')
        resolved = latest
        reason = str(resolved.get('outcome_reason') or reason)

    transaction.update({
        'fraudOutcome': outcome,
        'fraudOutcomeReason': reason,
        'fraudOutcomeBy': current_user['user_id'],
        'fraudOutcomeByName': current_user['name'],
        'fraudOutcomeAt': resolved.get('resolved_at') or now,
        'fraudStatus': 'Fraudulent' if confirmed_fraud else 'Legitimate',
        'status': 'Flagged' if confirmed_fraud else 'Reviewed',
        'status_label': 'Flagged' if confirmed_fraud else 'Reviewed',
    })
    DataStore.upsert_org_item('transactions', 'transaction_id', transaction)
    alert = _find_manual_alert(organization_id, transaction.get('manualFlagAlertId'))
    if alert:
        alert['status'] = 'Resolved'
        DataStore.upsert_org_item('alerts', 'alert_id', alert)
    return {'transaction': transaction, 'investigation': resolved}


def mark_organization_alerts_read(
    organization_id: str,
    user_id: str,
) -> list[dict[str, Any]]:
    alerts = DataStore.list_org_items('alerts', organization_id, limit=10000)
    updated_alerts = []
    for alert in alerts:
        alert_id = str(alert.get('alert_id') or alert.get('id') or '')
        if not alert_id:
            updated_alerts.append(alert)
            continue
        updated_alerts.append(
            DataStore.add_org_alert_read(alert_id, organization_id, user_id) or alert
        )
    return updated_alerts
