from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.core.dependencies import get_current_user, sanitize_user
from app.core.security import create_access_token, hash_password, verify_password
from app.db.store import DataStore
from app.models.organization import OrganizationPublicRegistration
from app.services.audit_service import log_activity
from app.services.neo4j_sync_service import Neo4jSyncService

router = APIRouter()


class LoginPayload(BaseModel):
    identifier: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class AccessRequestPayload(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=3, max_length=160)
    password: str = Field(..., min_length=6, max_length=128)
    organization_id: str = Field(..., min_length=2, max_length=64)
    reason: str = Field(default='', max_length=400)


class ForgotPasswordPayload(BaseModel):
    email: str = Field(..., min_length=3, max_length=160)


class ResetPasswordPayload(BaseModel):
    token: str = Field(..., min_length=6)
    new_password: str = Field(..., min_length=6, max_length=128)


class ActivateAccountPayload(BaseModel):
    token: str = Field(..., min_length=10)
    password: str = Field(..., min_length=6, max_length=128)


@router.post('/login')
def login(payload: LoginPayload) -> dict:
    user = DataStore.get_user_by_identifier(payload.identifier)
    if not user or not verify_password(payload.password, user.get('password_hash', '')):
        if user:
            log_activity(
                user_id=user['user_id'],
                actor_name=user['name'],
                actor_email=user['email'],
                actor_role=user['role'],
                organization_id=user.get('organization_id'),
                action='LOGIN_FAILED',
                description=f"Failed sign-in attempt for {user['email']}",
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail='Invalid email/account ID or password.',
        )

    if user.get('role') not in ('ADMIN', 'ANALYST'):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail='Unauthorized role configuration.',
        )

    if user.get('access_status') == 'PENDING' or user.get('status') == 'PENDING':
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail='Your access request is awaiting administrator approval.',
        )

    if user.get('access_status') == 'REVOKED' or user.get('status') == 'REVOKED':
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail='Your platform access has been revoked by an administrator.',
        )

    if user.get('status') != 'ACTIVE':
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail='Your account is currently deactivated. Contact your administrator.',
        )

    org_name: str | None = None
    if user['role'] == 'ANALYST':
        org_id = user.get('organization_id')
        if not org_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail='Analyst account is not linked to an organization.',
            )
        org = DataStore.get_organization(org_id)
        if not org or org.get('status') not in ('APPROVED', 'ACTIVE'):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail='Your organization is suspended, revoked, or pending approval. Access is blocked.',
            )
        org_name = org.get('organization_name')

    now_iso = datetime.now(timezone.utc).isoformat()
    updated = DataStore.update_user(user['user_id'], {'last_login': now_iso}) or user

    log_action = 'ADMIN_LOGIN' if updated['role'] == 'ADMIN' else 'ANALYST_LOGIN'
    log_activity(
        user_id=updated['user_id'],
        actor_name=updated['name'],
        actor_email=updated['email'],
        actor_role=updated['role'],
        organization_id=updated.get('organization_id'),
        action=log_action,
        description=(
            f"Admin {updated['email']} signed in"
            if updated['role'] == 'ADMIN'
            else f"Analyst {updated['email']} signed in ({updated.get('organization_id')})"
        ),
        timestamp=now_iso,
    )

    settings = DataStore.get_settings()
    token = create_access_token(
        {
            'sub': updated['user_id'],
            'role': updated['role'],
            'organization_id': updated.get('organization_id'),
        },
        expires_hours=int(settings.get('session_timeout_hours', 24) or 24),
    )

    return {
        'access_token': token,
        'token_type': 'bearer',
        'user': sanitize_user(updated, org_name),
    }


@router.get('/me')
def get_me(current_user: dict = Depends(get_current_user)) -> dict:
    return {'user': sanitize_user(current_user, current_user.get('organization_name'))}


@router.post('/logout')
def logout(current_user: dict = Depends(get_current_user)) -> dict:
    action = 'ADMIN_LOGOUT' if current_user['role'] == 'ADMIN' else 'ANALYST_LOGOUT'
    log_activity(
        user_id=current_user['user_id'],
        actor_name=current_user['name'],
        actor_email=current_user['email'],
        actor_role=current_user['role'],
        organization_id=current_user.get('organization_id'),
        action=action,
        description=f"{current_user['role']} {current_user['email']} signed out",
    )
    return {'status': 'ok'}


@router.get('/organizations/public')
def list_public_organizations() -> dict:
    orgs = [
        {
            'organization_id': org['organization_id'],
            'organization_name': org['organization_name'],
        }
        for org in DataStore.list_organizations()
        if org.get('status') in ('APPROVED', 'ACTIVE')
    ]
    return {'organizations': orgs}


@router.post('/register-organization', status_code=status.HTTP_201_CREATED)
def register_organization(payload: OrganizationPublicRegistration) -> dict:
    official_email = payload.official_email.strip().lower()
    if DataStore.get_organization_by_email(official_email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail='An organization with this official email is already registered.',
        )

    slug = ''.join(ch for ch in payload.organization_name.upper() if ch.isalnum())[:8] or 'ORG'
    org_id = f'ORG-{slug}-{uuid.uuid4().hex[:4].upper()}'
    now_iso = datetime.now(timezone.utc).isoformat()
    contact_person = payload.contact_person.strip() or f'{payload.organization_name.strip()} Representative'

    doc = {
        'organization_id': org_id,
        'organization_name': payload.organization_name.strip(),
        'organization_type': payload.organization_type.strip(),
        'registration_number': payload.registration_number.strip(),
        'official_email': official_email,
        'alternate_email': payload.alternate_email.strip().lower(),
        'contact_person': contact_person,
        'phone': payload.phone.strip(),
        'address': payload.address.strip(),
        'city': payload.city.strip(),
        'state': payload.state.strip(),
        'country': payload.country.strip(),
        'postal_code': payload.postal_code.strip(),
        'requested_analysts': payload.requested_analysts,
        'status': 'PENDING',
        'rejection_reason': '',
        'info_request_message': '',
        'info_requested_at': None,
        'approved_at': None,
        'approved_by': None,
        'created_at': now_iso,
    }
    created = DataStore.create_organization(doc)
    Neo4jSyncService.sync_organization(created)
    log_activity(
        user_id=org_id,
        actor_name=created['organization_name'],
        actor_email=official_email,
        actor_role='ORGANIZATION',
        organization_id=org_id,
        action='ORG_REGISTERED',
        description=f"Organization registration submitted by {created['organization_name']} ({org_id}) — status PENDING",
        timestamp=now_iso,
    )
    return {
        'status': 'pending',
        'organization_id': created['organization_id'],
        'organization': created,
        'message': 'Organization registration submitted and awaiting Admin approval.',
    }


@router.get('/organization-status')
def check_organization_status(identifier: str) -> dict:
    cleaned = identifier.strip()
    if not cleaned:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Enter an official email or organization ID.')
    org = DataStore.get_organization_by_email(cleaned) or DataStore.get_organization(cleaned.upper())
    if not org:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='No organization registration found.')
    return {
        'organization_id': org['organization_id'],
        'organization_name': org['organization_name'],
        'organization_type': org.get('organization_type', ''),
        'official_email': org['official_email'],
        'status': org['status'],
        'rejection_reason': org.get('rejection_reason', ''),
        'info_request_message': org.get('info_request_message', ''),
        'info_requested_at': org.get('info_requested_at'),
        'created_at': org['created_at'],
    }


@router.get('/activate-account')
def validate_activation_token(token: str) -> dict:
    record = DataStore.get_activation_token(token.strip())
    if not record or record.get('used'):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Activation link is invalid or has already been used.')

    expires_at = datetime.fromisoformat(record['expires_at'])
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > expires_at:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Activation link has expired. Ask your Admin for a new link.')

    user = DataStore.get_user_by_id(record['user_id'])
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Analyst account not found.')

    org = DataStore.get_organization(record['organization_id'])
    if not org or org.get('status') not in ('APPROVED', 'ACTIVE'):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail='Associated organization is not approved or is currently suspended.')

    return {
        'valid': True,
        'user_id': user['user_id'],
        'name': user['name'],
        'email': user['email'],
        'organization_id': org['organization_id'],
        'organization_name': org['organization_name'],
    }


@router.post('/activate-account')
def activate_analyst_account(payload: ActivateAccountPayload) -> dict:
    record = DataStore.get_activation_token(payload.token.strip())
    if not record or record.get('used'):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Activation link is invalid or has already been used.')

    expires_at = datetime.fromisoformat(record['expires_at'])
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > expires_at:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Activation link has expired.')

    settings = DataStore.get_settings()
    min_len = int(settings.get('min_password_length', 6) or 6)
    if len(payload.password) < min_len:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f'Password must be at least {min_len} characters.',
        )

    user = DataStore.get_user_by_id(record['user_id'])
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Analyst account not found.')

    org = DataStore.get_organization(record['organization_id'])
    if not org or org.get('status') not in ('APPROVED', 'ACTIVE'):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail='Associated organization is not approved or is suspended.')

    updated = DataStore.update_user(
        user['user_id'],
        {
            'password_hash': hash_password(payload.password),
            'status': 'ACTIVE',
            'access_status': 'GRANTED',
        },
    ) or user
    DataStore.mark_activation_token_used(record['token'])
    Neo4jSyncService.sync_user(updated)

    log_activity(
        user_id=user['user_id'],
        actor_name=user['name'],
        actor_email=user['email'],
        actor_role='ANALYST',
        organization_id=org['organization_id'],
        action='ANALYST_ACCOUNT_ACTIVATED',
        description=f"Analyst {user['email']} activated account for {org['organization_name']}",
    )
    return {
        'status': 'activated',
        'user': sanitize_user(updated, org['organization_name']),
        'message': 'Your analyst account is now active. You can sign in.',
    }


@router.post('/request-access')
def submit_access_request(payload: AccessRequestPayload) -> dict:
    settings = DataStore.get_settings()
    if not settings.get('allow_analyst_access_requests', True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail='Self-service analyst access requests are disabled by the administrator.',
        )

    min_len = int(settings.get('min_password_length', 6) or 6)
    if len(payload.password) < min_len:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f'Password must be at least {min_len} characters.',
        )

    email = payload.email.strip().lower()
    if DataStore.get_user_by_email(email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail='An account with this email already exists.',
        )

    existing_pending = [
        req for req in DataStore.list_access_requests(status='PENDING')
        if req['email'].lower() == email
    ]
    if existing_pending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail='A pending access request for this email already exists.',
        )

    org = DataStore.get_organization(payload.organization_id)
    if not org or org.get('status') not in ('APPROVED', 'ACTIVE'):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail='Selected organization is invalid, unapproved, or suspended.',
        )

    request_doc = {
        'request_id': f'REQ-{uuid.uuid4().hex[:8].upper()}',
        'user_id': None,
        'name': payload.name.strip(),
        'email': email,
        'password_hash': hash_password(payload.password),
        'organization_id': org['organization_id'],
        'reason': payload.reason.strip(),
        'status': 'PENDING',
        'requested_at': datetime.now(timezone.utc).isoformat(),
        'reviewed_at': None,
        'reviewed_by': None,
    }
    DataStore.create_access_request(request_doc)

    log_activity(
        user_id=request_doc['request_id'],
        actor_name=request_doc['name'],
        actor_email=request_doc['email'],
        actor_role='ANALYST',
        organization_id=org['organization_id'],
        action='ACCESS_REQUEST_SUBMITTED',
        description=f"Pending analyst access request submitted for {org['organization_name']}",
    )

    return {
        'status': 'pending',
        'request_id': request_doc['request_id'],
        'message': 'Access request submitted. An administrator must approve your account before sign-in.',
    }


@router.post('/forgot-password')
def forgot_password(payload: ForgotPasswordPayload) -> dict:
    user = DataStore.get_user_by_email(payload.email)
    if user:
        token = secrets.token_urlsafe(24)
        now = datetime.now(timezone.utc)
        DataStore.create_password_reset(
            {
                'token': token,
                'user_id': user['user_id'],
                'email': user['email'],
                'expires_at': (now + timedelta(hours=1)).isoformat(),
                'used': False,
                'created_at': now.isoformat(),
            }
        )
        log_activity(
            user_id=user['user_id'],
            actor_name=user['name'],
            actor_email=user['email'],
            actor_role=user['role'],
            organization_id=user.get('organization_id'),
            action='PASSWORD_RESET_REQUESTED',
            description=f"Password reset requested for {user['email']}",
        )
        return {
            'status': 'ok',
            'message': 'If an account matches that email, a password reset token has been generated.',
            'reset_token': token,
        }
    return {
        'status': 'ok',
        'message': 'If an account matches that email, a password reset token has been generated.',
    }


@router.post('/reset-password')
def reset_password(payload: ResetPasswordPayload) -> dict:
    record = DataStore.get_password_reset(payload.token.strip())
    if not record or record.get('used'):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Invalid or already used reset token.')

    expires_at = datetime.fromisoformat(record['expires_at'])
    if datetime.now(timezone.utc) > expires_at:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail='Reset token has expired.')

    settings = DataStore.get_settings()
    min_len = int(settings.get('min_password_length', 6) or 6)
    if len(payload.new_password) < min_len:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f'Password must be at least {min_len} characters.',
        )

    user = DataStore.get_user_by_id(record['user_id'])
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail='Associated user account not found.')

    DataStore.update_user(user['user_id'], {'password_hash': hash_password(payload.new_password)})
    DataStore.mark_password_reset_used(record['token'])

    log_activity(
        user_id=user['user_id'],
        actor_name=user['name'],
        actor_email=user['email'],
        actor_role=user['role'],
        organization_id=user.get('organization_id'),
        action='PASSWORD_RESET_COMPLETED',
        description=f"Password updated via reset flow for {user['email']}",
    )
    return {'status': 'ok', 'message': 'Password reset successful.'}
