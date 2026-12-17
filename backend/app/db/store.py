from __future__ import annotations

import json
import os
import re
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from dotenv import find_dotenv, load_dotenv
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.db.mongodb import MongoDBClient

load_dotenv(find_dotenv(usecwd=True))

_BACKEND_DIR = Path(__file__).resolve().parents[2]


class DuplicateOrgRecordError(RuntimeError):
    pass


def _sqlite_path() -> Path:
    configured = os.getenv('SQLITE_DB_PATH', 'finguard.db').strip() or 'finguard.db'
    candidate = Path(configured)
    if not candidate.is_absolute():
        candidate = _BACKEND_DIR / candidate
    return candidate


def _get_sqlite_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(_sqlite_path()), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _init_sqlite_schema() -> None:
    with _get_sqlite_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS organizations (
                organization_id TEXT PRIMARY KEY,
                organization_name TEXT NOT NULL,
                organization_type TEXT NOT NULL DEFAULT 'Private Limited Company',
                registration_number TEXT NOT NULL DEFAULT '',
                official_email TEXT NOT NULL,
                alternate_email TEXT NOT NULL DEFAULT '',
                contact_person TEXT NOT NULL DEFAULT '',
                phone TEXT NOT NULL,
                address TEXT NOT NULL,
                city TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT '',
                country TEXT NOT NULL DEFAULT '',
                postal_code TEXT NOT NULL DEFAULT '',
                requested_analysts INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'PENDING',
                rejection_reason TEXT NOT NULL DEFAULT '',
                info_request_message TEXT NOT NULL DEFAULT '',
                info_requested_at TEXT,
                approved_at TEXT,
                approved_by TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS activation_tokens (
                token TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                email TEXT NOT NULL,
                organization_id TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL,
                organization_id TEXT,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                access_status TEXT NOT NULL DEFAULT 'GRANTED',
                last_login TEXT,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_users_org ON users(organization_id);
            CREATE INDEX IF NOT EXISTS idx_users_role ON users(role);

            CREATE TABLE IF NOT EXISTS activity_logs (
                log_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                actor_name TEXT NOT NULL DEFAULT '',
                actor_email TEXT NOT NULL DEFAULT '',
                actor_role TEXT NOT NULL DEFAULT '',
                organization_id TEXT,
                action TEXT NOT NULL,
                description TEXT NOT NULL,
                timestamp TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_logs_ts ON activity_logs(timestamp DESC);
            CREATE INDEX IF NOT EXISTS idx_logs_org ON activity_logs(organization_id);

            CREATE TABLE IF NOT EXISTS access_requests (
                request_id TEXT PRIMARY KEY,
                user_id TEXT,
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                organization_id TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'PENDING',
                requested_at TEXT NOT NULL,
                reviewed_at TEXT,
                reviewed_by TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_access_req_status ON access_requests(status);

            CREATE TABLE IF NOT EXISTS password_resets (
                token TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                email TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS platform_settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tenant_records (
                collection TEXT NOT NULL,
                record_id TEXT NOT NULL,
                organization_id TEXT NOT NULL,
                data_json TEXT NOT NULL,
                PRIMARY KEY (collection, record_id)
            );

            CREATE INDEX IF NOT EXISTS idx_tenant_coll_org
                ON tenant_records(collection, organization_id);

            CREATE TABLE IF NOT EXISTS issue_reports (
                report_id TEXT PRIMARY KEY,
                analyst_id TEXT NOT NULL,
                analyst_name TEXT NOT NULL,
                analyst_email TEXT NOT NULL,
                organization_id TEXT NOT NULL,
                organization_name TEXT NOT NULL,
                problem TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'NEW',
                admin_response TEXT NOT NULL DEFAULT '',
                responded_by TEXT,
                responded_at TEXT,
                is_read INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_issue_analyst ON issue_reports(analyst_id);
            CREATE INDEX IF NOT EXISTS idx_issue_org ON issue_reports(organization_id);
            CREATE INDEX IF NOT EXISTS idx_issue_status ON issue_reports(status);
            CREATE INDEX IF NOT EXISTS idx_issue_created ON issue_reports(created_at DESC);
            """
        )
        existing_org_cols = {
            row['name'] for row in conn.execute('PRAGMA table_info(organizations)').fetchall()
        }
        migrations = [
            ('organization_type', "TEXT NOT NULL DEFAULT 'Private Limited Company'"),
            ('registration_number', "TEXT NOT NULL DEFAULT ''"),
            ('alternate_email', "TEXT NOT NULL DEFAULT ''"),
            ('city', "TEXT NOT NULL DEFAULT ''"),
            ('state', "TEXT NOT NULL DEFAULT ''"),
            ('country', "TEXT NOT NULL DEFAULT ''"),
            ('postal_code', "TEXT NOT NULL DEFAULT ''"),
            ('requested_analysts', 'INTEGER NOT NULL DEFAULT 1'),
            ('rejection_reason', "TEXT NOT NULL DEFAULT ''"),
            ('info_request_message', "TEXT NOT NULL DEFAULT ''"),
            ('info_requested_at', 'TEXT'),
            ('approved_at', 'TEXT'),
            ('approved_by', 'TEXT'),
        ]
        for col_name, col_def in migrations:
            if col_name not in existing_org_cols:
                conn.execute(f'ALTER TABLE organizations ADD COLUMN {col_name} {col_def}')


def _strip_mongo_id(doc: dict[str, Any] | None) -> dict[str, Any] | None:
    if doc is None:
        return None
    cleaned = dict(doc)
    cleaned.pop('_id', None)
    return cleaned


class DataStore:
    """Unified persistence repository using MongoDB when reachable, or SQLite locally."""

    _sqlite_initialized = False
    _mongo_indexed = False

    @classmethod
    def backend_mode(cls) -> str:
        if MongoDBClient.is_available():
            if not cls._mongo_indexed:
                try:
                    MongoDBClient.ensure_indexes()
                    cls._mongo_indexed = True
                except Exception:
                    return cls._ensure_sqlite()
            return 'mongodb'
        return cls._ensure_sqlite()

    @classmethod
    def _ensure_sqlite(cls) -> str:
        if not cls._sqlite_initialized:
            _init_sqlite_schema()
            cls._sqlite_initialized = True
        return 'sqlite'

    # ---------------- Organizations ----------------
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
        if cls.backend_mode() == 'mongodb':
            docs = MongoDBClient.get_db()['organizations'].find().sort('created_at', -1)
            return [cls._normalize_org(d) for d in docs if d]
        with _get_sqlite_conn() as conn:
            rows = conn.execute('SELECT * FROM organizations ORDER BY created_at DESC').fetchall()
            return [cls._normalize_org(dict(row)) for row in rows if row]

    @classmethod
    def get_organization(cls, organization_id: str) -> dict[str, Any] | None:
        if cls.backend_mode() == 'mongodb':
            doc = MongoDBClient.get_db()['organizations'].find_one({'organization_id': organization_id})
            return cls._normalize_org(doc)
        with _get_sqlite_conn() as conn:
            row = conn.execute(
                'SELECT * FROM organizations WHERE organization_id = ?',
                (organization_id,),
            ).fetchone()
            return cls._normalize_org(dict(row)) if row else None

    @classmethod
    def get_organization_by_email(cls, official_email: str) -> dict[str, Any] | None:
        normalized = official_email.strip().lower()
        if cls.backend_mode() == 'mongodb':
            doc = MongoDBClient.get_db()['organizations'].find_one({'official_email': normalized})
            return cls._normalize_org(doc)
        with _get_sqlite_conn() as conn:
            row = conn.execute(
                'SELECT * FROM organizations WHERE lower(official_email) = ?',
                (normalized,),
            ).fetchone()
            return cls._normalize_org(dict(row)) if row else None

    @classmethod
    def create_organization(cls, doc: dict[str, Any]) -> dict[str, Any]:
        payload = cls._normalize_org(doc) or dict(doc)
        payload['official_email'] = payload['official_email'].strip().lower()
        if cls.backend_mode() == 'mongodb':
            MongoDBClient.get_db()['organizations'].insert_one(dict(payload))
            return payload
        with _get_sqlite_conn() as conn:
            conn.execute(
                """
                INSERT INTO organizations (
                    organization_id, organization_name, organization_type, registration_number,
                    official_email, alternate_email, contact_person, phone, address,
                    city, state, country, postal_code, requested_analysts, status,
                    rejection_reason, info_request_message, info_requested_at,
                    approved_at, approved_by, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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

    @classmethod
    def update_organization(cls, organization_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        if not patch:
            return cls.get_organization(organization_id)
        if cls.backend_mode() == 'mongodb':
            MongoDBClient.get_db()['organizations'].update_one(
                {'organization_id': organization_id},
                {'$set': patch},
            )
            return cls.get_organization(organization_id)
        allowed = {
            'organization_name',
            'organization_type',
            'registration_number',
            'official_email',
            'alternate_email',
            'contact_person',
            'phone',
            'address',
            'city',
            'state',
            'country',
            'postal_code',
            'requested_analysts',
            'status',
            'rejection_reason',
            'info_request_message',
            'info_requested_at',
            'approved_at',
            'approved_by',
        }
        updates = {k: v for k, v in patch.items() if k in allowed}
        if not updates:
            return cls.get_organization(organization_id)
        assignments = ', '.join(f'{col} = ?' for col in updates)
        values = [*updates.values(), organization_id]
        with _get_sqlite_conn() as conn:
            conn.execute(f'UPDATE organizations SET {assignments} WHERE organization_id = ?', values)
        return cls.get_organization(organization_id)

    # ---------------- Users ----------------
    @classmethod
    def list_users(
        cls,
        role: str | None = None,
        organization_id: str | None = None,
        status: str | None = None,
    ) -> list[dict[str, Any]]:
        if cls.backend_mode() == 'mongodb':
            query: dict[str, Any] = {}
            if role:
                query['role'] = role
            if organization_id:
                query['organization_id'] = organization_id
            if status:
                query['status'] = status
            docs = MongoDBClient.get_db()['users'].find(query).sort('created_at', -1)
            return [_strip_mongo_id(d) for d in docs if d]
        clauses: list[str] = []
        params: list[Any] = []
        if role:
            clauses.append('role = ?')
            params.append(role)
        if organization_id:
            clauses.append('organization_id = ?')
            params.append(organization_id)
        if status:
            clauses.append('status = ?')
            params.append(status)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ''
        with _get_sqlite_conn() as conn:
            rows = conn.execute(
                f'SELECT * FROM users {where_sql} ORDER BY created_at DESC',
                params,
            ).fetchall()
            return [dict(row) for row in rows]

    @classmethod
    def get_user_by_id(cls, user_id: str) -> dict[str, Any] | None:
        if cls.backend_mode() == 'mongodb':
            doc = MongoDBClient.get_db()['users'].find_one({'user_id': user_id})
            return _strip_mongo_id(doc)
        with _get_sqlite_conn() as conn:
            row = conn.execute('SELECT * FROM users WHERE user_id = ?', (user_id,)).fetchone()
            return dict(row) if row else None

    @classmethod
    def get_user_by_email(cls, email: str) -> dict[str, Any] | None:
        normalized = email.strip().lower()
        if cls.backend_mode() == 'mongodb':
            doc = MongoDBClient.get_db()['users'].find_one({'email': normalized})
            return _strip_mongo_id(doc)
        with _get_sqlite_conn() as conn:
            row = conn.execute('SELECT * FROM users WHERE lower(email) = ?', (normalized,)).fetchone()
            return dict(row) if row else None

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
        if cls.backend_mode() == 'mongodb':
            MongoDBClient.get_db()['users'].insert_one(dict(payload))
            return payload
        with _get_sqlite_conn() as conn:
            conn.execute(
                """
                INSERT INTO users (
                    user_id, name, email, password_hash, role,
                    organization_id, status, access_status, last_login, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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

    @classmethod
    def update_user(cls, user_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        if not patch:
            return cls.get_user_by_id(user_id)
        updates = dict(patch)
        if 'email' in updates and updates['email']:
            updates['email'] = updates['email'].strip().lower()
        if cls.backend_mode() == 'mongodb':
            MongoDBClient.get_db()['users'].update_one({'user_id': user_id}, {'$set': updates})
            return cls.get_user_by_id(user_id)
        allowed = {'name', 'email', 'password_hash', 'role', 'organization_id', 'status', 'access_status', 'last_login'}
        filtered = {k: v for k, v in updates.items() if k in allowed}
        if not filtered:
            return cls.get_user_by_id(user_id)
        assignments = ', '.join(f'{col} = ?' for col in filtered)
        values = [*filtered.values(), user_id]
        with _get_sqlite_conn() as conn:
            conn.execute(f'UPDATE users SET {assignments} WHERE user_id = ?', values)
        return cls.get_user_by_id(user_id)

    # ---------------- Activity Logs ----------------
    @classmethod
    def append_activity_log(cls, doc: dict[str, Any]) -> dict[str, Any]:
        if cls.backend_mode() == 'mongodb':
            MongoDBClient.get_db()['activity_logs'].insert_one(dict(doc))
            return dict(doc)
        with _get_sqlite_conn() as conn:
            conn.execute(
                """
                INSERT INTO activity_logs (
                    log_id, user_id, actor_name, actor_email, actor_role,
                    organization_id, action, description, timestamp
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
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

    @classmethod
    def list_activity_logs(
        cls,
        limit: int = 200,
        action: str | None = None,
        actor_role: str | None = None,
        organization_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if cls.backend_mode() == 'mongodb':
            query: dict[str, Any] = {}
            if action:
                query['action'] = action
            if actor_role:
                query['actor_role'] = actor_role
            if organization_id:
                query['organization_id'] = organization_id
            docs = MongoDBClient.get_db()['activity_logs'].find(query).sort('timestamp', -1).limit(limit)
            return [_strip_mongo_id(d) for d in docs if d]
        clauses: list[str] = []
        params: list[Any] = []
        if action:
            clauses.append('action = ?')
            params.append(action)
        if actor_role:
            clauses.append('actor_role = ?')
            params.append(actor_role)
        if organization_id:
            clauses.append('organization_id = ?')
            params.append(organization_id)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ''
        params.append(limit)
        with _get_sqlite_conn() as conn:
            rows = conn.execute(
                f'SELECT * FROM activity_logs {where_sql} ORDER BY timestamp DESC LIMIT ?',
                params,
            ).fetchall()
            return [dict(row) for row in rows]

    # ---------------- Access Requests ----------------
    @classmethod
    def list_access_requests(cls, status: str | None = None) -> list[dict[str, Any]]:
        if cls.backend_mode() == 'mongodb':
            query: dict[str, Any] = {'status': status} if status else {}
            docs = MongoDBClient.get_db()['access_requests'].find(query).sort('requested_at', -1)
            return [_strip_mongo_id(d) for d in docs if d]
        with _get_sqlite_conn() as conn:
            if status:
                rows = conn.execute(
                    'SELECT * FROM access_requests WHERE status = ? ORDER BY requested_at DESC',
                    (status,),
                ).fetchall()
            else:
                rows = conn.execute('SELECT * FROM access_requests ORDER BY requested_at DESC').fetchall()
            return [dict(row) for row in rows]

    @classmethod
    def get_access_request(cls, request_id: str) -> dict[str, Any] | None:
        if cls.backend_mode() == 'mongodb':
            doc = MongoDBClient.get_db()['access_requests'].find_one({'request_id': request_id})
            return _strip_mongo_id(doc)
        with _get_sqlite_conn() as conn:
            row = conn.execute(
                'SELECT * FROM access_requests WHERE request_id = ?',
                (request_id,),
            ).fetchone()
            return dict(row) if row else None

    @classmethod
    def create_access_request(cls, doc: dict[str, Any]) -> dict[str, Any]:
        payload = {**doc, 'email': doc['email'].strip().lower()}
        if cls.backend_mode() == 'mongodb':
            MongoDBClient.get_db()['access_requests'].insert_one(dict(payload))
            return payload
        with _get_sqlite_conn() as conn:
            conn.execute(
                """
                INSERT INTO access_requests (
                    request_id, user_id, name, email, password_hash,
                    organization_id, reason, status, requested_at, reviewed_at, reviewed_by
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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

    @classmethod
    def update_access_request(cls, request_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        if not patch:
            return cls.get_access_request(request_id)
        if cls.backend_mode() == 'mongodb':
            MongoDBClient.get_db()['access_requests'].update_one({'request_id': request_id}, {'$set': patch})
            return cls.get_access_request(request_id)
        allowed = {'user_id', 'organization_id', 'status', 'reviewed_at', 'reviewed_by'}
        filtered = {k: v for k, v in patch.items() if k in allowed}
        if not filtered:
            return cls.get_access_request(request_id)
        assignments = ', '.join(f'{col} = ?' for col in filtered)
        values = [*filtered.values(), request_id]
        with _get_sqlite_conn() as conn:
            conn.execute(f'UPDATE access_requests SET {assignments} WHERE request_id = ?', values)
        return cls.get_access_request(request_id)

    # ---------------- Password Resets ----------------
    @classmethod
    def create_password_reset(cls, doc: dict[str, Any]) -> dict[str, Any]:
        if cls.backend_mode() == 'mongodb':
            MongoDBClient.get_db()['password_resets'].insert_one(dict(doc))
            return dict(doc)
        with _get_sqlite_conn() as conn:
            conn.execute(
                """
                INSERT INTO password_resets (token, user_id, email, expires_at, used, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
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

    @classmethod
    def get_password_reset(cls, token: str) -> dict[str, Any] | None:
        if cls.backend_mode() == 'mongodb':
            doc = MongoDBClient.get_db()['password_resets'].find_one({'token': token})
            return _strip_mongo_id(doc)
        with _get_sqlite_conn() as conn:
            row = conn.execute('SELECT * FROM password_resets WHERE token = ?', (token,)).fetchone()
            if not row:
                return None
            item = dict(row)
            item['used'] = bool(item['used'])
            return item

    @classmethod
    def mark_password_reset_used(cls, token: str) -> None:
        if cls.backend_mode() == 'mongodb':
            MongoDBClient.get_db()['password_resets'].update_one({'token': token}, {'$set': {'used': True}})
            return
        with _get_sqlite_conn() as conn:
            conn.execute('UPDATE password_resets SET used = 1 WHERE token = ?', (token,))

    # ---------------- Activation Tokens ----------------
    @classmethod
    def create_activation_token(cls, doc: dict[str, Any]) -> dict[str, Any]:
        if cls.backend_mode() == 'mongodb':
            MongoDBClient.get_db()['activation_tokens'].insert_one(dict(doc))
            return dict(doc)
        with _get_sqlite_conn() as conn:
            conn.execute(
                """
                INSERT INTO activation_tokens (
                    token, user_id, email, organization_id, expires_at, used, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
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

    @classmethod
    def get_activation_token(cls, token: str) -> dict[str, Any] | None:
        if cls.backend_mode() == 'mongodb':
            doc = MongoDBClient.get_db()['activation_tokens'].find_one({'token': token})
            return _strip_mongo_id(doc)
        with _get_sqlite_conn() as conn:
            row = conn.execute('SELECT * FROM activation_tokens WHERE token = ?', (token,)).fetchone()
            if not row:
                return None
            item = dict(row)
            item['used'] = bool(item['used'])
            return item

    @classmethod
    def mark_activation_token_used(cls, token: str) -> None:
        if cls.backend_mode() == 'mongodb':
            MongoDBClient.get_db()['activation_tokens'].update_one({'token': token}, {'$set': {'used': True}})
            return
        with _get_sqlite_conn() as conn:
            conn.execute('UPDATE activation_tokens SET used = 1 WHERE token = ?', (token,))

    # ---------------- Platform Settings ----------------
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
        if cls.backend_mode() == 'mongodb':
            doc = MongoDBClient.get_db()['platform_settings'].find_one({'key': 'global'})
            if not doc:
                return defaults
            return {**defaults, **doc.get('value', {})}
        with _get_sqlite_conn() as conn:
            row = conn.execute('SELECT value_json FROM platform_settings WHERE key = ?', ('global',)).fetchone()
            if not row:
                return defaults
            return {**defaults, **json.loads(row['value_json'])}

    @classmethod
    def update_settings(cls, patch: dict[str, Any], updated_at: str) -> dict[str, Any]:
        merged = {**cls.get_settings(), **patch}
        if cls.backend_mode() == 'mongodb':
            MongoDBClient.get_db()['platform_settings'].update_one(
                {'key': 'global'},
                {'$set': {'key': 'global', 'value': merged, 'updated_at': updated_at}},
                upsert=True,
            )
            return merged
        with _get_sqlite_conn() as conn:
            conn.execute(
                """
                INSERT INTO platform_settings (key, value_json, updated_at)
                VALUES ('global', ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                """,
                (json.dumps(merged), updated_at),
            )
            return merged

    # ---------------- Tenant-Scoped Fraud Data ----------------
    @classmethod
    def list_org_items(
        cls,
        collection: str,
        organization_id: str | None = None,
        extra_filter: dict[str, Any] | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        if cls.backend_mode() == 'mongodb':
            query: dict[str, Any] = dict(extra_filter or {})
            if organization_id is not None:
                query['organization_id'] = organization_id
            docs = MongoDBClient.get_db()[collection].find(query).limit(limit)
            return [_strip_mongo_id(d) for d in docs if d]
        with _get_sqlite_conn() as conn:
            if organization_id is not None:
                rows = conn.execute(
                    'SELECT data_json FROM tenant_records WHERE collection = ? AND organization_id = ? LIMIT ?',
                    (collection, organization_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    'SELECT data_json FROM tenant_records WHERE collection = ? LIMIT ?',
                    (collection, limit),
                ).fetchall()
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
        if cls.backend_mode() == 'mongodb':
            collection = MongoDBClient.get_db()['transactions']
            total = int(collection.count_documents(query))
            if sort_by == 'amount':
                sort = [('amount', direction), ('timestamp', direction)]
            else:
                sort = [('timestamp', direction), ('date', direction)]
            docs = collection.find(query).sort(sort).skip(offset).limit(page_size)
            return ([_strip_mongo_id(doc) for doc in docs if doc], total)

        with _get_sqlite_conn() as conn:
            rows = conn.execute(
                'SELECT data_json FROM tenant_records WHERE collection = ? AND organization_id = ?',
                ('transactions', organization_id),
            ).fetchall()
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
        if cls.backend_mode() == 'mongodb':
            query: dict[str, Any] = {id_field: item_id}
            if organization_id is not None:
                query['organization_id'] = organization_id
            doc = MongoDBClient.get_db()[collection].find_one(query)
            return _strip_mongo_id(doc)
        with _get_sqlite_conn() as conn:
            if organization_id is not None:
                record_ids = [item_id]
                if collection == 'transactions':
                    record_ids.insert(0, json.dumps([organization_id, item_id], separators=(',', ':')))
                placeholders = ','.join('?' for _ in record_ids)
                row = conn.execute(
                    f'SELECT data_json FROM tenant_records WHERE collection = ? AND organization_id = ? AND record_id IN ({placeholders}) LIMIT 1',
                    (collection, organization_id, *record_ids),
                ).fetchone()
            else:
                row = conn.execute(
                    'SELECT data_json FROM tenant_records WHERE collection = ? AND record_id = ?',
                    (collection, item_id),
                ).fetchone()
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

        if cls.backend_mode() == 'mongodb':
            try:
                MongoDBClient.get_db()[collection].insert_one(dict(doc))
            except DuplicateKeyError as exc:
                raise DuplicateOrgRecordError(f'{id_field} already exists in this organization') from exc
            return dict(doc)

        storage_id = (
            json.dumps([organization_id, record_id], separators=(',', ':'))
            if collection == 'transactions'
            else record_id
        )
        try:
            with _get_sqlite_conn() as conn:
                conn.execute(
                    """
                    INSERT INTO tenant_records (collection, record_id, organization_id, data_json)
                    VALUES (?, ?, ?, ?)
                    """,
                    (collection, storage_id, organization_id, json.dumps(doc)),
                )
        except sqlite3.IntegrityError as exc:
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
        if cls.backend_mode() == 'mongodb':
            query: dict[str, Any] = {id_field: record_id}
            if collection == 'transactions':
                query['organization_id'] = organization_id
            MongoDBClient.get_db()[collection].update_one(
                query,
                {'$set': dict(doc)},
                upsert=True,
            )
            return dict(doc)
        if collection == 'transactions':
            record_id = json.dumps([organization_id, record_id], separators=(',', ':'))
        with _get_sqlite_conn() as conn:
            conn.execute(
                """
                INSERT INTO tenant_records (collection, record_id, organization_id, data_json)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(collection, record_id) DO UPDATE SET
                    organization_id = excluded.organization_id,
                    data_json = excluded.data_json
                """,
                (collection, record_id, organization_id, json.dumps(doc)),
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
        if cls.backend_mode() == 'mongodb':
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
        with _get_sqlite_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute(
                'SELECT data_json FROM tenant_records WHERE collection = ? AND record_id = ? AND organization_id = ?',
                (collection, record_id, organization_id),
            ).fetchone()
            if not row:
                return None
            document = json.loads(row['data_json'])
            if any(document.get(key) != value for key, value in expected.items()):
                return None
            document.update(updates)
            conn.execute(
                'UPDATE tenant_records SET data_json = ? WHERE collection = ? AND record_id = ? AND organization_id = ?',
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
        if cls.backend_mode() == 'mongodb':
            collection = MongoDBClient.get_db()['alerts']
            collection.update_one(
                {'alert_id': alert_id, 'organization_id': organization_id},
                {'$addToSet': {'read_by': user_id}},
            )
            return _strip_mongo_id(collection.find_one({
                'alert_id': alert_id,
                'organization_id': organization_id,
            }))

        with _get_sqlite_conn() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = conn.execute(
                'SELECT data_json FROM tenant_records WHERE collection = ? AND record_id = ? AND organization_id = ?',
                ('alerts', alert_id, organization_id),
            ).fetchone()
            if not row:
                return None
            document = json.loads(row['data_json'])
            read_by = document.get('read_by')
            if not isinstance(read_by, list):
                read_by = []
            if user_id not in read_by:
                document['read_by'] = [*read_by, user_id]
                conn.execute(
                    'UPDATE tenant_records SET data_json = ? WHERE collection = ? AND record_id = ? AND organization_id = ?',
                    (json.dumps(document), 'alerts', alert_id, organization_id),
                )
            return document

    @classmethod
    def count_org_items(cls, collection: str, organization_id: str | None = None) -> int:
        if cls.backend_mode() == 'mongodb':
            query = {'organization_id': organization_id} if organization_id is not None else {}
            return int(MongoDBClient.get_db()[collection].count_documents(query))
        with _get_sqlite_conn() as conn:
            if organization_id is not None:
                row = conn.execute(
                    'SELECT COUNT(*) AS cnt FROM tenant_records WHERE collection = ? AND organization_id = ?',
                    (collection, organization_id),
                ).fetchone()
            else:
                row = conn.execute(
                    'SELECT COUNT(*) AS cnt FROM tenant_records WHERE collection = ?',
                    (collection,),
                ).fetchone()
            return int(row['cnt']) if row else 0

    # ---------------- Issue Reports ----------------
    @classmethod
    def create_issue_report(cls, doc: dict[str, Any]) -> dict[str, Any]:
        if cls.backend_mode() == 'mongodb':
            MongoDBClient.get_db()['issue_reports'].insert_one(dict(doc))
            return dict(doc)
        with _get_sqlite_conn() as conn:
            conn.execute(
                """
                INSERT INTO issue_reports (
                    report_id, analyst_id, analyst_name, analyst_email,
                    organization_id, organization_name, problem, description,
                    status, admin_response, responded_by, responded_at,
                    is_read, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
        if cls.backend_mode() == 'mongodb':
            query: dict[str, Any] = {}
            if analyst_id:
                query['analyst_id'] = analyst_id
            if organization_id:
                query['organization_id'] = organization_id
            if status:
                query['status'] = status
            docs = MongoDBClient.get_db()['issue_reports'].find(query).sort('created_at', -1)
            return [_strip_mongo_id(d) for d in docs if d]
        clauses: list[str] = []
        params: list[Any] = []
        if analyst_id:
            clauses.append('analyst_id = ?')
            params.append(analyst_id)
        if organization_id:
            clauses.append('organization_id = ?')
            params.append(organization_id)
        if status:
            clauses.append('status = ?')
            params.append(status)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ''
        with _get_sqlite_conn() as conn:
            rows = conn.execute(
                f'SELECT * FROM issue_reports {where_sql} ORDER BY created_at DESC',
                params,
            ).fetchall()
            return [cls._normalize_issue_row(row) for row in rows]

    @classmethod
    def get_issue_report(cls, report_id: str) -> dict[str, Any] | None:
        if cls.backend_mode() == 'mongodb':
            doc = MongoDBClient.get_db()['issue_reports'].find_one({'report_id': report_id})
            return _strip_mongo_id(doc)
        with _get_sqlite_conn() as conn:
            row = conn.execute(
                'SELECT * FROM issue_reports WHERE report_id = ?',
                (report_id,),
            ).fetchone()
            return cls._normalize_issue_row(row) if row else None

    @classmethod
    def update_issue_report(cls, report_id: str, patch: dict[str, Any]) -> dict[str, Any] | None:
        if not patch:
            return cls.get_issue_report(report_id)
        if cls.backend_mode() == 'mongodb':
            MongoDBClient.get_db()['issue_reports'].update_one(
                {'report_id': report_id},
                {'$set': dict(patch)},
            )
            return cls.get_issue_report(report_id)
        allowed = {'status', 'admin_response', 'responded_by', 'responded_at', 'is_read', 'updated_at'}
        updates = {}
        for key, value in patch.items():
            if key not in allowed:
                continue
            if key == 'is_read':
                updates[key] = 1 if value else 0
            else:
                updates[key] = value
        if not updates:
            return cls.get_issue_report(report_id)
        assignments = ', '.join(f'{col} = ?' for col in updates)
        values = [*updates.values(), report_id]
        with _get_sqlite_conn() as conn:
            conn.execute(f'UPDATE issue_reports SET {assignments} WHERE report_id = ?', values)
        return cls.get_issue_report(report_id)

    @classmethod
    def mark_all_issue_reports_read(cls, updated_at: str) -> int:
        if cls.backend_mode() == 'mongodb':
            res = MongoDBClient.get_db()['issue_reports'].update_many(
                {'is_read': False},
                {'$set': {'is_read': True, 'updated_at': updated_at}},
            )
            return int(res.modified_count)
        with _get_sqlite_conn() as conn:
            cur = conn.execute(
                'UPDATE issue_reports SET is_read = 1, updated_at = ? WHERE is_read = 0',
                (updated_at,),
            )
            return int(cur.rowcount)

    @classmethod
    def count_unread_issue_reports(cls) -> int:
        if cls.backend_mode() == 'mongodb':
            return int(MongoDBClient.get_db()['issue_reports'].count_documents({'is_read': False}))
        with _get_sqlite_conn() as conn:
            row = conn.execute('SELECT COUNT(*) AS cnt FROM issue_reports WHERE is_read = 0').fetchone()
            return int(row['cnt']) if row else 0
