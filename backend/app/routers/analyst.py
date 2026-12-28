from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.core.dependencies import get_current_user, get_scoped_organization_id
from app.db.store import DataStore, DuplicateOrgRecordError
from app.services.analytics_service import (
    confirmed_fraud_counts_by,
    is_analyzed,
    is_confirmed_fraud,
    is_high_risk,
    monthly_transaction_trend,
    risk_distribution,
)
from app.services.audit_service import log_activity
from app.services.customer_service import find_customer_for_account
from app.services.manual_fraud_service import (
    claim_investigation,
    investigation_id_for,
    mark_organization_alerts_read,
    resolve_investigation,
)
from app.services.neo4j_sync_service import Neo4jSyncService

router = APIRouter(dependencies=[Depends(get_current_user)])

MAX_CUSTOMER_CSV_BYTES = 2 * 1024 * 1024
MAX_CUSTOMER_CSV_ROWS = 500
_CUSTOMER_CSV_COLUMNS = {'name', 'account_number', 'country'}


class DatasetUploadPayload(BaseModel):
    name: str = Field(..., min_length=2, max_length=160)
    record_count: int = Field(default=0, ge=0)


class CustomerCreatePayload(BaseModel):
    model_config = ConfigDict(extra='forbid')

    name: str = Field(..., min_length=2, max_length=160)
    account_number: str = Field(..., min_length=1, max_length=128)
    country: str = Field(..., min_length=1, max_length=160)

    @field_validator('name', 'account_number', 'country')
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError('This field cannot be blank.')
        return value


class InvestigationClaimPayload(BaseModel):
    take_over: bool = False


class InvestigationResolvePayload(BaseModel):
    outcome: Literal['Fraud', 'Not Fraud']
    reason: str = Field(..., min_length=3, max_length=2000)

    @field_validator('reason')
    @classmethod
    def strip_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError('Provide a reason of at least 3 characters.')
        return value


def _require_customer_organization(
    current_user: dict[str, Any],
    org_id: str | None,
) -> str:
    user_org_id = current_user.get('organization_id')
    if current_user.get('role') != 'ANALYST' or not user_org_id or org_id != user_org_id:
        raise HTTPException(status_code=403, detail='Only organization analysts can add customers.')
    return user_org_id


def _require_analyst_organization(
    current_user: dict[str, Any],
    org_id: str | None,
) -> str:
    user_org_id = current_user.get('organization_id')
    if current_user.get('role') != 'ANALYST' or not user_org_id or org_id != user_org_id:
        raise HTTPException(status_code=403, detail='This operation is available only to organization analysts.')
    return user_org_id


def _parse_customer_csv(content: bytes) -> list[tuple[int, dict[str, str] | None, str | None]]:
    if not content:
        raise HTTPException(status_code=400, detail='The CSV file is empty.')
    if len(content) > MAX_CUSTOMER_CSV_BYTES:
        raise HTTPException(status_code=413, detail='CSV files must be 2 MB or smaller.')
    try:
        decoded = content.decode('utf-8-sig')
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=400, detail='CSV files must use UTF-8 encoding.') from exc
    if '\x00' in decoded:
        raise HTTPException(status_code=400, detail='The CSV file contains invalid binary data.')

    reader = csv.reader(io.StringIO(decoded, newline=''), strict=True)
    try:
        raw_headers = next(reader, None)
        if not raw_headers:
            raise HTTPException(status_code=400, detail='The CSV file must include a header row.')
        headers = [header.strip() for header in raw_headers]
        if any(not header for header in headers) or len(headers) != len(set(headers)):
            raise HTTPException(status_code=400, detail='CSV headers must be non-empty and unique.')
        missing = sorted(_CUSTOMER_CSV_COLUMNS - set(headers))
        unknown = sorted(set(headers) - _CUSTOMER_CSV_COLUMNS)
        if missing or unknown:
            details = []
            if missing:
                details.append(f"Missing columns: {', '.join(missing)}.")
            if unknown:
                details.append(f"Unsupported columns: {', '.join(unknown)}.")
            raise HTTPException(status_code=400, detail=' '.join(details))

        parsed: list[tuple[int, dict[str, str] | None, str | None]] = []
        for values in reader:
            row_number = reader.line_num
            if not any(value.strip() for value in values):
                continue
            if len(parsed) >= MAX_CUSTOMER_CSV_ROWS:
                raise HTTPException(
                    status_code=413,
                    detail=f'CSV files may contain at most {MAX_CUSTOMER_CSV_ROWS} data rows.',
                )
            if len(values) != len(headers):
                parsed.append((row_number, None, 'The row does not match the CSV header column count.'))
                continue
            parsed.append((row_number, dict(zip(headers, (value.strip() for value in values))), None))
    except csv.Error as exc:
        raise HTTPException(status_code=400, detail='The CSV file has malformed quoting or rows.') from exc
    return parsed


def _create_customer_records(payload: CustomerCreatePayload, organization_id: str) -> dict[str, Any]:
    existing_account = DataStore.get_org_item(
        'accounts',
        'account_id',
        payload.account_number,
        organization_id=organization_id,
    )
    if existing_account:
        raise HTTPException(status_code=409, detail='This account number is already registered.')

    customer_id, existing_customer = find_customer_for_account(organization_id, payload.account_number)
    if existing_customer:
        raise HTTPException(status_code=409, detail='This account number already belongs to a customer.')

    now = datetime.now(timezone.utc).isoformat()
    customer = {
        'id': customer_id,
        'customer_id': customer_id,
        'organization_id': organization_id,
        'name': payload.name,
        'country': payload.country,
        'accountNumber': payload.account_number,
        'account_ids': [payload.account_number],
        'accountCount': 1,
        'riskScore': None,
        'fraudCases': 0,
        'status': 'Active',
        'lastActivity': now,
        'source_account_id': payload.account_number,
    }
    account = {
        'account_id': payload.account_number,
        'organization_id': organization_id,
        'customer_id': customer_id,
        'customer_name': payload.name,
        'status': 'ACTIVE',
        'risk_score': None,
        'device_id': '',
    }
    try:
        DataStore.create_org_item('accounts', 'account_id', account)
        DataStore.create_org_item('customers', 'customer_id', customer)
    except DuplicateOrgRecordError as exc:
        raise HTTPException(
            status_code=409,
            detail='This account number or customer is already registered.',
        ) from exc
    Neo4jSyncService.sync_customer(customer)
    Neo4jSyncService.sync_account(account)
    return customer


@router.get('/customers')
def list_customers(
    search: str = Query(default=''),
    status: str = Query(default='All'),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    items = DataStore.list_org_items('customers', org_id)
    q = search.strip().lower()
    filtered = []
    for customer in items:
        if status != 'All' and customer.get('status') != status:
            continue
        if q:
            haystack = (
                f"{customer.get('id', '')} {customer.get('name', '')} "
                f"{customer.get('country', '')} {customer.get('accountNumber', '')}"
            ).lower()
            if q not in haystack:
                continue
        filtered.append(customer)
    return {'status': 'success', 'organization_id': org_id, 'customers': filtered}


@router.post('/customers', status_code=201)
def create_customer(
    payload: CustomerCreatePayload,
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    organization_id = _require_customer_organization(current_user, org_id)
    customer = _create_customer_records(payload, organization_id)

    log_activity(
        user_id=current_user['user_id'],
        actor_name=current_user['name'],
        actor_email=current_user['email'],
        actor_role=current_user['role'],
        organization_id=organization_id,
        action='CUSTOMER_CREATED',
        description=f"Added customer {payload.name} with account {payload.account_number}",
    )
    return {'status': 'success', 'customer': customer}


@router.post('/customers/bulk', status_code=201)
async def upload_bulk_customers(
    request: Request,
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict[str, Any]:
    organization_id = _require_customer_organization(current_user, org_id)
    content_type = request.headers.get('content-type', '').split(';', 1)[0].strip().lower()
    if content_type not in {'text/csv', 'application/csv'}:
        raise HTTPException(status_code=415, detail='Upload the CSV file as text/csv.')
    if request.headers.get('content-encoding', 'identity').lower() not in {'', 'identity'}:
        raise HTTPException(status_code=415, detail='Compressed CSV uploads are not supported.')
    content_length = request.headers.get('content-length')
    if content_length:
        try:
            if int(content_length) > MAX_CUSTOMER_CSV_BYTES:
                raise HTTPException(status_code=413, detail='CSV files must be 2 MB or smaller.')
        except ValueError as exc:
            raise HTTPException(status_code=400, detail='Invalid Content-Length header.') from exc

    chunks: list[bytes] = []
    total_bytes = 0
    async for chunk in request.stream():
        total_bytes += len(chunk)
        if total_bytes > MAX_CUSTOMER_CSV_BYTES:
            raise HTTPException(status_code=413, detail='CSV files must be 2 MB or smaller.')
        chunks.append(chunk)

    parsed_rows = _parse_customer_csv(b''.join(chunks))
    batch_id = str(uuid.uuid4())
    results: list[dict[str, Any]] = []
    seen_accounts: set[str] = set()
    for row_number, row, row_error in parsed_rows:
        result: dict[str, Any] = {'row_number': row_number}
        if row_error:
            result.update({'status': 'invalid', 'message': row_error})
        else:
            try:
                payload = CustomerCreatePayload.model_validate(row)
            except ValidationError as exc:
                messages = [
                    f"{'.'.join(str(part) for part in error.get('loc', ())) or 'row'}: {error.get('msg', 'Invalid value')}"
                    for error in exc.errors()
                ]
                result.update({'status': 'invalid', 'message': '; '.join(messages) or 'Invalid customer row.'})
            else:
                account_number = payload.account_number
                result['account_number'] = account_number
                if account_number in seen_accounts:
                    result.update({'status': 'duplicate', 'message': 'Account number appears more than once in this CSV.'})
                else:
                    seen_accounts.add(account_number)
                    try:
                        customer = _create_customer_records(payload, organization_id)
                    except HTTPException as exc:
                        if exc.status_code != 409:
                            raise
                        result.update({'status': 'duplicate', 'message': exc.detail})
                    else:
                        result.update({'status': 'imported', 'customer_id': customer['customer_id']})
        results.append(result)

    statuses = [result['status'] for result in results]
    imported_count = statuses.count('imported')
    invalid_count = statuses.count('invalid')
    duplicate_count = statuses.count('duplicate')
    log_activity(
        user_id=current_user['user_id'],
        actor_name=current_user['name'],
        actor_email=current_user['email'],
        actor_role=current_user['role'],
        organization_id=organization_id,
        action='CUSTOMERS_BULK_UPLOADED',
        description=f'Imported {imported_count} customers; {invalid_count} invalid and {duplicate_count} duplicate rows.',
    )
    return {
        'batch_id': batch_id,
        'status': 'completed_with_errors' if invalid_count or duplicate_count else 'completed',
        'total_rows': len(results),
        'imported_count': imported_count,
        'invalid_count': invalid_count,
        'duplicate_count': duplicate_count,
        'results': results,
    }


@router.get('/customers/{customer_id}')
def get_customer_detail(
    customer_id: str,
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    customer = DataStore.get_org_item('customers', 'customer_id', customer_id, organization_id=org_id)
    if not customer:
        raise HTTPException(status_code=404, detail='Customer not found for your organization.')
    transactions = [
        tx for tx in DataStore.list_org_items('transactions', org_id)
        if tx.get('customerId') == customer_id
    ]
    accounts = [
        acc for acc in DataStore.list_org_items('accounts', org_id)
        if acc.get('customer_id') == customer_id
    ]
    return {
        'status': 'success',
        'customer': customer,
        'transactions': transactions,
        'accounts': accounts,
    }


@router.get('/investigations')
def list_investigations(org_id: str | None = Depends(get_scoped_organization_id)) -> dict:
    items = [
        item
        for item in DataStore.list_org_items('investigations', org_id, limit=10000)
        if str(item.get('status') or '').strip().lower() not in {'resolved', 'closed'}
    ]
    items.sort(key=lambda item: str(item.get('updated_at') or item.get('timestamp') or ''), reverse=True)
    return {'status': 'success', 'organization_id': org_id, 'investigations': items}


@router.post('/investigations/{transaction_id}/claim')
def claim_investigation_route(
    transaction_id: str,
    payload: InvestigationClaimPayload,
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    organization_id = _require_analyst_organization(current_user, org_id)
    investigation = claim_investigation(
        transaction_id,
        organization_id,
        current_user,
        payload.take_over,
    )
    Neo4jSyncService.sync_investigation(investigation)
    log_activity(
        user_id=current_user['user_id'],
        actor_name=current_user['name'],
        actor_email=current_user['email'],
        actor_role=current_user['role'],
        organization_id=organization_id,
        action='INVESTIGATION_CLAIMED',
        description=f"{current_user['name']} claimed investigation for transaction {transaction_id}",
    )
    return {'status': 'success', 'investigation': investigation}


@router.post('/investigations/{transaction_id}/resolve')
def resolve_investigation_route(
    transaction_id: str,
    payload: InvestigationResolvePayload,
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    organization_id = _require_analyst_organization(current_user, org_id)
    resolved = resolve_investigation(
        transaction_id,
        organization_id,
        current_user,
        payload.outcome,
        payload.reason,
    )
    Neo4jSyncService.sync_transaction(resolved['transaction'])
    Neo4jSyncService.sync_investigation(resolved['investigation'])
    log_activity(
        user_id=current_user['user_id'],
        actor_name=current_user['name'],
        actor_email=current_user['email'],
        actor_role=current_user['role'],
        organization_id=organization_id,
        action='INVESTIGATION_RESOLVED',
        description=f"Marked transaction {transaction_id} as {payload.outcome}: {payload.reason}",
    )
    return {'status': 'success', **resolved}


@router.get('/investigations/{transaction_id}')
def get_investigation_by_transaction(
    transaction_id: str,
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    tx = DataStore.get_org_item('transactions', 'transaction_id', transaction_id, organization_id=org_id)
    if not tx:
        raise HTTPException(status_code=404, detail='Investigation subject transaction not found for your organization.')
    investigations = [
        inv for inv in DataStore.list_org_items('investigations', org_id)
        if inv.get('transactionId') == transaction_id or inv.get('transaction_id') == transaction_id
    ]
    investigation = next(
        (item for item in investigations if item.get('investigation_id') == investigation_id_for(org_id or '', transaction_id)),
        None,
    ) or (investigations[0] if investigations else None)
    direct_ids = {
        str(value)
        for value in (
            transaction_id,
            tx.get('customerId'),
            tx.get('account_id'),
            tx.get('accountId'),
            tx.get('sender_account_id'),
            tx.get('receiver_account_id'),
            tx.get('merchantId'),
            tx.get('deviceId'),
            tx.get('device_id'),
            tx.get('ipId'),
        )
        if value
    }
    all_nodes = DataStore.list_org_items('graph_nodes', org_id, limit=10000)
    all_edges = DataStore.list_org_items('graph_edges', org_id, limit=10000)
    node_ids = {str(node.get('id') or node.get('node_id') or '') for node in all_nodes}
    related_ids = direct_ids & node_ids
    related_edges: list[dict[str, Any]] = []
    for _ in range(2):
        for edge in all_edges:
            source = str(edge.get('source') or '')
            target = str(edge.get('target') or '')
            if (source in related_ids or target in related_ids) and edge not in related_edges:
                related_edges.append(edge)
                related_ids.update((source, target))
    nodes = [
        node for node in all_nodes
        if str(node.get('id') or node.get('node_id') or '') in related_ids
    ]
    return {
        'status': 'success',
        'transaction': tx,
        'investigation': investigation,
        'connected_entities': nodes,
        'connected_edges': related_edges,
    }


@router.get('/alerts')
def list_alerts(
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    organization_id = _require_analyst_organization(current_user, org_id)
    items = DataStore.list_org_items('alerts', organization_id, limit=10000)
    for item in items:
        read_by = item.get('read_by')
        item['is_read'] = isinstance(read_by, list) and current_user['user_id'] in read_by
    items.sort(key=lambda alert: str(alert.get('timestamp') or ''), reverse=True)
    return {
        'status': 'success',
        'organization_id': organization_id,
        'alerts': items,
        'unread_count': sum(1 for item in items if not item['is_read']),
    }


@router.post('/alerts/read-all')
def mark_alerts_read_route(
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    organization_id = _require_analyst_organization(current_user, org_id)
    alerts = mark_organization_alerts_read(organization_id, current_user['user_id'])
    for alert in alerts:
        alert['is_read'] = True
    return {
        'status': 'success',
        'organization_id': organization_id,
        'alerts': alerts,
        'unread_count': 0,
    }


@router.get('/fraud-transactions')
def list_confirmed_fraud_transactions(
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    transactions = DataStore.list_org_items('transactions', org_id, limit=10000)
    fraud_transactions = [item for item in transactions if is_confirmed_fraud(item)]
    fraud_transactions.sort(
        key=lambda item: str(item.get('fraudOutcomeAt') or item.get('timestamp') or item.get('date') or ''),
        reverse=True,
    )
    return {'status': 'success', 'organization_id': org_id, 'transactions': fraud_transactions}


@router.get('/reports')
def list_reports(org_id: str | None = Depends(get_scoped_organization_id)) -> dict:
    items = DataStore.list_org_items('reports', org_id)
    return {'status': 'success', 'organization_id': org_id, 'reports': items}


@router.get('/graph')
def get_graph_entities(
    entity_type: str = Query(default='All'),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    return Neo4jSyncService.get_organization_graph(org_id, entity_type=entity_type)


@router.post('/graph/sync')
def sync_organization_graph_route(
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    return Neo4jSyncService.sync_all_from_mysql_and_mongo(organization_id=org_id)


@router.get('/graph/context/{transaction_id}')
def get_transaction_graph_context_route(
    transaction_id: str,
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    if not org_id:
        raise HTTPException(status_code=400, detail='Organization context is required.')
    context = Neo4jSyncService.get_ml_ready_context(transaction_id, org_id)
    if not context:
        raise HTTPException(status_code=404, detail='Transaction not found for your organization.')
    return {'status': 'success', 'context': context}


@router.get('/analytics')
def get_org_analytics(org_id: str | None = Depends(get_scoped_organization_id)) -> dict:
    transactions = DataStore.list_org_items('transactions', org_id, limit=10000)
    high_risk = [transaction for transaction in transactions if is_high_risk(transaction)]
    return {
        'status': 'success',
        'organization_id': org_id,
        'risk_distribution': risk_distribution(transactions),
        'transaction_trend': monthly_transaction_trend(transactions),
        'fraud_by_country': [
            {'country': entry['name'], 'fraud': entry['value']}
            for entry in confirmed_fraud_counts_by(transactions, 'country', 'customerCountry')
        ],
        'fraud_by_merchant': [
            {'merchant': entry['name'], 'value': entry['value']}
            for entry in confirmed_fraud_counts_by(transactions, 'merchantName', 'merchant_name')
        ],
        'transaction_count': len(transactions),
        'high_risk_count': len(high_risk),
        'confirmed_fraud_count': sum(1 for transaction in transactions if is_confirmed_fraud(transaction)),
        'analyzed_count': sum(1 for transaction in transactions if is_analyzed(transaction)),
    }


@router.get('/datasets')
def list_datasets(org_id: str | None = Depends(get_scoped_organization_id)) -> dict:
    items = DataStore.list_org_items('datasets', org_id)
    return {'status': 'success', 'organization_id': org_id, 'datasets': items}


@router.post('/datasets')
def upload_dataset(
    payload: DatasetUploadPayload,
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    target_org = org_id or 'GLOBAL'
    doc = {
        'dataset_id': f'DS-{uuid.uuid4().hex[:8].upper()}',
        'organization_id': target_org,
        'name': payload.name.strip(),
        'record_count': payload.record_count,
        'uploaded_by': current_user['email'],
        'uploaded_at': datetime.now(timezone.utc).isoformat(),
    }
    DataStore.upsert_org_item('datasets', 'dataset_id', doc)
    log_activity(
        user_id=current_user['user_id'],
        actor_name=current_user['name'],
        actor_email=current_user['email'],
        actor_role=current_user['role'],
        organization_id=target_org,
        action='DATASET_UPLOADED',
        description=f"Registered dataset {doc['name']} ({doc['record_count']} records) for {target_org}",
    )
    return {'status': 'success', 'dataset': doc}
