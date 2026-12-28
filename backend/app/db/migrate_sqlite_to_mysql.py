from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any

from dotenv import find_dotenv, load_dotenv

from app.db.mongodb import MongoDBClient
from app.db.mysql import MySQLClient
from app.db.store import DataStore, _account_to_params, _customer_to_params

load_dotenv(find_dotenv(usecwd=True))

_DEFAULT_SQLITE_PATH = Path(__file__).resolve().parents[2] / 'finguard.db'
_MONGO_DOC_COLLECTIONS = {
    'transactions',
    'transaction_batches',
    'alerts',
    'investigations',
    'fraud_flags',
    'reports',
    'datasets',
    'blocklist',
    'agent_decisions',
}


def _read_sqlite_rows(conn: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?",
        (table,),
    ).fetchone()
    if not exists:
        return []
    return [dict(row) for row in conn.execute(f'SELECT * FROM `{table}`').fetchall()]


def _upsert_org_mysql(cur: Any, row: dict[str, Any]) -> None:
    cur.execute(
        """
        INSERT INTO organizations (
            organization_id, organization_name, organization_type, registration_number,
            official_email, alternate_email, contact_person, phone, address,
            city, state, country, postal_code, requested_analysts, status,
            rejection_reason, info_request_message, info_requested_at,
            approved_at, approved_by, created_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            organization_name = VALUES(organization_name),
            organization_type = VALUES(organization_type),
            registration_number = VALUES(registration_number),
            official_email = VALUES(official_email),
            alternate_email = VALUES(alternate_email),
            contact_person = VALUES(contact_person),
            phone = VALUES(phone),
            address = VALUES(address),
            city = VALUES(city),
            state = VALUES(state),
            country = VALUES(country),
            postal_code = VALUES(postal_code),
            requested_analysts = VALUES(requested_analysts),
            status = VALUES(status),
            rejection_reason = VALUES(rejection_reason),
            info_request_message = VALUES(info_request_message),
            info_requested_at = VALUES(info_requested_at),
            approved_at = VALUES(approved_at),
            approved_by = VALUES(approved_by)
        """,
        (
            row['organization_id'],
            row['organization_name'],
            row.get('organization_type') or 'Private Limited Company',
            row.get('registration_number') or '',
            (row['official_email'] or '').strip().lower(),
            row.get('alternate_email') or '',
            row.get('contact_person') or '',
            row['phone'],
            row['address'],
            row.get('city') or '',
            row.get('state') or '',
            row.get('country') or '',
            row.get('postal_code') or '',
            int(row.get('requested_analysts') or 1),
            row.get('status') or 'PENDING',
            row.get('rejection_reason') or '',
            row.get('info_request_message') or '',
            row.get('info_requested_at'),
            row.get('approved_at'),
            row.get('approved_by'),
            row['created_at'],
        ),
    )


def _upsert_user_mysql(cur: Any, row: dict[str, Any]) -> None:
    cur.execute(
        """
        INSERT INTO users (
            user_id, name, email, password_hash, role,
            organization_id, status, access_status, last_login, created_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            name = VALUES(name),
            email = VALUES(email),
            password_hash = VALUES(password_hash),
            role = VALUES(role),
            organization_id = VALUES(organization_id),
            status = VALUES(status),
            access_status = VALUES(access_status),
            last_login = VALUES(last_login)
        """,
        (
            row['user_id'],
            row['name'],
            (row['email'] or '').strip().lower(),
            row['password_hash'],
            row['role'],
            row.get('organization_id'),
            row.get('status') or 'ACTIVE',
            row.get('access_status') or 'GRANTED',
            row.get('last_login'),
            row['created_at'],
        ),
    )


def _upsert_customer_mysql(cur: Any, doc: dict[str, Any]) -> None:
    if not doc.get('organization_id') or not (doc.get('customer_id') or doc.get('id')):
        return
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
        _customer_to_params(doc),
    )


def _upsert_account_mysql(cur: Any, doc: dict[str, Any]) -> None:
    if not doc.get('organization_id') or not doc.get('account_id'):
        return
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
        _account_to_params(doc),
    )


def _upsert_activity_log_mysql(cur: Any, row: dict[str, Any]) -> None:
    cur.execute(
        """
        INSERT IGNORE INTO activity_logs (
            log_id, user_id, actor_name, actor_email, actor_role,
            organization_id, action, description, timestamp
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            row['log_id'],
            row['user_id'],
            row.get('actor_name') or '',
            row.get('actor_email') or '',
            row.get('actor_role') or '',
            row.get('organization_id'),
            row['action'],
            row['description'],
            row['timestamp'],
        ),
    )


def _upsert_access_request_mysql(cur: Any, row: dict[str, Any]) -> None:
    cur.execute(
        """
        INSERT INTO access_requests (
            request_id, user_id, name, email, password_hash,
            organization_id, reason, status, requested_at, reviewed_at, reviewed_by
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            user_id = VALUES(user_id),
            organization_id = VALUES(organization_id),
            status = VALUES(status),
            reviewed_at = VALUES(reviewed_at),
            reviewed_by = VALUES(reviewed_by)
        """,
        (
            row['request_id'],
            row.get('user_id'),
            row['name'],
            (row['email'] or '').strip().lower(),
            row['password_hash'],
            row['organization_id'],
            row.get('reason') or '',
            row.get('status') or 'PENDING',
            row['requested_at'],
            row.get('reviewed_at'),
            row.get('reviewed_by'),
        ),
    )


def _upsert_token_mysql(cur: Any, table: str, row: dict[str, Any]) -> None:
    if table == 'password_resets':
        cur.execute(
            """
            INSERT INTO password_resets (token, user_id, email, expires_at, used, created_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE used = VALUES(used)
            """,
            (
                row['token'],
                row['user_id'],
                row['email'],
                row['expires_at'],
                1 if row.get('used') else 0,
                row['created_at'],
            ),
        )
    else:
        cur.execute(
            """
            INSERT INTO activation_tokens (
                token, user_id, email, organization_id, expires_at, used, created_at
            ) VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE used = VALUES(used)
            """,
            (
                row['token'],
                row['user_id'],
                row['email'],
                row['organization_id'],
                row['expires_at'],
                1 if row.get('used') else 0,
                row['created_at'],
            ),
        )


def _upsert_issue_report_mysql(cur: Any, row: dict[str, Any]) -> None:
    cur.execute(
        """
        INSERT INTO issue_reports (
            report_id, analyst_id, analyst_name, analyst_email,
            organization_id, organization_name, problem, description,
            status, admin_response, responded_by, responded_at,
            is_read, created_at, updated_at
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON DUPLICATE KEY UPDATE
            status = VALUES(status),
            admin_response = VALUES(admin_response),
            responded_by = VALUES(responded_by),
            responded_at = VALUES(responded_at),
            is_read = VALUES(is_read),
            updated_at = VALUES(updated_at)
        """,
        (
            row['report_id'],
            row['analyst_id'],
            row['analyst_name'],
            row['analyst_email'],
            row['organization_id'],
            row['organization_name'],
            row['problem'],
            row.get('description') or '',
            row.get('status') or 'NEW',
            row.get('admin_response') or '',
            row.get('responded_by'),
            row.get('responded_at'),
            1 if row.get('is_read') else 0,
            row['created_at'],
            row['updated_at'],
        ),
    )


def migrate_to_mysql(
    sqlite_path: Path | str = _DEFAULT_SQLITE_PATH,
    *,
    include_mongo_relational: bool = True,
) -> dict[str, Any]:
    """Migrate SQLite schema/data (and existing MongoDB relational records) into MySQL idempotently."""
    source_path = Path(sqlite_path)
    MySQLClient.ensure_schema()

    counts = {
        'organizations': 0,
        'users': 0,
        'customers': 0,
        'accounts': 0,
        'activity_logs': 0,
        'access_requests': 0,
        'password_resets': 0,
        'activation_tokens': 0,
        'platform_settings': 0,
        'issue_reports': 0,
        'tenant_records': 0,
        'mongo_backfilled_docs': 0,
    }

    mongo_available = MongoDBClient.is_available()
    mongo_db = MongoDBClient.get_db() if mongo_available else None

    with MySQLClient.connection(use_database=True, ensure_schema=False) as mysql_conn:
        with mysql_conn.cursor() as cur:
            if source_path.exists():
                s_conn = sqlite3.connect(f'file:{source_path}?mode=ro', uri=True)
                s_conn.row_factory = sqlite3.Row
                try:
                    for row in _read_sqlite_rows(s_conn, 'organizations'):
                        _upsert_org_mysql(cur, row)
                        counts['organizations'] += 1

                    for row in _read_sqlite_rows(s_conn, 'users'):
                        _upsert_user_mysql(cur, row)
                        counts['users'] += 1

                    for row in _read_sqlite_rows(s_conn, 'activity_logs'):
                        _upsert_activity_log_mysql(cur, row)
                        counts['activity_logs'] += 1

                    for row in _read_sqlite_rows(s_conn, 'access_requests'):
                        _upsert_access_request_mysql(cur, row)
                        counts['access_requests'] += 1

                    for row in _read_sqlite_rows(s_conn, 'password_resets'):
                        _upsert_token_mysql(cur, 'password_resets', row)
                        counts['password_resets'] += 1

                    for row in _read_sqlite_rows(s_conn, 'activation_tokens'):
                        _upsert_token_mysql(cur, 'activation_tokens', row)
                        counts['activation_tokens'] += 1

                    for row in _read_sqlite_rows(s_conn, 'platform_settings'):
                        cur.execute(
                            """
                            INSERT INTO platform_settings (setting_key, value_json, updated_at)
                            VALUES (%s, %s, %s)
                            ON DUPLICATE KEY UPDATE
                                value_json = VALUES(value_json),
                                updated_at = VALUES(updated_at)
                            """,
                            (row['key'], row['value_json'], row['updated_at']),
                        )
                        counts['platform_settings'] += 1

                    for row in _read_sqlite_rows(s_conn, 'issue_reports'):
                        _upsert_issue_report_mysql(cur, row)
                        counts['issue_reports'] += 1

                    for row in _read_sqlite_rows(s_conn, 'tenant_records'):
                        collection = row['collection']
                        doc = json.loads(row['data_json'])
                        doc.setdefault('organization_id', row['organization_id'])
                        if collection == 'customers':
                            _upsert_customer_mysql(cur, doc)
                            counts['customers'] += 1
                        elif collection == 'accounts':
                            _upsert_account_mysql(cur, doc)
                            counts['accounts'] += 1
                        else:
                            cur.execute(
                                """
                                INSERT INTO tenant_records (collection_name, record_id, organization_id, data_json)
                                VALUES (%s, %s, %s, %s)
                                ON DUPLICATE KEY UPDATE
                                    organization_id = VALUES(organization_id),
                                    data_json = VALUES(data_json)
                                """,
                                (collection, row['record_id'], row['organization_id'], row['data_json']),
                            )
                            counts['tenant_records'] += 1
                            if mongo_db is not None and collection in _MONGO_DOC_COLLECTIONS:
                                id_map = {
                                    'transactions': 'transaction_id',
                                    'transaction_batches': 'batch_id',
                                    'alerts': 'alert_id',
                                    'investigations': 'investigation_id',
                                    'fraud_flags': 'flag_id',
                                    'reports': 'report_id',
                                    'datasets': 'dataset_id',
                                }
                                id_field = id_map.get(collection)
                                if id_field and id_field in doc:
                                    query = {id_field: doc[id_field], 'organization_id': doc['organization_id']}
                                    mongo_db[collection].update_one(query, {'$setOnInsert': doc}, upsert=True)
                                    counts['mongo_backfilled_docs'] += 1
                finally:
                    s_conn.close()

            if include_mongo_relational and mongo_db is not None:
                for doc in mongo_db['organizations'].find():
                    doc.pop('_id', None)
                    _upsert_org_mysql(cur, doc)
                    counts['organizations'] += 1

                for doc in mongo_db['users'].find():
                    doc.pop('_id', None)
                    _upsert_user_mysql(cur, doc)
                    counts['users'] += 1

                for doc in mongo_db['customers'].find():
                    doc.pop('_id', None)
                    _upsert_customer_mysql(cur, doc)
                    counts['customers'] += 1

                for doc in mongo_db['accounts'].find():
                    doc.pop('_id', None)
                    _upsert_account_mysql(cur, doc)
                    counts['accounts'] += 1

                for doc in mongo_db['activity_logs'].find():
                    doc.pop('_id', None)
                    _upsert_activity_log_mysql(cur, doc)
                    counts['activity_logs'] += 1

                for doc in mongo_db['access_requests'].find():
                    doc.pop('_id', None)
                    _upsert_access_request_mysql(cur, doc)
                    counts['access_requests'] += 1

                for doc in mongo_db['password_resets'].find():
                    doc.pop('_id', None)
                    _upsert_token_mysql(cur, 'password_resets', doc)
                    counts['password_resets'] += 1

                for doc in mongo_db['activation_tokens'].find():
                    doc.pop('_id', None)
                    _upsert_token_mysql(cur, 'activation_tokens', doc)
                    counts['activation_tokens'] += 1

                for doc in mongo_db['issue_reports'].find():
                    doc.pop('_id', None)
                    _upsert_issue_report_mysql(cur, doc)
                    counts['issue_reports'] += 1

                settings_doc = mongo_db['platform_settings'].find_one({'key': 'global'})
                if settings_doc:
                    cur.execute(
                        """
                        INSERT INTO platform_settings (setting_key, value_json, updated_at)
                        VALUES (%s, %s, %s)
                        ON DUPLICATE KEY UPDATE
                            value_json = VALUES(value_json),
                            updated_at = VALUES(updated_at)
                        """,
                        ('global', json.dumps(settings_doc.get('value', {})), settings_doc.get('updated_at', '')),
                    )
                    counts['platform_settings'] += 1

        mysql_counts: dict[str, int] = {}
        with mysql_conn.cursor() as cur:
            for table in (
                'organizations',
                'users',
                'customers',
                'accounts',
                'activity_logs',
                'access_requests',
                'password_resets',
                'activation_tokens',
                'platform_settings',
                'issue_reports',
                'tenant_records',
            ):
                cur.execute(f'SELECT COUNT(*) AS cnt FROM `{table}`')
                row = cur.fetchone()
                mysql_counts[table] = int(row['cnt']) if row else 0

    return {
        'status': 'ok',
        'sqlite_path': str(source_path),
        'sqlite_preserved': source_path.exists(),
        'mysql_database': MySQLClient.config()['database'],
        'storage_mode': DataStore.backend_mode(),
        'processed_rows': counts,
        'mysql_counts': mysql_counts,
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Migrate FinGuard SQLite & relational data into MySQL.')
    parser.add_argument('--sqlite-path', default=str(_DEFAULT_SQLITE_PATH))
    parser.add_argument('--skip-mongo', action='store_true')
    args = parser.parse_args()
    result = migrate_to_mysql(args.sqlite_path, include_mongo_relational=not args.skip_mongo)
    print(json.dumps(result, indent=2))
