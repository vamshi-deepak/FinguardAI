from __future__ import annotations

import json
import re
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Any, Iterator

import pymysql
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.db.mongodb import MongoDBClient
from app.db.mysql import MySQLClient


class DuplicateOrgRecordError(RuntimeError):
    pass


_MYSQL_TENANT_COLLECTIONS = {'customers', 'accounts'}


@contextmanager
def _get_mysql_conn() -> Iterator[Any]:
    with MySQLClient.connection(use_database=True, ensure_schema=True) as conn:
        yield conn


def _strip_mongo_id(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    if doc is None:
        return None
    cleaned = dict(doc)
    cleaned.pop('_id', None)
    return cleaned


def _row_to_customer(row: dict[str, Any]) -> dict[str, Any]:
    extra: dict[str, Any] = {}
    if row.get('extra_json'):
        try:
            extra = json.loads(row['extra_json']) or {}
        except Exception:
            extra = {}
    account_ids: list[str] = []
    if row.get('account_ids_json'):
        try:
            parsed = json.loads(row['account_ids_json'])
            if isinstance(parsed, list):
                account_ids = parsed
        except Exception:
            account_ids = []
    doc: dict[str, Any] = {
        **extra,
        'id': row.get('id') or row['customer_id'],
        'customer_id': row['customer_id'],
        'organization_id': row['organization_id'],
        'name': row['name'],
        'country': row.get('country', ''),
        'accountCount': int(row.get('account_count') or 0),
        'riskScore': row.get('risk_score'),
        'fraudCases': int(row.get('fraud_cases') or 0),
        'status': row.get('status') or 'Active',
        'lastActivity': row.get('last_activity') or '',
    }
    if row.get('account_number'):
        doc['accountNumber'] = row['account_number']
    if account_ids:
        doc['account_ids'] = account_ids
    if row.get('source_account_id'):
        doc['source_account_id'] = row['source_account_id']
    return doc


def _customer_to_params(doc: dict[str, Any]) -> tuple[Any, ...]:
    known_keys = {
        'organization_id', 'customer_id', 'id', 'name', 'country', 'accountNumber',
        'account_number', 'account_ids', 'accountCount', 'account_count', 'riskScore',
        'risk_score', 'fraudCases', 'fraud_cases', 'status', 'lastActivity',
        'last_activity', 'source_account_id',
    }
    extra = {k: v for k, v in doc.items() if k not in known_keys}
    customer_id = str(doc.get('customer_id') or doc.get('id'))
    account_ids = doc.get('account_ids') if isinstance(doc.get('account_ids'), list) else []
    risk_val = doc.get('riskScore') if 'riskScore' in doc else doc.get('risk_score')
    return (
        str(doc['organization_id']),
        customer_id,
        str(doc.get('id') or customer_id),
        str(doc.get('name') or ''),
        str(doc.get('country') or ''),
        str(doc.get('accountNumber') or doc.get('account_number') or ''),
        json.dumps(account_ids),
        int(doc.get('accountCount') if doc.get('accountCount') is not None else (doc.get('account_count') or 0)),
        float(risk_val) if risk_val is not None else None,
        int(doc.get('fraudCases') if doc.get('fraudCases') is not None else (doc.get('fraud_cases') or 0)),
        str(doc.get('status') or 'Active'),
        str(doc.get('lastActivity') or doc.get('last_activity') or ''),
        str(doc.get('source_account_id') or ''),
        json.dumps(extra),
    )


def _row_to_account(row: dict[str, Any]) -> dict[str, Any]:
    extra: dict[str, Any] = {}
    if row.get('extra_json'):
        try:
            extra = json.loads(row['extra_json']) or {}
        except Exception:
            extra = {}
    return {
        **extra,
        'account_id': row['account_id'],
        'organization_id': row['organization_id'],
        'customer_id': row.get('customer_id', ''),
        'customer_name': row.get('customer_name', ''),
        'status': row.get('status') or 'ACTIVE',
        'risk_score': row.get('risk_score'),
        'device_id': row.get('device_id', ''),
        'card_id': row.get('card_id', ''),
    }


def _account_to_params(doc: dict[str, Any]) -> tuple[Any, ...]:
    known_keys = {
        'organization_id', 'account_id', 'customer_id', 'customer_name',
        'status', 'risk_score', 'device_id', 'card_id',
    }
    extra = {k: v for k, v in doc.items() if k not in known_keys}
    risk_val = doc.get('risk_score')
    return (
        str(doc['organization_id']),
        str(doc['account_id']),
        str(doc.get('customer_id') or ''),
        str(doc.get('customer_name') or ''),
        str(doc.get('status') or 'ACTIVE'),
        float(risk_val) if risk_val is not None else None,
        str(doc.get('device_id') or ''),
        str(doc.get('card_id') or ''),
        json.dumps(extra),
    )


class DataStore:
    """Unified polyglot persistence repository backed by MySQL (relational) and MongoDB (documents)."""

    _mongo_indexed = False

    @classmethod
    def backend_mode(cls) -> str:
        mysql_ok = MySQLClient.is_available()
        mongo_ok = MongoDBClient.is_available()
        if mongo_ok and not cls._mongo_indexed:
            try:
                MongoDBClient.ensure_indexes()
                cls._mongo_indexed = True
            except Exception:
                mongo_ok = False
        if mysql_ok and mongo_ok:
            return 'mysql+mongodb'
        if mysql_ok:
            return 'mysql'
        if mongo_ok:
            return 'mongodb'
        return 'unavailable'

    @classmethod
    def _use_mysql_relational(cls) -> bool:
        mode = cls.backend_mode()
        if mode in ('mysql+mongodb', 'mysql'):
            return True
        if mode == 'mongodb':
            return False
        raise RuntimeError(
            f"Neither MySQL nor MongoDB is reachable: {MySQLClient.health_check().get('message', '')}"
        )

    @classmethod
    def _use_mongo_for_collection(cls, collection: str) -> bool:
        mode = cls.backend_mode()
        if collection in _MYSQL_TENANT_COLLECTIONS:
            if mode in ('mysql+mongodb', 'mysql'):
                return False
            if mode == 'mongodb':
                return True
        else:
            if mode in ('mysql+mongodb', 'mongodb'):
                return True
            if mode == 'mysql':
                return False
        raise RuntimeError(
            f"Database backend unavailable for collection '{collection}': "
            f"{MySQLClient.health_check().get('message', '')}"
        )

    # ---------------- Organizations (MySQL primary) ----------------
    @classmethod
    def _normalize_org(cls, doc: dict[str, Any] | None) -> dict[str, Any] | None:
        if doc is None:
            return None
        cleaned = _strip_mongo_id(doc) or {}
        cleaned.setdefault('organization_type', 'Private Limited Company')
        cleaned.setdefault('registration_number', '')
        cleaned.setdefault('alternate_email', '')
        cleaned.setdefault('contact_person', '')
        cleaned.setdefault('city', '')
        cleaned.setdefault('state', '')
        cleaned.setdefault('country', '')
        cleaned.setdefault('postal_code', '')
        cleaned.setdefault('requested_analysts', 1)
        cleaned.setdefault('rejection_reason', '')
        cleaned.setdefault('info_request_message', '')
        cleaned.setdefault('info_requested_at', None)
        cleaned.setdefault('approved_at', None)
        cleaned.setdefault('approved_by', None)
        return cleaned

    @classmethod
    def list_organizations(cls) -> list[dict[str, Any]]:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute('SELECT * FROM organizations ORDER BY created_at DESC')
                    rows = cur.fetchall()
            return [cls._normalize_org(dict(row)) for row in rows if row]
        docs = MongoDBClient.get_db()['organizations'].find().sort('created_at', -1)
        return [cls._normalize_org(d) for d in docs if d]

    @classmethod
    def get_organization(cls, organization_id: str) -> dict[str, Any] | None:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        'SELECT * FROM organizations WHERE organization_id = %s',
                        (organization_id,),
                    )
                    row = cur.fetchone()
            return cls._normalize_org(dict(row)) if row else None
        doc = MongoDBClient.get_db()['organizations'].find_one({'organization_id': organization_id})
        return cls._normalize_org(doc)

    @classmethod
    def get_organization_by_email(cls, official_email: str) -> dict[str, Any] | None:
        normalized = official_email.strip().lower()
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        'SELECT * FROM organizations WHERE LOWER(official_email) = %s',
                        (normalized,),
                    )
                    row = cur.fetchone()
            return cls._normalize_org(dict(row)) if row else None
        doc = MongoDBClient.get_db()['organizations'].find_one({'official_email': normalized})
        return cls._normalize_org(doc)

    @classmethod
    def create_organization(cls, doc: dict[str, Any]) -> dict[str, Any]:
        payload = cls._normalize_org(doc) or dict(doc)
        payload['official_email'] = payload['official_email'].strip().lower()
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO organizations (
                            organization_id, organization_name, organization_type, registration_number,
                            official_email, alternate_email, contact_person, phone, address,
                            city, state, country, postal_code, requested_analysts, status,
                            rejection_reason, info_request_message, info_requested_at,
                            approved_at, approved_by, created_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            payload['organization_id'],
                            payload['organization_name'],
                            payload.get('organization_type', 'Private Limited Company'),
                            payload.get('registration_number', ''),
                            payload['official_email'],
                            payload.get('alternate_email', ''),
                            payload.get('contact_person', ''),
                            payload['phone'],
                            payload['address'],
                            payload.get('city', ''),
                            payload.get('state', ''),
                            payload.get('country', ''),
                            payload.get('postal_code', ''),
                            int(payload.get('requested_analysts', 1) or 1),
                            payload['status'],
                            payload.get('rejection_reason', ''),
                            payload.get('info_request_message', ''),
                            payload.get('info_requested_at'),
                            payload.get('approved_at'),
                            payload.get('approved_by'),
                            payload['created_at'],
                        ),
                    )
            return payload
        MongoDBClient.get_db()['organizations'].insert_one(dict(payload))
        return payload

    @classmethod
    def update_organization(cls, organization_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        if not patch:
            return cls.get_organization(organization_id)
        if cls._use_mysql_relational():
            allowed = {
                'organization_name', 'organization_type', 'registration_number',
                'official_email', 'alternate_email', 'contact_person', 'phone',
                'address', 'city', 'state', 'country', 'postal_code',
                'requested_analysts', 'status', 'rejection_reason',
                'info_request_message', 'info_requested_at', 'approved_at', 'approved_by',
            }
            updates = {k: v for k, v in patch.items() if k in allowed}
            if not updates:
                return cls.get_organization(organization_id)
            assignments = ', '.join(f'`{col}` = %s' for col in updates)
            values = [*updates.values(), organization_id]
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(f'UPDATE organizations SET {assignments} WHERE organization_id = %s', values)
            return cls.get_organization(organization_id)
        MongoDBClient.get_db()['organizations'].update_one(
            {'organization_id': organization_id},
            {'$set': patch},
        )
        return cls.get_organization(organization_id)

    # ---------------- Users (MySQL primary) ----------------
    @classmethod
    def list_users(
        cls,
        role: str | None = None,
        organization_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        if cls._use_mysql_relational():
            clauses: list[str] = []
            params: list[Any] = []
            if role:
                clauses.append('role = %s')
                params.append(role)
            if organization_id:
                clauses.append('organization_id = %s')
                params.append(organization_id)
            if status:
                clauses.append('status = %s')
                params.append(status)
            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ''
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        f'SELECT * FROM users {where_sql} ORDER BY created_at DESC',
                        params,
                    )
                    rows = cur.fetchall()
            return [dict(row) for row in rows]
        query: dict[str, Any] = {}
        if role:
            query['role'] = role
        if organization_id:
            query['organization_id'] = organization_id
        if status:
            query['status'] = status
        docs = MongoDBClient.get_db()['users'].find(query).sort('created_at', -1)
        return [_strip_mongo_id(d) for d in docs if d]

    @classmethod
    def get_user_by_id(cls, user_id: str) -> dict[str, Any] | None:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute('SELECT * FROM users WHERE user_id = %s', (user_id,))
                    row = cur.fetchone()
            return dict(row) if row else None
        doc = MongoDBClient.get_db()['users'].find_one({'user_id': user_id})
        return _strip_mongo_id(doc)

    @classmethod
    def get_user_by_email(cls, email: str) -> dict[str, Any] | None:
        normalized = email.strip().lower()
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute('SELECT * FROM users WHERE LOWER(email) = %s', (normalized,))
                    row = cur.fetchone()
            return dict(row) if row else None
        doc = MongoDBClient.get_db()['users'].find_one({'email': normalized})
        return _strip_mongo_id(doc)

    @classmethod
    def get_user_by_identifier(cls, identifier: str) -> dict[str, Any] | None:
        cleaned = identifier.strip()
        user = cls.get_user_by_email(cleaned)
        if user:
            return user
        return cls.get_user_by_id(cleaned)

    @classmethod
    def create_user(cls, doc: dict[str, Any]) -> dict[str, Any]:
        payload = {**doc, 'email': doc['email'].strip().lower()}
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO users (
                            user_id, name, email, password_hash, role,
                            organization_id, status, access_status, last_login, created_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            payload['user_id'],
                            payload['name'],
                            payload['email'],
                            payload['password_hash'],
                            payload['role'],
                            payload.get('organization_id'),
                            payload.get('status', 'ACTIVE'),
                            payload.get('access_status', 'GRANTED'),
                            payload.get('last_login'),
                            payload['created_at'],
                        ),
                    )
            return payload
        MongoDBClient.get_db()['users'].insert_one(dict(payload))
        return payload

    @classmethod
    def update_user(cls, user_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        if not patch:
            return cls.get_user_by_id(user_id)
        updates = dict(patch)
        if 'email' in updates and updates['email']:
            updates['email'] = updates['email'].strip().lower()
        if cls._use_mysql_relational():
            allowed = {'name', 'email', 'password_hash', 'role', 'organization_id', 'status', 'access_status', 'last_login'}
            filtered = {k: v for k, v in updates.items() if k in allowed}
            if not filtered:
                return cls.get_user_by_id(user_id)
            assignments = ', '.join(f'`{col}` = %s' for col in filtered)
            values = [*filtered.values(), user_id]
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(f'UPDATE users SET {assignments} WHERE user_id = %s', values)
            return cls.get_user_by_id(user_id)
        MongoDBClient.get_db()['users'].update_one({'user_id': user_id}, {'$set': updates})
        return cls.get_user_by_id(user_id)

    # ---------------- Activity Logs (MySQL primary) ----------------
    @classmethod
    def append_activity_log(cls, doc: dict[str, Any]) -> dict[str, Any]:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO activity_logs (
                            log_id, user_id, actor_name, actor_email, actor_role,
                            organization_id, action, description, timestamp
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            doc['log_id'],
                            doc['user_id'],
                            doc.get('actor_name', ''),
                            doc.get('actor_email', ''),
                            doc.get('actor_role', ''),
                            doc.get('organization_id'),
                            doc['action'],
                            doc['description'],
                            doc['timestamp'],
                        ),
                    )
            return dict(doc)
        MongoDBClient.get_db()['activity_logs'].insert_one(dict(doc))
        return dict(doc)

    @classmethod
    def list_activity_logs(
        cls,
        limit: int = 200,
        action: str | None = None,
        actor_role: str | None = None,
        organization_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if cls._use_mysql_relational():
            clauses: list[str] = []
            params: list[Any] = []
            if action:
                clauses.append('action = %s')
                params.append(action)
            if actor_role:
                clauses.append('actor_role = %s')
                params.append(actor_role)
            if organization_id:
                clauses.append('organization_id = %s')
                params.append(organization_id)
            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ''
            params.append(int(limit))
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        f'SELECT * FROM activity_logs {where_sql} ORDER BY timestamp DESC LIMIT %s',
                        params,
                    )
                    rows = cur.fetchall()
            return [dict(row) for row in rows]
        query: dict[str, Any] = {}
        if action:
            query['action'] = action
        if actor_role:
            query['actor_role'] = actor_role
        if organization_id:
            query['organization_id'] = organization_id
        docs = MongoDBClient.get_db()['activity_logs'].find(query).sort('timestamp', -1).limit(limit)
        return [_strip_mongo_id(d) for d in docs if d]

    # ---------------- Access Requests (MySQL primary) ----------------
    @classmethod
    def list_access_requests(cls, status: str | None = None) -> list[dict[str, Any]]:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    if status:
                        cur.execute(
                            'SELECT * FROM access_requests WHERE status = %s ORDER BY requested_at DESC',
                            (status,),
                        )
                    else:
                        cur.execute('SELECT * FROM access_requests ORDER BY requested_at DESC')
                    rows = cur.fetchall()
            return [dict(row) for row in rows]
        query: dict[str, Any] = {'status': status} if status else {}
        docs = MongoDBClient.get_db()['access_requests'].find(query).sort('requested_at', -1)
        return [_strip_mongo_id(d) for d in docs if d]

    @classmethod
    def get_access_request(cls, request_id: str) -> dict[str, Any] | None:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute('SELECT * FROM access_requests WHERE request_id = %s', (request_id,))
                    row = cur.fetchone()
            return dict(row) if row else None
        doc = MongoDBClient.get_db()['access_requests'].find_one({'request_id': request_id})
        return _strip_mongo_id(doc)

    @classmethod
    def create_access_request(cls, doc: dict[str, Any]) -> dict[str, Any]:
        payload = {**doc, 'email': doc['email'].strip().lower()}
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO access_requests (
                            request_id, user_id, name, email, password_hash,
                            organization_id, reason, status, requested_at, reviewed_at, reviewed_by
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            payload['request_id'],
                            payload.get('user_id'),
                            payload['name'],
                            payload['email'],
                            payload['password_hash'],
                            payload['organization_id'],
                            payload.get('reason', ''),
                            payload.get('status', 'PENDING'),
                            payload['requested_at'],
                            payload.get('reviewed_at'),
                            payload.get('reviewed_by'),
                        ),
                    )
            return payload
        MongoDBClient.get_db()['access_requests'].insert_one(dict(payload))
        return payload

    @classmethod
    def update_access_request(cls, request_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        if not patch:
            return cls.get_access_request(request_id)
        if cls._use_mysql_relational():
            allowed = {'user_id', 'organization_id', 'status', 'reviewed_at', 'reviewed_by'}
            filtered = {k: v for k, v in patch.items() if k in allowed}
            if not filtered:
                return cls.get_access_request(request_id)
            assignments = ', '.join(f'`{col}` = %s' for col in filtered)
            values = [*filtered.values(), request_id]
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(f'UPDATE access_requests SET {assignments} WHERE request_id = %s', values)
            return cls.get_access_request(request_id)
        MongoDBClient.get_db()['access_requests'].update_one({'request_id': request_id}, {'$set': patch})
        return cls.get_access_request(request_id)

    # ---------------- Password Resets (MySQL primary) ----------------
    @classmethod
    def create_password_reset(cls, doc: dict[str, Any]) -> dict[str, Any]:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO password_resets (token, user_id, email, expires_at, used, created_at)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        (
                            doc['token'],
                            doc['user_id'],
                            doc['email'],
                            doc['expires_at'],
                            1 if doc.get('used') else 0,
                            doc['created_at'],
                        ),
                    )
            return dict(doc)
        MongoDBClient.get_db()['password_resets'].insert_one(dict(doc))
        return dict(doc)

    @classmethod
    def get_password_reset(cls, token: str) -> dict[str, Any] | None:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute('SELECT * FROM password_resets WHERE token = %s', (token,))
                    row = cur.fetchone()
            if not row:
                return None
            item = dict(row)
            item['used'] = bool(item['used'])
            return item
        doc = MongoDBClient.get_db()['password_resets'].find_one({'token': token})
        return _strip_mongo_id(doc)

    @classmethod
    def mark_password_reset_used(cls, token: str) -> None:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute('UPDATE password_resets SET used = 1 WHERE token = %s', (token,))
            return
        MongoDBClient.get_db()['password_resets'].update_one({'token': token}, {'$set': {'used': True}})

    # ---------------- Activation Tokens (MySQL primary) ----------------
    @classmethod
    def create_activation_token(cls, doc: dict[str, Any]) -> dict[str, Any]:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO activation_tokens (
                            token, user_id, email, organization_id, expires_at, used, created_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            doc['token'],
                            doc['user_id'],
                            doc['email'],
                            doc['organization_id'],
                            doc['expires_at'],
                            1 if doc.get('used') else 0,
                            doc['created_at'],
                        ),
                    )
            return dict(doc)
        MongoDBClient.get_db()['activation_tokens'].insert_one(dict(doc))
        return dict(doc)

    @classmethod
    def get_activation_token(cls, token: str) -> dict[str, Any] | None:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute('SELECT * FROM activation_tokens WHERE token = %s', (token,))
                    row = cur.fetchone()
            if not row:
                return None
            item = dict(row)
            item['used'] = bool(item['used'])
            return item
        doc = MongoDBClient.get_db()['activation_tokens'].find_one({'token': token})
        return _strip_mongo_id(doc)

    @classmethod
    def mark_activation_token_used(cls, token: str) -> None:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute('UPDATE activation_tokens SET used = 1 WHERE token = %s', (token,))
            return
        MongoDBClient.get_db()['activation_tokens'].update_one({'token': token}, {'$set': {'used': True}})

    # ---------------- Platform Settings (MySQL primary) ----------------
    @classmethod
    def get_settings(cls) -> dict[str, Any]:
        defaults = {
            'allow_analyst_access_requests': True,
            'require_admin_approval': True,
            'session_timeout_hours': 24,
            'min_password_length': 8,
            'enforce_org_isolation': True,
            'audit_retention_days': 365,
        }
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        'SELECT value_json FROM platform_settings WHERE setting_key = %s',
                        ('global',),
                    )
                    row = cur.fetchone()
            if not row:
                return defaults
            return {**defaults, **json.loads(row['value_json'])}
        doc = MongoDBClient.get_db()['platform_settings'].find_one({'key': 'global'})
        if not doc:
            return defaults
        return {**defaults, **doc.get('value', {})}

    @classmethod
    def update_settings(cls, patch: dict[str, Any], updated_at: str) -> dict[str, Any]:
        merged = {**cls.get_settings(), **patch}
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO platform_settings (setting_key, value_json, updated_at)
                        VALUES (%s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            value_json = VALUES(value_json),
                            updated_at = VALUES(updated_at)
                        """,
                        ('global', json.dumps(merged), updated_at),
                    )
            return merged
        MongoDBClient.get_db()['platform_settings'].update_one(
            {'key': 'global'},
            {'$set': {'key': 'global', 'value': merged, 'updated_at': updated_at}},
            upsert=True,
        )
        return merged

    # ---------------- Tenant-Scoped Data (MySQL for Customers/Accounts, MongoDB for Transactions/Alerts/Investigations) ----------------
    @classmethod
    def list_org_items(
        cls,
        collection: str,
        organization_id: str | None = None,
        extra_filter: dict[str, Any] | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        if cls._use_mongo_for_collection(collection):
            query: dict[str, Any] = dict(extra_filter or {})
            if organization_id is not None:
                query['organization_id'] = organization_id
            docs = MongoDBClient.get_db()[collection].find(query).limit(limit)
            return [_strip_mongo_id(d) for d in docs if d]

        if collection == 'customers':
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    if organization_id is not None:
                        cur.execute(
                            'SELECT * FROM customers WHERE organization_id = %s LIMIT %s',
                            (organization_id, int(limit)),
                        )
                    else:
                        cur.execute('SELECT * FROM customers LIMIT %s', (int(limit),))
                    rows = cur.fetchall()
            items = [_row_to_customer(dict(r)) for r in rows]
        elif collection == 'accounts':
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    if organization_id is not None:
                        cur.execute(
                            'SELECT * FROM accounts WHERE organization_id = %s LIMIT %s',
                            (organization_id, int(limit)),
                        )
                    else:
                        cur.execute('SELECT * FROM accounts LIMIT %s', (int(limit),))
                    rows = cur.fetchall()
            items = [_row_to_account(dict(r)) for r in rows]
        else:
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    if organization_id is not None:
                        cur.execute(
                            'SELECT data_json FROM tenant_records WHERE collection_name = %s AND organization_id = %s LIMIT %s',
                            (collection, organization_id, int(limit)),
                        )
                    else:
                        cur.execute(
                            'SELECT data_json FROM tenant_records WHERE collection_name = %s LIMIT %s',
                            (collection, int(limit)),
                        )
                    rows = cur.fetchall()
            items = [json.loads(row['data_json']) for row in rows]

        if extra_filter:
            items = [
                item
                for item in items
                if all(item.get(k) == v for k, v in extra_filter.items())
            ]
        return items

    @classmethod
    def list_org_transactions(
        cls,
        organization_id: str,
        *,
        search: str = '',
        customer_id: str = '',
        country: str = 'All',
        transaction_type: str = '',
        date_from: str = '',
        date_to: str = '',
        min_amount: float | None = None,
        max_amount: float | None = None,
        sort_by: str = 'date',
        sort_order: str = 'desc',
        page: int = 1,
        page_size: int = 25,
    ) -> tuple[list[dict[str, Any]], int]:
        if not organization_id:
            raise ValueError('Organization-scoped transaction queries require organization_id')

        query: dict[str, Any] = {'organization_id': organization_id}
        conditions: list[dict[str, Any]] = []
        cleaned_search = search.strip()
        if cleaned_search:
            escaped = re.escape(cleaned_search)
            conditions.append({
                '$or': [
                    {'transaction_id': {'$regex': escaped, '$options': 'i'}},
                    {'id': {'$regex': escaped, '$options': 'i'}},
                    {'customerName': {'$regex': escaped, '$options': 'i'}},
                    {'merchantName': {'$regex': escaped, '$options': 'i'}},
                    {'sender_account_id': {'$regex': escaped, '$options': 'i'}},
                    {'receiver_account_id': {'$regex': escaped, '$options': 'i'}},
                ],
            })
        if customer_id:
            conditions.append({
                '$or': [
                    {'customerId': customer_id},
                    {'customer_id': customer_id},
                ],
            })
        if country and country != 'All':
            conditions.append({'country': country})
        if transaction_type:
            escaped_type = re.escape(transaction_type)
            conditions.append({
                '$or': [
                    {'transaction_type': {'$regex': f'^{escaped_type}$', '$options': 'i'}},
                    {'type': {'$regex': f'^{escaped_type}$', '$options': 'i'}},
                    {'channel': {'$regex': f'^{escaped_type}$', '$options': 'i'}},
                ],
            })
        if date_from:
            lower = date.fromisoformat(date_from[:10]).isoformat()
            conditions.append({
                '$or': [
                    {'timestamp': {'$gte': lower}},
                    {'date': {'$gte': lower}},
                ],
            })
        if date_to:
            upper = (date.fromisoformat(date_to[:10]) + timedelta(days=1)).isoformat()
            conditions.append({
                '$or': [
                    {'timestamp': {'$lt': upper}},
                    {'date': {'$lt': upper}},
                ],
            })
        amount_filter: dict[str, float] = {}
        if min_amount is not None:
            amount_filter['$gte'] = min_amount
        if max_amount is not None:
            amount_filter['$lte'] = max_amount
        if amount_filter:
            conditions.append({'amount': amount_filter})
        if conditions:
            query['$and'] = conditions

        direction = 1 if sort_order == 'asc' else -1
        offset = (page - 1) * page_size
        if cls._use_mongo_for_collection('transactions'):
            collection = MongoDBClient.get_db()['transactions']
            total = int(collection.count_documents(query))
            if sort_by == 'amount':
                sort = [('amount', direction), ('timestamp', direction)]
            else:
                sort = [('timestamp', direction), ('date', direction)]
            docs = collection.find(query).sort(sort).skip(offset).limit(page_size)
            return ([_strip_mongo_id(doc) for doc in docs if doc], total)

        with _get_mysql_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    'SELECT data_json FROM tenant_records WHERE collection_name = %s AND organization_id = %s',
                    ('transactions', organization_id),
                )
                rows = cur.fetchall()
        items = [json.loads(row['data_json']) for row in rows]
        needle = cleaned_search.lower()
        filtered: list[dict[str, Any]] = []
        for item in items:
            if country and country != 'All' and str(item.get('country', '')).lower() != country.lower():
                continue
            if customer_id and str(item.get('customerId') or item.get('customer_id') or '') != customer_id:
                continue
            if transaction_type and str(item.get('transaction_type', item.get('type', item.get('channel', '')))).lower() != transaction_type.lower():
                continue
            if needle:
                haystack = ' '.join(
                    str(item.get(key, ''))
                    for key in (
                        'transaction_id', 'id', 'customerId', 'customer_id', 'customerName', 'merchantName',
                        'sender_account_id', 'receiver_account_id',
                    )
                ).lower()
                if needle not in haystack:
                    continue
            try:
                amount = float(item.get('amount', 0))
            except (TypeError, ValueError):
                continue
            if min_amount is not None and amount < min_amount:
                continue
            if max_amount is not None and amount > max_amount:
                continue
            record_date = str(item.get('timestamp') or item.get('date') or '')[:10]
            if date_from and record_date < date_from[:10]:
                continue
            if date_to and record_date > date_to[:10]:
                continue
            filtered.append(item)
        filtered.sort(
            key=lambda item: (
                float(item.get('amount', 0))
                if sort_by == 'amount'
                else str(item.get('timestamp') or item.get('date') or '')
            ),
            reverse=sort_order != 'asc',
        )
        total = len(filtered)
        return filtered[offset:offset + page_size], total

    @classmethod
    def get_org_item(
        cls,
        collection: str,
        id_field: str,
        item_id: str,
        organization_id: str | None = None,
    ) -> dict[str, Any] | None:
        if cls._use_mongo_for_collection(collection):
            query: dict[str, Any] = {id_field: item_id}
            if organization_id is not None:
                query['organization_id'] = organization_id
            doc = MongoDBClient.get_db()[collection].find_one(query)
            return _strip_mongo_id(doc)

        if collection == 'customers':
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    if organization_id is not None:
                        cur.execute(
                            'SELECT * FROM customers WHERE organization_id = %s AND (customer_id = %s OR id = %s) LIMIT 1',
                            (organization_id, item_id, item_id),
                        )
                    else:
                        cur.execute(
                            'SELECT * FROM customers WHERE customer_id = %s OR id = %s LIMIT 1',
                            (item_id, item_id),
                        )
                    row = cur.fetchone()
            return _row_to_customer(dict(row)) if row else None

        if collection == 'accounts':
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    if organization_id is not None:
                        cur.execute(
                            'SELECT * FROM accounts WHERE organization_id = %s AND account_id = %s LIMIT 1',
                            (organization_id, item_id),
                        )
                    else:
                        cur.execute(
                            'SELECT * FROM accounts WHERE account_id = %s LIMIT 1',
                            (item_id,),
                        )
                    row = cur.fetchone()
            return _row_to_account(dict(row)) if row else None

        with _get_mysql_conn() as conn:
            with conn.cursor() as cur:
                if organization_id is not None:
                    record_ids = [item_id]
                    if collection == 'transactions':
                        record_ids.insert(0, json.dumps([organization_id, item_id], separators=(',', ':')))
                    placeholders = ','.join('%s' for _ in record_ids)
                    cur.execute(
                        f'SELECT data_json FROM tenant_records WHERE collection_name = %s AND organization_id = %s AND record_id IN ({placeholders}) LIMIT 1',
                        (collection, organization_id, *record_ids),
                    )
                else:
                    cur.execute(
                        'SELECT data_json FROM tenant_records WHERE collection_name = %s AND record_id = %s LIMIT 1',
                        (collection, item_id),
                    )
                row = cur.fetchone()
        return json.loads(row['data_json']) if row else None

    @classmethod
    def create_org_item(
        cls,
        collection: str,
        id_field: str,
        doc: dict[str, Any],
    ) -> dict[str, Any]:
        organization_id = str(doc.get('organization_id') or '')
        if not organization_id:
            raise ValueError('Organization-scoped records require organization_id')
        record_id = str(doc[id_field])
        if cls.get_org_item(collection, id_field, record_id, organization_id):
            raise DuplicateOrgRecordError(f'{id_field} already exists in this organization')

        if cls._use_mongo_for_collection(collection):
            try:
                MongoDBClient.get_db()[collection].insert_one(dict(doc))
            except DuplicateKeyError as exc:
                raise DuplicateOrgRecordError(f'{id_field} already exists in this organization') from exc
            return dict(doc)

        if collection == 'customers':
            try:
                with _get_mysql_conn() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO customers (
                                organization_id, customer_id, id, name, country, account_number,
                                account_ids_json, account_count, risk_score, fraud_cases,
                                status, last_activity, source_account_id, extra_json
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            _customer_to_params(doc),
                        )
            except pymysql.err.IntegrityError as exc:
                raise DuplicateOrgRecordError(f'{id_field} already exists in this organization') from exc
            return dict(doc)

        if collection == 'accounts':
            try:
                with _get_mysql_conn() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO accounts (
                                organization_id, account_id, customer_id, customer_name,
                                status, risk_score, device_id, card_id, extra_json
                            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                            """,
                            _account_to_params(doc),
                        )
            except pymysql.err.IntegrityError as exc:
                raise DuplicateOrgRecordError(f'{id_field} already exists in this organization') from exc
            return dict(doc)

        storage_id = (
            json.dumps([organization_id, record_id], separators=(',', ':'))
            if collection == 'transactions'
            else record_id
        )
        try:
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO tenant_records (collection_name, record_id, organization_id, data_json)
                        VALUES (%s, %s, %s, %s)
                        """,
                        (collection, storage_id, organization_id, json.dumps(doc)),
                    )
        except pymysql.err.IntegrityError as exc:
            raise DuplicateOrgRecordError(f'{id_field} already exists in this organization') from exc
        return dict(doc)

    @classmethod
    def upsert_org_item(
        cls,
        collection: str,
        id_field: str,
        doc: dict[str, Any],
    ) -> dict[str, Any]:
        record_id = str(doc[id_field])
        organization_id = str(doc.get('organization_id', 'GLOBAL'))
        if cls._use_mongo_for_collection(collection):
            query: dict[str, Any] = {id_field: record_id}
            if collection == 'transactions':
                query['organization_id'] = organization_id
            MongoDBClient.get_db()[collection].update_one(
                query,
                {'$set': dict(doc)},
                upsert=True,
            )
            return dict(doc)

        if collection == 'customers':
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO customers (
                            organization_id, customer_id, id, name, country, account_number,
                            account_ids_json, account_count, risk_score, fraud_cases,
                            status, last_activity, source_account_id, extra_json
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            id = VALUES(id),
                            name = VALUES(name),
                            country = VALUES(country),
                            account_number = VALUES(account_number),
                            account_ids_json = VALUES(account_ids_json),
                            account_count = VALUES(account_count),
                            risk_score = VALUES(risk_score),
                            fraud_cases = VALUES(fraud_cases),
                            status = VALUES(status),
                            last_activity = VALUES(last_activity),
                            source_account_id = VALUES(source_account_id),
                            extra_json = VALUES(extra_json)
                        """,
                        _customer_to_params({**doc, 'organization_id': organization_id}),
                    )
            return dict(doc)

        if collection == 'accounts':
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO accounts (
                            organization_id, account_id, customer_id, customer_name,
                            status, risk_score, device_id, card_id, extra_json
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            customer_id = VALUES(customer_id),
                            customer_name = VALUES(customer_name),
                            status = VALUES(status),
                            risk_score = VALUES(risk_score),
                            device_id = VALUES(device_id),
                            card_id = VALUES(card_id),
                            extra_json = VALUES(extra_json)
                        """,
                        _account_to_params({**doc, 'organization_id': organization_id}),
                    )
            return dict(doc)

        storage_id = (
            json.dumps([organization_id, record_id], separators=(',', ':'))
            if collection == 'transactions'
            else record_id
        )
        with _get_mysql_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO tenant_records (collection_name, record_id, organization_id, data_json)
                    VALUES (%s, %s, %s, %s)
                    ON DUPLICATE KEY UPDATE
                        organization_id = VALUES(organization_id),
                        data_json = VALUES(data_json)
                    """,
                    (collection, storage_id, organization_id, json.dumps(doc)),
                )
        return dict(doc)

    @classmethod
    def update_org_item_if_matches(
        cls,
        collection: str,
        id_field: str,
        item_id: str,
        organization_id: str,
        expected: dict[str, Any],
        updates: dict[str, Any],
    ) -> dict[str, Any] | None:
        if not organization_id:
            raise ValueError('Organization-scoped updates require organization_id')
        query: dict[str, Any] = {id_field: item_id, 'organization_id': organization_id, **expected}
        if cls._use_mongo_for_collection(collection):
            document = MongoDBClient.get_db()[collection].find_one_and_update(
                query,
                {'$set': updates},
                return_document=ReturnDocument.AFTER,
            )
            return _strip_mongo_id(document)

        record_id = (
            json.dumps([organization_id, item_id], separators=(',', ':'))
            if collection == 'transactions'
            else item_id
        )
        with _get_mysql_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    'SELECT data_json FROM tenant_records WHERE collection_name = %s AND record_id = %s AND organization_id = %s FOR UPDATE',
                    (collection, record_id, organization_id),
                )
                row = cur.fetchone()
                if not row:
                    return None
                document = json.loads(row['data_json'])
                if any(document.get(key) != value for key, value in expected.items()):
                    return None
                document.update(updates)
                cur.execute(
                    'UPDATE tenant_records SET data_json = %s WHERE collection_name = %s AND record_id = %s AND organization_id = %s',
                    (json.dumps(document), collection, record_id, organization_id),
                )
                return document

    @classmethod
    def add_org_alert_read(
        cls,
        alert_id: str,
        organization_id: str,
        user_id: str,
    ) -> dict[str, Any] | None:
        if not organization_id or not user_id:
            raise ValueError('Organization and user IDs are required to mark an alert as read')
        if cls._use_mongo_for_collection('alerts'):
            collection = MongoDBClient.get_db()['alerts']
            collection.update_one(
                {'alert_id': alert_id, 'organization_id': organization_id},
                {'$addToSet': {'read_by': user_id}},
            )
            return _strip_mongo_id(collection.find_one({
                'alert_id': alert_id,
                'organization_id': organization_id,
            }))

        with _get_mysql_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    'SELECT data_json FROM tenant_records WHERE collection_name = %s AND record_id = %s AND organization_id = %s FOR UPDATE',
                    ('alerts', alert_id, organization_id),
                )
                row = cur.fetchone()
                if not row:
                    return None
                document = json.loads(row['data_json'])
                read_by = document.get('read_by')
                if not isinstance(read_by, list):
                    read_by = []
                if user_id not in read_by:
                    document['read_by'] = [*read_by, user_id]
                    cur.execute(
                        'UPDATE tenant_records SET data_json = %s WHERE collection_name = %s AND record_id = %s AND organization_id = %s',
                        (json.dumps(document), 'alerts', alert_id, organization_id),
                    )
                return document

    @classmethod
    def count_org_items(cls, collection: str, organization_id: str | None = None) -> int:
        if cls._use_mongo_for_collection(collection):
            query = {'organization_id': organization_id} if organization_id is not None else {}
            return int(MongoDBClient.get_db()[collection].count_documents(query))

        if collection in ('customers', 'accounts'):
            table = 'customers' if collection == 'customers' else 'accounts'
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    if organization_id is not None:
                        cur.execute(f'SELECT COUNT(*) AS cnt FROM `{table}` WHERE organization_id = %s', (organization_id,))
                    else:
                        cur.execute(f'SELECT COUNT(*) AS cnt FROM `{table}`')
                    row = cur.fetchone()
            return int(row['cnt']) if row else 0

        with _get_mysql_conn() as conn:
            with conn.cursor() as cur:
                if organization_id is not None:
                    cur.execute(
                        'SELECT COUNT(*) AS cnt FROM tenant_records WHERE collection_name = %s AND organization_id = %s',
                        (collection, organization_id),
                    )
                else:
                    cur.execute(
                        'SELECT COUNT(*) AS cnt FROM tenant_records WHERE collection_name = %s',
                        (collection,),
                    )
                row = cur.fetchone()
        return int(row['cnt']) if row else 0

    # ---------------- Issue Reports (MySQL primary) ----------------
    @classmethod
    def create_issue_report(cls, doc: dict[str, Any]) -> dict[str, Any]:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO issue_reports (
                            report_id, analyst_id, analyst_name, analyst_email,
                            organization_id, organization_name, problem, description,
                            status, admin_response, responded_by, responded_at,
                            is_read, created_at, updated_at
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            doc['report_id'],
                            doc['analyst_id'],
                            doc['analyst_name'],
                            doc['analyst_email'],
                            doc['organization_id'],
                            doc['organization_name'],
                            doc['problem'],
                            doc.get('description', ''),
                            doc.get('status', 'NEW'),
                            doc.get('admin_response', ''),
                            doc.get('responded_by'),
                            doc.get('responded_at'),
                            1 if doc.get('is_read') else 0,
                            doc['created_at'],
                            doc['updated_at'],
                        ),
                    )
            return dict(doc)
        MongoDBClient.get_db()['issue_reports'].insert_one(dict(doc))
        return dict(doc)

    @classmethod
    def _normalize_issue_row(cls, row: Any) -> dict[str, Any]:
        item = dict(row)
        item['is_read'] = bool(item.get('is_read', 0))
        return item

    @classmethod
    def list_issue_reports(
        cls,
        analyst_id: str | None = None,
        organization_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        if cls._use_mysql_relational():
            clauses: list[str] = []
            params: list[Any] = []
            if analyst_id:
                clauses.append('analyst_id = %s')
                params.append(analyst_id)
            if organization_id:
                clauses.append('organization_id = %s')
                params.append(organization_id)
            if status:
                clauses.append('status = %s')
                params.append(status)
            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ''
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        f'SELECT * FROM issue_reports {where_sql} ORDER BY created_at DESC',
                        params,
                    )
                    rows = cur.fetchall()
            return [cls._normalize_issue_row(row) for row in rows]
        query: dict[str, Any] = {}
        if analyst_id:
            query['analyst_id'] = analyst_id
        if organization_id:
            query['organization_id'] = organization_id
        if status:
            query['status'] = status
        docs = MongoDBClient.get_db()['issue_reports'].find(query).sort('created_at', -1)
        return [_strip_mongo_id(d) for d in docs if d]

    @classmethod
    def get_issue_report(cls, report_id: str) -> dict[str, Any] | None:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute('SELECT * FROM issue_reports WHERE report_id = %s', (report_id,))
                    row = cur.fetchone()
            return cls._normalize_issue_row(row) if row else None
        doc = MongoDBClient.get_db()['issue_reports'].find_one({'report_id': report_id})
        return _strip_mongo_id(doc)

    @classmethod
    def update_issue_report(cls, report_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        if not patch:
            return cls.get_issue_report(report_id)
        if cls._use_mysql_relational():
            allowed = {'status', 'admin_response', 'responded_by', 'responded_at', 'is_read', 'updated_at'}
            updates: dict[str, Any] = {}
            for key, value in patch.items():
                if key not in allowed:
                    continue
                updates[key] = (1 if value else 0) if key == 'is_read' else value
            if not updates:
                return cls.get_issue_report(report_id)
            assignments = ', '.join(f'`{col}` = %s' for col in updates)
            values = [*updates.values(), report_id]
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(f'UPDATE issue_reports SET {assignments} WHERE report_id = %s', values)
            return cls.get_issue_report(report_id)
        MongoDBClient.get_db()['issue_reports'].update_one({'report_id': report_id}, {'$set': dict(patch)})
        return cls.get_issue_report(report_id)

    @classmethod
    def mark_all_issue_reports_read(cls, updated_at: str) -> int:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        'UPDATE issue_reports SET is_read = 1, updated_at = %s WHERE is_read = 0',
                        (updated_at,),
                    )
                    return int(cur.rowcount)
        res = MongoDBClient.get_db()['issue_reports'].update_many(
            {'is_read': False},
            {'$set': {'is_read': True, 'updated_at': updated_at}},
        )
        return int(res.modified_count)

    @classmethod
    def count_unread_issue_reports(cls) -> int:
        if cls._use_mysql_relational():
            with _get_mysql_conn() as conn:
                with conn.cursor() as cur:
                    cur.execute('SELECT COUNT(*) AS cnt FROM issue_reports WHERE is_read = 0')
                    row = cur.fetchone()
            return int(row['cnt']) if row else 0
        return int(MongoDBClient.get_db()['issue_reports'].count_documents({'is_read': False}))
