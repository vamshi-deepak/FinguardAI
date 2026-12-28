from __future__ import annotations

import csv
import io
import uuid
from datetime import date, datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.core.dependencies import get_current_user, get_scoped_organization_id
from app.db.store import DataStore, DuplicateOrgRecordError
from app.services.audit_service import log_activity
from app.services.customer_service import save_transaction_customer
from app.services.manual_fraud_service import flag_transaction_for_investigation
from app.services.neo4j_sync_service import Neo4jSyncService
from app.services.rule_engine import RuleEngine

router = APIRouter()

MAX_BULK_CSV_BYTES = 2 * 1024 * 1024
MAX_BULK_CSV_ROWS = 500
_BULK_REQUIRED_COLUMNS = {
    'transaction_id',
    'amount',
    'currency',
    'transaction_type',
    'sender_account_id',
    'receiver_account_id',
    'customer_name',
    'transaction_datetime',
    'location',
}
_BULK_OPTIONAL_COLUMNS = {
    'status',
    'merchant_name',
    'payment_method',
    'ip_address',
    'device_info',
    'description',
}


class TransactionCreatePayload(BaseModel):
    model_config = ConfigDict(extra='forbid')

    transaction_id: str = Field(..., min_length=1, max_length=128)
    amount: float = Field(..., gt=0, allow_inf_nan=False)
    currency: str = Field(..., pattern=r'^(INR|USD|EUR|GBP|AED)$')
    transaction_type: str = Field(..., min_length=2, max_length=64)
    sender_account_id: str = Field(..., min_length=1, max_length=128)
    receiver_account_id: str = Field(..., min_length=1, max_length=128)
    customer_name: str = Field(..., min_length=2, max_length=160)
    status: Literal['Pending', 'Flagged', 'Reviewed', 'Cleared'] = 'Pending'
    transaction_datetime: datetime
    location: str = Field(..., min_length=1, max_length=160)
    merchant_name: str = Field(default='', max_length=160)
    payment_method: str = Field(default='', max_length=80)
    ip_address: str = Field(default='', max_length=64)
    device_info: str = Field(default='', max_length=200)
    description: str = Field(default='', max_length=1000)

    @field_validator(
        'transaction_id',
        'transaction_type',
        'sender_account_id',
        'receiver_account_id',
        'customer_name',
        'location',
        'merchant_name',
        'payment_method',
        'ip_address',
        'device_info',
        'description',
    )
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()

    @field_validator(
        'transaction_id',
        'transaction_type',
        'sender_account_id',
        'receiver_account_id',
        'customer_name',
        'location',
    )
    @classmethod
    def reject_blank_required_text(cls, value: str) -> str:
        if not value:
            raise ValueError('This field cannot be blank.')
        return value


class ManualFlagPayload(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)

    @field_validator('reason')
    @classmethod
    def strip_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError('Provide a reason of at least 3 characters.')
        return value


def _require_analyst_scope(current_user: dict[str, Any], org_id: str | None) -> str:
    user_org_id = current_user.get('organization_id')
    if current_user.get('role') != 'ANALYST' or not user_org_id or org_id != user_org_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail='This operation is available only to organization analysts.',
        )
    return user_org_id


def _transaction_document(
    payload: TransactionCreatePayload,
    current_user: dict[str, Any],
    organization_id: str,
) -> dict[str, Any]:
    timestamp = payload.transaction_datetime
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    timestamp_iso = timestamp.astimezone(timezone.utc).isoformat()
    customer_id = save_transaction_customer(
        organization_id=organization_id,
        account_id=payload.sender_account_id,
        customer_name=payload.customer_name,
        country=payload.location,
        last_activity=timestamp_iso,
    )
    return {
        'id': payload.transaction_id,
        'transaction_id': payload.transaction_id,
        'amount': payload.amount,
        'currency': payload.currency,
        'transaction_type': payload.transaction_type,
        'transactionType': payload.transaction_type,
        'type': payload.transaction_type,
        'sender_account_id': payload.sender_account_id,
        'receiver_account_id': payload.receiver_account_id,
        'customerId': customer_id,
        'customerName': payload.customer_name,
        'customerCountry': payload.location,
        'merchantId': '',
        'account_id': payload.sender_account_id,
        'accountId': payload.sender_account_id,
        'date': timestamp_iso,
        'timestamp': timestamp_iso,
        'location': payload.location,
        'country': payload.location,
        'merchant_name': payload.merchant_name,
        'merchantName': payload.merchant_name,
        'merchant_id': '',
        'payment_method': payload.payment_method,
        'channel': payload.payment_method or payload.transaction_type,
        'ip_address': payload.ip_address,
        'ipId': payload.ip_address,
        'device_info': payload.device_info,
        'device_id': payload.device_info,
        'deviceId': payload.device_info,
        'card_id': '',
        'description': payload.description,
        'status': payload.status,
        'status_label': payload.status,
        'fraudStatus': 'Not analyzed',
        'organization_id': organization_id,
        'organization_name': current_user.get('organization_name') or '',
        'created_by': current_user['user_id'],
        'created_by_name': current_user['name'],
        'created_at': datetime.now(timezone.utc).isoformat(),
    }


def _parse_bulk_csv(content: bytes) -> list[tuple[int, dict[str, str] | None, str | None]]:
    if not content:
        raise HTTPException(status_code=400, detail='The CSV file is empty.')
    if len(content) > MAX_BULK_CSV_BYTES:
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
        missing = sorted(_BULK_REQUIRED_COLUMNS - set(headers))
        unknown = sorted(set(headers) - _BULK_REQUIRED_COLUMNS - _BULK_OPTIONAL_COLUMNS)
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
            if len(parsed) >= MAX_BULK_CSV_ROWS:
                raise HTTPException(
                    status_code=413,
                    detail=f'CSV files may contain at most {MAX_BULK_CSV_ROWS} data rows.',
                )
            if len(values) != len(headers):
                parsed.append((row_number, None, 'The row does not match the CSV header column count.'))
                continue
            row = {header: value.strip() for header, value in zip(headers, values)}
            if not row.get('status'):
                row['status'] = 'Pending'
            parsed.append((row_number, row, None))
    except csv.Error as exc:
        raise HTTPException(status_code=400, detail='The CSV file has malformed quoting or rows.') from exc
    return parsed


def _apply_bulk_rule_analysis(transaction: dict[str, Any], organization_id: str) -> dict[str, Any]:
    history = DataStore.list_org_items('transactions', organization_id, limit=500)
    account_history = [
        item for item in history
        if item.get('account_id') == transaction.get('account_id')
        and item.get('transaction_id') != transaction.get('transaction_id')
    ]
    analysis = RuleEngine.evaluate(transaction, account_history, graph=None)
    score = float(analysis['rule_score'])
    if not 0 <= score <= 100:
        raise ValueError('Rule engine returned an out-of-range score.')
    if analysis['severity'] == 'HIGH':
        fraud_status = 'High Risk'
    elif analysis['severity'] == 'MEDIUM':
        fraud_status = 'Review'
    else:
        fraud_status = 'Legitimate'
    transaction.update({
        'riskScore': score,
        'fraudStatus': fraud_status,
        'analysisStatus': 'completed',
        'analysisEngine': 'RuleEngine (rules-only)',
        'analysisDetails': analysis,
    })
    return analysis


def _batch_summary(batch: dict[str, Any]) -> dict[str, Any]:
    results = batch['results']
    statuses = [result['status'] for result in results]
    return {
        'batch_id': batch['batch_id'],
        'status': batch['status'],
        'created_at': batch['created_at'],
        'total_rows': batch['total_rows'],
        'imported_count': statuses.count('imported') + statuses.count('analysis_unavailable'),
        'invalid_count': statuses.count('invalid'),
        'duplicate_count': statuses.count('duplicate'),
        'failed_count': statuses.count('failed'),
        'analysis_completed_count': statuses.count('imported'),
        'analysis_unavailable_count': statuses.count('analysis_unavailable'),
        'results': results,
    }


def process_bulk_csv(
    content: bytes,
    current_user: dict[str, Any],
    organization_id: str,
) -> dict[str, Any]:
    parsed_rows = _parse_bulk_csv(content)
    batch_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()
    batch: dict[str, Any] = {
        'batch_id': batch_id,
        'organization_id': organization_id,
        'created_by': current_user['user_id'],
        'created_by_name': current_user['name'],
        'created_at': created_at,
        'updated_at': created_at,
        'status': 'processing',
        'total_rows': len(parsed_rows),
        'results': [],
    }
    DataStore.create_org_item('transaction_batches', 'batch_id', batch)

    seen_ids: set[str] = set()
    for row_number, row, row_error in parsed_rows:
        result: dict[str, Any] = {'row_number': row_number}
        if row_error:
            result.update({'status': 'invalid', 'message': row_error})
        else:
            try:
                payload = TransactionCreatePayload.model_validate(row)
            except ValidationError as exc:
                errors = getattr(exc, 'errors', lambda: [])()
                messages = [
                    f"{'.'.join(str(part) for part in error.get('loc', ())) or 'row'}: {error.get('msg', 'Invalid value')}"
                    for error in errors
                ]
                result.update({'status': 'invalid', 'message': '; '.join(messages) or 'Invalid transaction row.'})
            else:
                transaction_id = payload.transaction_id
                result['transaction_id'] = transaction_id
                if transaction_id in seen_ids:
                    result.update({'status': 'duplicate', 'message': 'Transaction ID appears more than once in this CSV.'})
                else:
                    seen_ids.add(transaction_id)
                    try:
                        if DataStore.get_org_item(
                            'transactions',
                            'transaction_id',
                            transaction_id,
                            organization_id=organization_id,
                        ):
                            result.update({'status': 'duplicate', 'message': 'Transaction ID already exists in this organization.'})
                        else:
                            transaction = _transaction_document(payload, current_user, organization_id)
                            try:
                                analysis = _apply_bulk_rule_analysis(transaction, organization_id)
                                result['analysis'] = {
                                    'engine': transaction['analysisEngine'],
                                    'risk_score': transaction['riskScore'],
                                    'severity': analysis['severity'],
                                    'triggered_rules': analysis['triggered_rules'],
                                }
                                result['status'] = 'imported'
                            except Exception:
                                transaction['analysisStatus'] = 'unavailable'
                                result.update({
                                    'status': 'analysis_unavailable',
                                    'message': 'Transaction imported, but rule-based analysis was unavailable. Retry analysis later.',
                                })
                            try:
                                DataStore.create_org_item('transactions', 'transaction_id', transaction)
                            except DuplicateOrgRecordError:
                                result.update({
                                    'status': 'duplicate',
                                    'message': 'Transaction ID was added concurrently and already exists in this organization.',
                                })
                                result.pop('analysis', None)
                            else:
                                result['transaction_id'] = transaction_id
                                Neo4jSyncService.sync_transaction(transaction)
                    except Exception:
                        result.update({
                            'status': 'failed',
                            'message': 'The transaction could not be saved. Check storage availability and retry the file.',
                        })
        batch['results'].append(result)
        batch['updated_at'] = datetime.now(timezone.utc).isoformat()
        DataStore.upsert_org_item('transaction_batches', 'batch_id', batch)

    has_errors = any(result['status'] in {'invalid', 'duplicate', 'failed', 'analysis_unavailable'} for result in batch['results'])
    batch['status'] = 'completed_with_errors' if has_errors else 'completed'
    batch['updated_at'] = datetime.now(timezone.utc).isoformat()
    DataStore.upsert_org_item('transaction_batches', 'batch_id', batch)
    log_activity(
        user_id=current_user['user_id'],
        actor_name=current_user['name'],
        actor_email=current_user['email'],
        actor_role=current_user['role'],
        organization_id=organization_id,
        action='TRANSACTIONS_BULK_UPLOADED',
        description=f"Processed transaction batch {batch_id}: {_batch_summary(batch)['imported_count']} imported, "
        f"{_batch_summary(batch)['invalid_count']} invalid, {_batch_summary(batch)['duplicate_count']} duplicate.",
    )
    return _batch_summary(batch)


@router.post('', status_code=status.HTTP_201_CREATED)
def create_transaction(
    payload: TransactionCreatePayload,
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    organization_id = _require_analyst_scope(current_user, org_id)
    if DataStore.get_org_item(
        'transactions',
        'transaction_id',
        payload.transaction_id,
        organization_id=organization_id,
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail='A transaction with this ID already exists in your organization.',
        )

    transaction = _transaction_document(payload, current_user, organization_id)
    try:
        DataStore.create_org_item('transactions', 'transaction_id', transaction)
    except DuplicateOrgRecordError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail='A transaction with this ID already exists in your organization.',
        ) from exc

    Neo4jSyncService.sync_transaction(transaction)
    log_activity(
        user_id=current_user['user_id'],
        actor_name=current_user['name'],
        actor_email=current_user['email'],
        actor_role=current_user['role'],
        organization_id=organization_id,
        action='TRANSACTION_CREATED',
        description=f"Created transaction {payload.transaction_id}",
    )
    return {'status': 'success', 'transaction': transaction}


@router.post('/bulk', status_code=status.HTTP_201_CREATED)
async def upload_bulk_transactions(
    request: Request,
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict[str, Any]:
    organization_id = _require_analyst_scope(current_user, org_id)
    content_type = request.headers.get('content-type', '').split(';', 1)[0].strip().lower()
    if content_type not in {'text/csv', 'application/csv'}:
        raise HTTPException(status_code=415, detail='Upload the CSV file as text/csv.')
    if request.headers.get('content-encoding', 'identity').lower() not in {'', 'identity'}:
        raise HTTPException(status_code=415, detail='Compressed CSV uploads are not supported.')
    content_length = request.headers.get('content-length')
    if content_length:
        try:
            if int(content_length) > MAX_BULK_CSV_BYTES:
                raise HTTPException(status_code=413, detail='CSV files must be 2 MB or smaller.')
        except ValueError as exc:
            raise HTTPException(status_code=400, detail='Invalid Content-Length header.') from exc

    chunks: list[bytes] = []
    total_bytes = 0
    async for chunk in request.stream():
        total_bytes += len(chunk)
        if total_bytes > MAX_BULK_CSV_BYTES:
            raise HTTPException(status_code=413, detail='CSV files must be 2 MB or smaller.')
        chunks.append(chunk)
    return process_bulk_csv(b''.join(chunks), current_user, organization_id)


@router.get('/bulk/{batch_id}')
def get_bulk_transaction_batch(
    batch_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict[str, Any]:
    organization_id = _require_analyst_scope(current_user, org_id)
    batch = DataStore.get_org_item(
        'transaction_batches',
        'batch_id',
        batch_id,
        organization_id=organization_id,
    )
    if not batch:
        raise HTTPException(status_code=404, detail='Transaction batch not found.')
    return _batch_summary(batch)


@router.post('/bulk/{batch_id}/retry')
def retry_bulk_transaction_analysis(
    batch_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict[str, Any]:
    organization_id = _require_analyst_scope(current_user, org_id)
    batch = DataStore.get_org_item(
        'transaction_batches',
        'batch_id',
        batch_id,
        organization_id=organization_id,
    )
    if not batch:
        raise HTTPException(status_code=404, detail='Transaction batch not found.')

    retried = 0
    for result in batch.get('results', []):
        if result.get('status') != 'analysis_unavailable':
            continue
        transaction_id = result.get('transaction_id')
        transaction = DataStore.get_org_item(
            'transactions',
            'transaction_id',
            transaction_id or '',
            organization_id=organization_id,
        )
        if not transaction:
            result['message'] = 'Transaction is no longer available for analysis.'
            continue
        try:
            analysis = _apply_bulk_rule_analysis(transaction, organization_id)
            DataStore.upsert_org_item('transactions', 'transaction_id', transaction)
        except Exception:
            result['message'] = 'Rule-based analysis is still unavailable. You can retry later.'
            result['retry_count'] = result.get('retry_count', 0) + 1
            continue
        result.update({
            'status': 'imported',
            'message': '',
            'retry_count': result.get('retry_count', 0) + 1,
            'analysis': {
                'engine': transaction['analysisEngine'],
                'risk_score': transaction['riskScore'],
                'severity': analysis['severity'],
                'triggered_rules': analysis['triggered_rules'],
            },
        })
        retried += 1

    has_errors = any(result['status'] in {'invalid', 'duplicate', 'failed', 'analysis_unavailable'} for result in batch['results'])
    batch['status'] = 'completed_with_errors' if has_errors else 'completed'
    batch['updated_at'] = datetime.now(timezone.utc).isoformat()
    DataStore.upsert_org_item('transaction_batches', 'batch_id', batch)
    return {**_batch_summary(batch), 'retried_count': retried}


@router.get('')
def list_transactions(
    search: str = Query(default='', max_length=160),
    customer_id: str = Query(default='', max_length=128),
    country: str = Query(default='All', max_length=160),
    transaction_type: str = Query(default='', max_length=64),
    date_from: date | None = Query(default=None),
    date_to: date | None = Query(default=None),
    min_amount: float | None = Query(default=None, ge=0, allow_inf_nan=False),
    max_amount: float | None = Query(default=None, ge=0, allow_inf_nan=False),
    sort_by: str = Query(default='date', pattern='^(date|amount)$'),
    sort_order: str = Query(default='desc', pattern='^(asc|desc)$'),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    organization_id = _require_analyst_scope(current_user, org_id)
    if min_amount is not None and max_amount is not None and min_amount > max_amount:
        raise HTTPException(status_code=400, detail='Minimum amount cannot exceed maximum amount.')
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=400, detail='Start date cannot be after end date.')
    items, total = DataStore.list_org_transactions(
        organization_id,
        search=search,
        customer_id=customer_id,
        country=country,
        transaction_type=transaction_type,
        date_from=date_from.isoformat() if date_from else '',
        date_to=date_to.isoformat() if date_to else '',
        min_amount=min_amount,
        max_amount=max_amount,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )
    return {
        'status': 'success',
        'organization_id': organization_id,
        'transactions': items,
        'total': total,
        'page': page,
        'page_size': page_size,
        'pages': (total + page_size - 1) // page_size,
    }


@router.get('/account/{account_id}')
def get_account_route(
    account_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    _require_analyst_scope(current_user, org_id)
    account = DataStore.get_org_item('accounts', 'account_id', account_id, organization_id=org_id)
    if not account:
        raise HTTPException(status_code=404, detail=f'Account {account_id} not found for your organization.')
    return {'status': 'success', 'data': account}


@router.get('/account/{account_id}/history')
def get_account_history_route(
    account_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    _require_analyst_scope(current_user, org_id)
    account = DataStore.get_org_item('accounts', 'account_id', account_id, organization_id=org_id)
    if not account:
        raise HTTPException(status_code=404, detail=f'Account {account_id} not found for your organization.')
    txs = [
        tx for tx in DataStore.list_org_items('transactions', org_id)
        if tx.get('account_id') == account_id or tx.get('accountId') == account_id
    ]
    return {'status': 'success', 'data': {'transactions': txs}}


@router.get('/{transaction_id}')
def get_transaction_route(
    transaction_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict:
    _require_analyst_scope(current_user, org_id)
    tx = DataStore.get_org_item('transactions', 'transaction_id', transaction_id, organization_id=org_id)
    if not tx:
        raise HTTPException(status_code=404, detail=f'Transaction {transaction_id} not found for your organization.')
    return {'status': 'success', 'data': tx}


@router.post('/{transaction_id}/flag', status_code=status.HTTP_201_CREATED)
def flag_transaction_route(
    transaction_id: str,
    payload: ManualFlagPayload,
    current_user: dict[str, Any] = Depends(get_current_user),
    org_id: str | None = Depends(get_scoped_organization_id),
) -> dict[str, Any]:
    organization_id = _require_analyst_scope(current_user, org_id)
    flagged = flag_transaction_for_investigation(
        transaction_id,
        organization_id,
        current_user,
        payload.reason,
    )
    Neo4jSyncService.sync_transaction(flagged['transaction'])
    Neo4jSyncService.sync_investigation(flagged['investigation'])
    log_activity(
        user_id=current_user['user_id'],
        actor_name=current_user['name'],
        actor_email=current_user['email'],
        actor_role=current_user['role'],
        organization_id=organization_id,
        action='TRANSACTION_MANUALLY_FLAGGED',
        description=f"Flagged transaction {transaction_id}: {payload.reason}",
    )
    return {'status': 'success', **flagged}
