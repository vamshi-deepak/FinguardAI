from __future__ import annotations

import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.core.dependencies import require_admin, sanitize_user
from app.core.security import hash_password, verify_password
from app.db.store import DataStore
from app.models.organization import OrgStatus, OrganizationCreate, OrganizationUpdate
from app.models.user import (
    AccessActionRequest,
    AnalystCreate,
    AnalystPasswordReset,
    AnalystUpdate,
    UserStatus,
)
from app.services.audit_service import log_activity
from app.services.neo4j_sync_service import Neo4jSyncService

router = APIRouter(dependencies=[Depends(require_admin)])


class OrgStatusPatch(BaseModel):
    status: OrgStatus


class OrgRejectPayload(BaseModel):
    reason: str = Field(..., min_length=1, max_length=1000)


class OrgInfoRequestPayload(BaseModel):
    message: str = Field(..., min_length=3, max_length=1000)


class AccessAccountCreatePayload(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=3, max_length=160)
    organization_id: str = Field(..., min_length=2, max_length=64)
    status: UserStatus = 'PENDING'


class AnalystStatusPatch(BaseModel):
    status: UserStatus


class PlatformSettingsUpdate(BaseModel):
    allow_analyst_access_requests: bool | None = None
    require_admin_approval: bool | None = None
    session_timeout_hours: int | None = Field(default=None, ge=1, le=168)
    min_password_length: int | None = Field(default=None, ge=6, le=64)
    enforce_org_isolation: bool | None = None
    audit_retention_days: int | None = Field(default=None, ge=30, le=3650)


class AdminPasswordChange(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=8, max_length=128)


def _slug_org_id(name: str) -> str:
    tokens = re.sub(r'[^A-Z0-9]+', '-', name.upper()).strip('-')
    prefix = (tokens[:10] or 'ORG').strip('-')
    return f'ORG-{prefix}-{uuid.uuid4().hex[:4].upper()}'


def _enrich_org(org: dict[str, Any], analysts: list[dict[str, Any]]) -> dict[str, Any]:
    org_id = org['organization_id']
    org_analysts = [a for a in analysts if a.get('organization_id') == org_id]
    active_analysts = [a for a in org_analysts if a.get('status') == 'ACTIVE' and a.get('access_status') == 'GRANTED']
    tx_count = DataStore.count_org_items('transactions', org_id)
    inv_count = DataStore.count_org_items('investigations', org_id)
    alert_count = DataStore.count_org_items('alerts', org_id)
    customer_count = DataStore.count_org_items('customers', org_id)
    return {
        **org,
        'analyst_count': len(org_analysts),
        'active_analyst_count': len(active_analysts),
        'usage': {
            'transactions': tx_count,
            'investigations': inv_count,
            'alerts': alert_count,
            'customers': customer_count,
        },
    }


def _enrich_analyst(analyst: dict[str, Any], org_map: dict[str, dict[str, Any]]) -> dict[str, Any]:
    org = org_map.get(analyst.get('organization_id') or '')
    return sanitize_user(analyst, org.get('organization_name') if org else None)


def _issue_activation_link(user: dict[str, Any], org_id: str) -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    DataStore.create_activation_token(
        {
            'token': token,
            'user_id': user['user_id'],
            'email': user['email'],
            'organization_id': org_id,
            'expires_at': (now + timedelta(hours=72)).isoformat(),
            'used': False,
            'created_at': now.isoformat(),
        }
    )
    return token, f'/activate-account?token={token}'


@router.get('/overview')
def get_admin_overview() -> dict:
    orgs = DataStore.list_organizations()
    analysts = DataStore.list_users(role='ANALYST')
    pending_requests = DataStore.list_access_requests(status='PENDING')
    org_map = {o['organization_id']: o for o in orgs}

    active_orgs = [o for o in orgs if o.get('status') in ('APPROVED', 'ACTIVE')]
    pending_orgs = [o for o in orgs if o.get('status') == 'PENDING']
    active_analysts = [
        a for a in analysts if a.get('status') == 'ACTIVE' and a.get('access_status') == 'GRANTED'
    ]
    inactive_analysts = [a for a in analysts if a.get('status') == 'INACTIVE']
    revoked_analysts = [
        a for a in analysts if a.get('status') == 'REVOKED' or a.get('access_status') == 'REVOKED'
    ]

    recent_cutoff = datetime.now(timezone.utc) - timedelta(days=7)
    recently_created: list[dict[str, Any]] = []
    for analyst in analysts:
        try:
            created_dt = datetime.fromisoformat(analyst['created_at'])
            if created_dt.tzinfo is None:
                created_dt = created_dt.replace(tzinfo=timezone.utc)
            if created_dt >= recent_cutoff:
                recently_created.append(_enrich_analyst(analyst, org_map))
        except Exception:
            continue

    return {
        'stats': {
            'total_organizations': len(orgs),
            'active_organizations': len(active_orgs),
            'suspended_organizations': len([o for o in orgs if o.get('status') in ('SUSPENDED', 'REVOKED')]),
            'total_fraud_analysts': len(analysts),
            'active_analyst_accounts': len(active_analysts),
            'pending_access_requests': len(pending_orgs) + len(pending_requests),
            'recently_created_accounts': len(recently_created),
        },
        'organization_overview': [_enrich_org(o, analysts) for o in orgs],
        'recent_organizations': [_enrich_org(o, analysts) for o in orgs[:5]],
        'pending_organizations': [_enrich_org(o, analysts) for o in pending_orgs],
        'pending_requests': [
            {
                'request_id': r['request_id'],
                'name': r['name'],
                'email': r['email'],
                'organization_id': r['organization_id'],
                'organization_name': org_map.get(r['organization_id'], {}).get('organization_name', r['organization_id']),
                'reason': r.get('reason', ''),
                'status': r['status'],
                'requested_at': r['requested_at'],
            }
            for r in pending_requests
        ],
        'recently_created_list': recently_created[:6],
        'account_status_summary': {
            'active': len(active_analysts),
            'inactive': len(inactive_analysts),
            'revoked': len(revoked_analysts),
            'pending': len(pending_requests),
        },
    }


# ---------------- Organizations Management ----------------
@router.get('/organizations')
def list_organizations(
    search: str = Query(default=''),
    status_filter: str = Query(default='ALL', alias='status'),
) -> dict:
    orgs = DataStore.list_organizations()
    analysts = DataStore.list_users(role='ANALYST')
    q = search.strip().lower()
    results = []
    for org in orgs:
        if status_filter != 'ALL' and org.get('status') != status_filter:
            continue
        if q:
            haystack = ' '.join(
                [
                    org.get('organization_id', ''),
                    org.get('organization_name', ''),
                    org.get('official_email', ''),
                    org.get('contact_person', ''),
                ]
            ).lower()
            if q not in haystack:
                continue
        results.append(_enrich_org(org, analysts))
    return {'organizations': results}


@router.post('/organizations', status_code=status.HTTP_201_CREATED)
def create_organization(
    payload: OrganizationCreate,
    admin: dict = Depends(require_admin),
) -> dict:
    org_id = (payload.organization_id or '').strip().upper() or _slug_org_id(payload.organization_name)
    if DataStore.get_organization(org_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f'Organization ID {org_id} already exists.',
        )
    official_email = payload.official_email.strip().lower()
    if DataStore.get_organization_by_email(official_email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail='An organization with this official email already exists.',
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    doc = {
        'organization_id': org_id,
        'organization_name': payload.organization_name.strip(),
        'organization_type': payload.organization_type.strip(),
        'registration_number': payload.registration_number.strip(),
        'official_email': official_email,
        'alternate_email': payload.alternate_email.strip().lower(),
        'contact_person': payload.contact_person.strip(),
        'phone': payload.phone.strip(),
        'address': payload.address.strip(),
        'city': payload.city.strip(),
        'state': payload.state.strip(),
        'country': payload.country.strip(),
        'postal_code': payload.postal_code.strip(),
        'requested_analysts': payload.requested_analysts,
        'status': payload.status,
        'approved_at': now_iso if payload.status in ('APPROVED', 'ACTIVE') else None,
        'approved_by': admin['email'] if payload.status in ('APPROVED', 'ACTIVE') else None,
        'created_at': now_iso,
    }
    created = DataStore.create_organization(doc)
    Neo4jSyncService.sync_organization(created)
    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=org_id,
        action='ORG_CREATED',
        description=f"Created organization {created['organization_name']} ({org_id})",
    )
    analysts = DataStore.list_users(role='ANALYST')
    return {'organization': _enrich_org(created, analysts)}


@router.get('/organizations/{organization_id}')
def get_organization_detail(organization_id: str) -> dict:
    org = DataStore.get_organization(organization_id)
    if not org:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Organization not found.')
    analysts = DataStore.list_users(role='ANALYST', organization_id=organization_id)
    all_analysts = DataStore.list_users(role='ANALYST')
    return {
        'organization': _enrich_org(org, all_analysts),
        'analysts': [sanitize_user(a, org['organization_name']) for a in analysts],
    }


@router.put('/organizations/{organization_id}')
def update_organization(
    organization_id: str,
    payload: OrganizationUpdate,
    admin: dict = Depends(require_admin),
) -> dict:
    existing = DataStore.get_organization(organization_id)
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Organization not found.')

    patch = {k: v for k, v in payload.model_dump(exclude_none=True).items()}
    if 'official_email' in patch:
        patch['official_email'] = patch['official_email'].strip().lower()
    updated = DataStore.update_organization(organization_id, patch) or existing

    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=organization_id,
        action='ORG_UPDATED',
        description=f"Updated organization {updated['organization_name']} ({organization_id})",
    )
    analysts = DataStore.list_users(role='ANALYST')
    return {'organization': _enrich_org(updated, analysts)}


@router.patch('/organizations/{organization_id}/status')
def toggle_organization_status(
    organization_id: str,
    payload: OrgStatusPatch,
    admin: dict = Depends(require_admin),
) -> dict:
    existing = DataStore.get_organization(organization_id)
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Organization not found.')
    updated = DataStore.update_organization(organization_id, {'status': payload.status}) or existing

    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=organization_id,
        action='ORG_STATUS_CHANGED',
        description=f"Changed status of {updated['organization_name']} ({organization_id}) to {payload.status}",
    )
    analysts = DataStore.list_users(role='ANALYST')
    return {'organization': _enrich_org(updated, analysts)}


@router.post('/organizations/{organization_id}/approve')
def approve_organization(
    organization_id: str,
    admin: dict = Depends(require_admin),
) -> dict:
    existing = DataStore.get_organization(organization_id)
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Organization not found.')
    if existing.get('status') != 'PENDING':
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Organization {existing['organization_name']} is currently {existing.get('status')} and is not pending approval.",
        )
    now_iso = datetime.now(timezone.utc).isoformat()
    updated = DataStore.update_organization(
        organization_id,
        {
            'status': 'APPROVED',
            'rejection_reason': '',
            'approved_at': now_iso,
            'approved_by': admin['email'],
        },
    ) or existing
    Neo4jSyncService.sync_organization(updated)
    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=organization_id,
        action='ORG_APPROVED',
        description=f"Approved organization {updated['organization_name']} ({organization_id})",
        timestamp=now_iso,
    )
    analysts = DataStore.list_users(role='ANALYST')
    return {'organization': _enrich_org(updated, analysts), 'message': f"{updated['organization_name']} is now APPROVED."}


@router.post('/organizations/{organization_id}/reject')
def reject_organization(
    organization_id: str,
    payload: OrgRejectPayload,
    admin: dict = Depends(require_admin),
) -> dict:
    existing = DataStore.get_organization(organization_id)
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Organization not found.')
    if existing.get('status') != 'PENDING':
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Organization {existing['organization_name']} is currently {existing.get('status')} and is not pending approval.",
        )
    reason = payload.reason.strip()
    if not reason:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='A rejection reason is required.')
    updated = DataStore.update_organization(
        organization_id,
        {
            'status': 'REJECTED',
            'rejection_reason': reason,
        },
    ) or existing
    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=organization_id,
        action='ORG_REJECTED',
        description=f"Rejected organization {updated['organization_name']} ({organization_id}): {reason}",
    )
    analysts = DataStore.list_users(role='ANALYST')
    return {'organization': _enrich_org(updated, analysts), 'message': f"{updated['organization_name']} has been REJECTED."}


@router.post('/organizations/{organization_id}/request-info')
def request_organization_info(
    organization_id: str,
    payload: OrgInfoRequestPayload,
    admin: dict = Depends(require_admin),
) -> dict:
    existing = DataStore.get_organization(organization_id)
    if not existing:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Organization not found.')
    message = payload.message.strip()
    if not message:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Please enter an information request message.')
    now_iso = datetime.now(timezone.utc).isoformat()
    updated = DataStore.update_organization(
        organization_id,
        {
            'info_request_message': message,
            'info_requested_at': now_iso,
        },
    ) or existing
    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=organization_id,
        action='ORG_INFO_REQUESTED',
        description=f"Requested additional information from {updated['organization_name']} ({organization_id}): {message}",
        timestamp=now_iso,
    )
    analysts = DataStore.list_users(role='ANALYST')
    return {'organization': _enrich_org(updated, analysts), 'message': 'Information request saved for the organization.'}


# ---------------- Analysts Management ----------------
@router.get('/analysts')
def list_analysts(
    search: str = Query(default=''),
    organization_id: str = Query(default='ALL'),
    status_filter: str = Query(default='ALL', alias='status'),
) -> dict:
    orgs = DataStore.list_organizations()
    org_map = {o['organization_id']: o for o in orgs}
    analysts = DataStore.list_users(role='ANALYST')
    q = search.strip().lower()

    results = []
    for analyst in analysts:
        if organization_id != 'ALL' and analyst.get('organization_id') != organization_id:
            continue
        if status_filter != 'ALL' and analyst.get('status') != status_filter:
            continue
        if q:
            haystack = f"{analyst.get('user_id', '')} {analyst.get('name', '')} {analyst.get('email', '')}".lower()
            if q not in haystack:
                continue
        results.append(_enrich_analyst(analyst, org_map))

    return {'analysts': results}


@router.post('/analysts', status_code=status.HTTP_201_CREATED)
def create_analyst(
    payload: AnalystCreate,
    admin: dict = Depends(require_admin),
) -> dict:
    email = payload.email.strip().lower()
    if DataStore.get_user_by_email(email):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail='An account with this email already exists.')

    org = DataStore.get_organization(payload.organization_id)
    if not org:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Assigned organization does not exist.')
    if org.get('status') not in ('APPROVED', 'ACTIVE'):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail='Analyst accounts can only be created for APPROVED organizations.',
        )

    settings = DataStore.get_settings()
    min_len = int(settings.get('min_password_length', 6) or 6)
    if len(payload.password) < min_len:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f'Password must be at least {min_len} characters.',
        )

    doc = {
        'user_id': f'USR-ANL-{uuid.uuid4().hex[:6].upper()}',
        'name': payload.name.strip(),
        'email': email,
        'password_hash': hash_password(payload.password),
        'role': 'ANALYST',
        'organization_id': org['organization_id'],
        'status': payload.status,
        'access_status': 'GRANTED' if payload.status == 'ACTIVE' else 'REVOKED',
        'last_login': None,
        'created_at': datetime.now(timezone.utc).isoformat(),
    }
    created = DataStore.create_user(doc)
    Neo4jSyncService.sync_user(created)
    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=org['organization_id'],
        action='ANALYST_CREATED',
        description=f"Created Fraud Analyst {created['name']} ({created['email']}) in {org['organization_name']}",
    )
    return {'analyst': sanitize_user(created, org['organization_name'])}


@router.put('/analysts/{user_id}')
def update_analyst(
    user_id: str,
    payload: AnalystUpdate,
    admin: dict = Depends(require_admin),
) -> dict:
    existing = DataStore.get_user_by_id(user_id)
    if not existing or existing.get('role') != 'ANALYST':
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Fraud Analyst not found.')

    patch = payload.model_dump(exclude_none=True)
    if 'email' in patch:
        new_email = patch['email'].strip().lower()
        owner = DataStore.get_user_by_email(new_email)
        if owner and owner['user_id'] != user_id:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail='Email already used by another account.')
        patch['email'] = new_email

    org_id = patch.get('organization_id', existing.get('organization_id'))
    org = DataStore.get_organization(org_id) if org_id else None
    if not org:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Assigned organization does not exist.')

    updated = DataStore.update_user(user_id, patch) or existing
    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=updated.get('organization_id'),
        action='ANALYST_UPDATED',
        description=f"Updated Fraud Analyst {updated['name']} ({updated['email']})",
    )
    return {'analyst': sanitize_user(updated, org['organization_name'])}


@router.patch('/analysts/{user_id}/status')
def update_analyst_status(
    user_id: str,
    payload: AnalystStatusPatch,
    admin: dict = Depends(require_admin),
) -> dict:
    existing = DataStore.get_user_by_id(user_id)
    if not existing or existing.get('role') != 'ANALYST':
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Fraud Analyst not found.')

    access_status = 'GRANTED' if payload.status == 'ACTIVE' else ('REVOKED' if payload.status == 'REVOKED' else existing.get('access_status', 'GRANTED'))
    updated = DataStore.update_user(user_id, {'status': payload.status, 'access_status': access_status}) or existing
    org = DataStore.get_organization(updated.get('organization_id') or '')

    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=updated.get('organization_id'),
        action='ANALYST_STATUS_CHANGED',
        description=f"Changed account status of {updated['email']} to {payload.status}",
    )
    return {'analyst': sanitize_user(updated, org['organization_name'] if org else None)}


@router.post('/analysts/{user_id}/reset-password')
def reset_analyst_password(
    user_id: str,
    payload: AnalystPasswordReset,
    admin: dict = Depends(require_admin),
) -> dict:
    existing = DataStore.get_user_by_id(user_id)
    if not existing or existing.get('role') != 'ANALYST':
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Fraud Analyst not found.')

    settings = DataStore.get_settings()
    min_len = int(settings.get('min_password_length', 6) or 6)
    if len(payload.new_password) < min_len:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f'Password must be at least {min_len} characters.',
        )

    DataStore.update_user(user_id, {'password_hash': hash_password(payload.new_password)})
    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=existing.get('organization_id'),
        action='ANALYST_PASSWORD_RESET',
        description=f"Administrator reset password for analyst {existing['email']}",
    )
    return {'status': 'ok', 'message': f"Password reset for {existing['email']}."}


# ---------------- Access Management ----------------
@router.get('/access')
def get_access_overview() -> dict:
    orgs = DataStore.list_organizations()
    org_map = {o['organization_id']: o for o in orgs}
    analysts = DataStore.list_users(role='ANALYST')
    requests = DataStore.list_access_requests()
    all_logs = DataStore.list_activity_logs(limit=100)
    access_history = [
        entry for entry in all_logs
        if any(tag in entry.get('action', '') for tag in ('ACCESS', 'ANALYST_STATUS', 'ANALYST_CREATED', 'ORG_'))
    ][:50]

    enriched_orgs = [_enrich_org(o, analysts) for o in orgs]
    pending_orgs = [o for o in enriched_orgs if o.get('status') == 'PENDING']
    approved_orgs = [o for o in enriched_orgs if o.get('status') in ('APPROVED', 'ACTIVE')]

    return {
        'organizations': enriched_orgs,
        'pending_organizations': pending_orgs,
        'approved_organizations': approved_orgs,
        'analysts': [_enrich_analyst(a, org_map) for a in analysts],
        'access_requests': [
            {
                'request_id': r['request_id'],
                'name': r['name'],
                'email': r['email'],
                'organization_id': r['organization_id'],
                'organization_name': org_map.get(r['organization_id'], {}).get('organization_name', r['organization_id']),
                'reason': r.get('reason', ''),
                'status': r['status'],
                'requested_at': r['requested_at'],
                'reviewed_at': r.get('reviewed_at'),
                'reviewed_by': r.get('reviewed_by'),
            }
            for r in requests
        ],
        'access_history': access_history,
    }


@router.post('/access/accounts', status_code=status.HTTP_201_CREATED)
def create_analyst_with_activation(
    payload: AccessAccountCreatePayload,
    admin: dict = Depends(require_admin),
) -> dict:
    email = payload.email.strip().lower()
    if DataStore.get_user_by_email(email):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail='An account with this email already exists.')

    org = DataStore.get_organization(payload.organization_id)
    if not org:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Selected organization does not exist.')
    if org.get('status') not in ('APPROVED', 'ACTIVE'):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail='Accounts can only be created for APPROVED organizations.',
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    initial_status: UserStatus = 'PENDING' if payload.status == 'PENDING' else payload.status
    # Store only an unguessable random hash until the analyst completes activation via their secure token
    placeholder_hash = hash_password(secrets.token_urlsafe(32))

    doc = {
        'user_id': f'USR-ANL-{uuid.uuid4().hex[:6].upper()}',
        'name': payload.name.strip(),
        'email': email,
        'password_hash': placeholder_hash,
        'role': 'ANALYST',
        'organization_id': org['organization_id'],
        'status': initial_status,
        'access_status': 'GRANTED' if initial_status == 'ACTIVE' else ('PENDING' if initial_status == 'PENDING' else 'REVOKED'),
        'last_login': None,
        'created_at': now_iso,
    }
    created = DataStore.create_user(doc)
    Neo4jSyncService.sync_user(created)
    token, activation_link = _issue_activation_link(created, org['organization_id'])

    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=org['organization_id'],
        action='ANALYST_CREATED',
        description=f"Provisioned Analyst {created['name']} ({created['email']}) with activation link for {org['organization_name']}",
        timestamp=now_iso,
    )
    return {
        'analyst': sanitize_user(created, org['organization_name']),
        'activation_token': token,
        'activation_link': activation_link,
    }


@router.post('/access/accounts/{user_id}/activation-link')
def regenerate_activation_link(
    user_id: str,
    admin: dict = Depends(require_admin),
) -> dict:
    user = DataStore.get_user_by_id(user_id)
    if not user or user.get('role') != 'ANALYST':
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Analyst account not found.')
    org_id = user.get('organization_id') or ''
    org = DataStore.get_organization(org_id)
    if not org or org.get('status') not in ('APPROVED', 'ACTIVE'):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Organization must be APPROVED to generate activation link.')

    token, activation_link = _issue_activation_link(user, org['organization_id'])
    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=org['organization_id'],
        action='ACCESS_ACTIVATION_LINK_ISSUED',
        description=f"Issued activation link for analyst {user['email']}",
    )
    return {'activation_token': token, 'activation_link': activation_link}


@router.post('/access/analysts/{user_id}/grant')
def grant_analyst_access(
    user_id: str,
    payload: AccessActionRequest | None = None,
    admin: dict = Depends(require_admin),
) -> dict:
    existing = DataStore.get_user_by_id(user_id)
    if not existing or existing.get('role') != 'ANALYST':
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Fraud Analyst not found.')

    target_org_id = (payload.organization_id if payload and payload.organization_id else existing.get('organization_id'))
    org = DataStore.get_organization(target_org_id or '')
    if not org:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Target organization not found.')
    if org.get('status') not in ('APPROVED', 'ACTIVE'):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail='Target organization must be APPROVED before granting analyst access.',
        )

    updated = DataStore.update_user(
        user_id,
        {
            'organization_id': org['organization_id'],
            'status': 'ACTIVE',
            'access_status': 'GRANTED',
        },
    ) or existing
    Neo4jSyncService.sync_user(updated)

    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=org['organization_id'],
        action='ACCESS_GRANTED',
        description=f"Granted platform access to {updated['email']} for {org['organization_name']}",
    )
    return {'analyst': sanitize_user(updated, org['organization_name'])}


@router.post('/access/analysts/{user_id}/revoke')
def revoke_analyst_access(
    user_id: str,
    payload: AccessActionRequest | None = None,
    admin: dict = Depends(require_admin),
) -> dict:
    existing = DataStore.get_user_by_id(user_id)
    if not existing or existing.get('role') != 'ANALYST':
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Fraud Analyst not found.')

    updated = DataStore.update_user(
        user_id,
        {
            'status': 'REVOKED',
            'access_status': 'REVOKED',
        },
    ) or existing
    org = DataStore.get_organization(updated.get('organization_id') or '')
    reason_note = f" ({payload.reason.strip()})" if payload and payload.reason else ''

    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=updated.get('organization_id'),
        action='ACCESS_REVOKED',
        description=f"Revoked platform access for {updated['email']}{reason_note}",
    )
    return {'analyst': sanitize_user(updated, org['organization_name'] if org else None)}


@router.post('/access/requests/{request_id}/approve')
def approve_access_request(
    request_id: str,
    payload: AccessActionRequest | None = None,
    admin: dict = Depends(require_admin),
) -> dict:
    req = DataStore.get_access_request(request_id)
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Access request not found.')
    if req.get('status') != 'PENDING':
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Access request has already been reviewed.')

    target_org_id = (payload.organization_id if payload and payload.organization_id else req['organization_id'])
    org = DataStore.get_organization(target_org_id)
    if not org:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Assigned organization not found.')
    if org.get('status') not in ('APPROVED', 'ACTIVE'):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail='Assigned organization must be APPROVED before approving analyst access requests.',
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    existing_user = DataStore.get_user_by_email(req['email'])
    if existing_user:
        user = DataStore.update_user(
            existing_user['user_id'],
            {
                'organization_id': org['organization_id'],
                'status': 'ACTIVE',
                'access_status': 'GRANTED',
            },
        ) or existing_user
    else:
        user = DataStore.create_user(
            {
                'user_id': f'USR-ANL-{uuid.uuid4().hex[:6].upper()}',
                'name': req['name'],
                'email': req['email'],
                'password_hash': req['password_hash'],
                'role': 'ANALYST',
                'organization_id': org['organization_id'],
                'status': 'ACTIVE',
                'access_status': 'GRANTED',
                'last_login': None,
                'created_at': now_iso,
            }
        )

    DataStore.update_access_request(
        request_id,
        {
            'user_id': user['user_id'],
            'organization_id': org['organization_id'],
            'status': 'APPROVED',
            'reviewed_at': now_iso,
            'reviewed_by': admin['email'],
        },
    )

    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=org['organization_id'],
        action='ACCESS_REQUEST_APPROVED',
        description=f"Approved access request {request_id} for {req['email']} in {org['organization_name']}",
        timestamp=now_iso,
    )
    return {'status': 'approved', 'analyst': sanitize_user(user, org['organization_name'])}


@router.post('/access/requests/{request_id}/reject')
def reject_access_request(
    request_id: str,
    payload: AccessActionRequest | None = None,
    admin: dict = Depends(require_admin),
) -> dict:
    req = DataStore.get_access_request(request_id)
    if not req:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Access request not found.')
    if req.get('status') != 'PENDING':
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Access request has already been reviewed.')

    now_iso = datetime.now(timezone.utc).isoformat()
    DataStore.update_access_request(
        request_id,
        {
            'status': 'REJECTED',
            'reviewed_at': now_iso,
            'reviewed_by': admin['email'],
        },
    )
    reason_note = f": {payload.reason.strip()}" if payload and payload.reason else ''
    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        organization_id=req['organization_id'],
        action='ACCESS_REQUEST_REJECTED',
        description=f"Rejected access request {request_id} for {req['email']}{reason_note}",
        timestamp=now_iso,
    )
    return {'status': 'rejected', 'request_id': request_id}


# ---------------- Admin Settings ----------------
@router.get('/settings')
def get_platform_settings(admin: dict = Depends(require_admin)) -> dict:
    return {
        'settings': DataStore.get_settings(),
        'admin': sanitize_user(admin),
        'storage_mode': DataStore.backend_mode(),
    }


@router.put('/settings')
def update_platform_settings(
    payload: PlatformSettingsUpdate,
    admin: dict = Depends(require_admin),
) -> dict:
    patch = payload.model_dump(exclude_none=True)
    now_iso = datetime.now(timezone.utc).isoformat()
    updated = DataStore.update_settings(patch, now_iso)
    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        action='SETTINGS_UPDATED',
        description=f"Updated platform settings ({', '.join(patch.keys()) or 'no changes'})",
        timestamp=now_iso,
    )
    return {'settings': updated}


@router.post('/settings/change-password')
def change_admin_password(
    payload: AdminPasswordChange,
    admin: dict = Depends(require_admin),
) -> dict:
    if not verify_password(payload.current_password, admin.get('password_hash', '')):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Current password is incorrect.')
    DataStore.update_user(admin['user_id'], {'password_hash': hash_password(payload.new_password)})
    log_activity(
        user_id=admin['user_id'],
        actor_name=admin['name'],
        actor_email=admin['email'],
        actor_role='ADMIN',
        action='ADMIN_PASSWORD_CHANGED',
        description=f"Administrator {admin['email']} rotated their password",
    )
    return {'status': 'ok', 'message': 'Administrator password updated successfully.'}
