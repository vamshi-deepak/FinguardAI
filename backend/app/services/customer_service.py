from __future__ import annotations

import uuid
from typing import Any

from app.db.store import DataStore
from app.services.neo4j_sync_service import Neo4jSyncService


def customer_id_for_account(organization_id: str, account_id: str) -> str:
    return f"CUS-{uuid.uuid5(uuid.NAMESPACE_URL, f'{organization_id}:{account_id}').hex[:16].upper()}"


def find_customer_for_account(
    organization_id: str,
    account_id: str,
) -> tuple[str, dict[str, Any] | None]:
    account = DataStore.get_org_item(
        'accounts',
        'account_id',
        account_id,
        organization_id=organization_id,
    )
    existing_customer_id = str(account.get('customer_id') or '') if account else ''
    if existing_customer_id:
        customer = DataStore.get_org_item(
            'customers',
            'customer_id',
            existing_customer_id,
            organization_id=organization_id,
        )
        if customer:
            return existing_customer_id, customer

    customer_id = customer_id_for_account(organization_id, account_id)
    customer = DataStore.get_org_item(
        'customers',
        'customer_id',
        customer_id,
        organization_id=organization_id,
    )
    return customer_id, customer


def save_transaction_customer(
    organization_id: str,
    account_id: str,
    customer_name: str,
    country: str,
    last_activity: str,
) -> str:
    customer_id, existing = find_customer_for_account(organization_id, account_id)
    account_ids = existing.get('account_ids', []) if existing else []
    if not isinstance(account_ids, list):
        account_ids = []
    if account_id not in account_ids:
        account_ids = [*account_ids, account_id]

    customer_record = {
        **(existing or {}),
        'id': (existing or {}).get('id', customer_id),
        'customer_id': customer_id,
        'organization_id': organization_id,
        'name': customer_name,
        'country': (existing or {}).get('country') or country,
        'accountNumber': (existing or {}).get('accountNumber') or account_id,
        'account_ids': account_ids,
        'accountCount': max(int((existing or {}).get('accountCount', 0)), len(account_ids), 1),
        'riskScore': (existing or {}).get('riskScore'),
        'fraudCases': (existing or {}).get('fraudCases', 0),
        'status': (existing or {}).get('status', 'Active'),
        'lastActivity': last_activity,
        'source_account_id': account_id,
    }
    DataStore.upsert_org_item('customers', 'customer_id', customer_record)
    Neo4jSyncService.sync_customer(customer_record)
    return customer_id
