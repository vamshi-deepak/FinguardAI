from __future__ import annotations

import os
import re
import time
from contextlib import contextmanager
from typing import Any, Iterator

import pymysql
from dotenv import find_dotenv, load_dotenv
from pymysql.cursors import DictCursor

load_dotenv(find_dotenv(usecwd=True))


def _sanitize_identifier(value: str, fallback: str) -> str:
    cleaned = re.sub(r'[^A-Za-z0-9_]', '', value.strip())
    return cleaned or fallback


class MySQLClient:
    """MySQL connection and schema manager driven by .env configuration."""

    _schema_initialized = False
    _last_probe_at: float = 0.0
    _last_probe_ok: bool = False
    _last_error: str = ''

    @classmethod
    def config(cls) -> dict[str, Any]:
        return {
            'host': os.getenv('MYSQL_HOST', 'localhost').strip() or 'localhost',
            'port': int(os.getenv('MYSQL_PORT', '3306') or 3306),
            'user': os.getenv('MYSQL_USER', 'root').strip() or 'root',
            'password': os.getenv('MYSQL_PASSWORD', ''),
            'database': _sanitize_identifier(os.getenv('MYSQL_DATABASE', 'finguard'), 'finguard'),
        }

    @classmethod
    def reset_state(cls) -> None:
        cls._schema_initialized = False
        cls._last_probe_at = 0.0
        cls._last_probe_ok = False
        cls._last_error = ''

    @classmethod
    @contextmanager
    def connection(cls, *, use_database: bool = True, ensure_schema: bool = True) -> Iterator[pymysql.connections.Connection]:
        if use_database and ensure_schema and not cls._schema_initialized:
            cls.ensure_schema()
        cfg = cls.config()
        kwargs: dict[str, Any] = {
            'host': cfg['host'],
            'port': cfg['port'],
            'user': cfg['user'],
            'password': cfg['password'],
            'charset': 'utf8mb4',
            'cursorclass': DictCursor,
            'autocommit': False,
            'connect_timeout': 3,
        }
        if use_database:
            kwargs['database'] = cfg['database']

        conn = pymysql.connect(**kwargs)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @classmethod
    def ensure_schema(cls) -> None:
        cfg = cls.config()
        db_name = cfg['database']
        with cls.connection(use_database=False, ensure_schema=False) as server_conn:
            with server_conn.cursor() as cur:
                cur.execute(
                    f'CREATE DATABASE IF NOT EXISTS `{db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci'
                )

        ddl_statements = [
            """
            CREATE TABLE IF NOT EXISTS organizations (
                organization_id VARCHAR(64) PRIMARY KEY,
                organization_name VARCHAR(255) NOT NULL,
                organization_type VARCHAR(128) NOT NULL DEFAULT 'Private Limited Company',
                registration_number VARCHAR(128) NOT NULL DEFAULT '',
                official_email VARCHAR(255) NOT NULL,
                alternate_email VARCHAR(255) NOT NULL DEFAULT '',
                contact_person VARCHAR(255) NOT NULL DEFAULT '',
                phone VARCHAR(64) NOT NULL,
                address TEXT NOT NULL,
                city VARCHAR(128) NOT NULL DEFAULT '',
                state VARCHAR(128) NOT NULL DEFAULT '',
                country VARCHAR(128) NOT NULL DEFAULT '',
                postal_code VARCHAR(32) NOT NULL DEFAULT '',
                requested_analysts INT NOT NULL DEFAULT 1,
                status VARCHAR(32) NOT NULL DEFAULT 'PENDING',
                rejection_reason TEXT NOT NULL,
                info_request_message TEXT NOT NULL,
                info_requested_at VARCHAR(64) NULL,
                approved_at VARCHAR(64) NULL,
                approved_by VARCHAR(255) NULL,
                created_at VARCHAR(64) NOT NULL,
                INDEX idx_org_status (status),
                INDEX idx_org_email (official_email)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id VARCHAR(64) PRIMARY KEY,
                name VARCHAR(255) NOT NULL,
                email VARCHAR(255) NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role VARCHAR(32) NOT NULL,
                organization_id VARCHAR(64) NULL,
                status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
                access_status VARCHAR(32) NOT NULL DEFAULT 'GRANTED',
                last_login VARCHAR(64) NULL,
                created_at VARCHAR(64) NOT NULL,
                INDEX idx_users_org (organization_id),
                INDEX idx_users_role (role)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
            """
            CREATE TABLE IF NOT EXISTS customers (
                organization_id VARCHAR(64) NOT NULL,
                customer_id VARCHAR(64) NOT NULL,
                id VARCHAR(64) NOT NULL,
                name VARCHAR(255) NOT NULL,
                country VARCHAR(128) NOT NULL DEFAULT '',
                account_number VARCHAR(128) NOT NULL DEFAULT '',
                account_ids_json LONGTEXT NOT NULL,
                account_count INT NOT NULL DEFAULT 0,
                risk_score DOUBLE NULL,
                fraud_cases INT NOT NULL DEFAULT 0,
                status VARCHAR(32) NOT NULL DEFAULT 'Active',
                last_activity VARCHAR(64) NOT NULL DEFAULT '',
                source_account_id VARCHAR(128) NOT NULL DEFAULT '',
                extra_json LONGTEXT NOT NULL,
                PRIMARY KEY (organization_id, customer_id),
                INDEX idx_customers_org (organization_id),
                INDEX idx_customers_acct (organization_id, account_number)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
            """
            CREATE TABLE IF NOT EXISTS accounts (
                organization_id VARCHAR(64) NOT NULL,
                account_id VARCHAR(128) NOT NULL,
                customer_id VARCHAR(64) NOT NULL DEFAULT '',
                customer_name VARCHAR(255) NOT NULL DEFAULT '',
                status VARCHAR(32) NOT NULL DEFAULT 'ACTIVE',
                risk_score DOUBLE NULL,
                device_id VARCHAR(128) NOT NULL DEFAULT '',
                card_id VARCHAR(128) NOT NULL DEFAULT '',
                extra_json LONGTEXT NOT NULL,
                PRIMARY KEY (organization_id, account_id),
                INDEX idx_accounts_org (organization_id),
                INDEX idx_accounts_customer (organization_id, customer_id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
            """
            CREATE TABLE IF NOT EXISTS activity_logs (
                log_id VARCHAR(64) PRIMARY KEY,
                user_id VARCHAR(64) NOT NULL,
                actor_name VARCHAR(255) NOT NULL DEFAULT '',
                actor_email VARCHAR(255) NOT NULL DEFAULT '',
                actor_role VARCHAR(32) NOT NULL DEFAULT '',
                organization_id VARCHAR(64) NULL,
                action VARCHAR(64) NOT NULL,
                description TEXT NOT NULL,
                timestamp VARCHAR(64) NOT NULL,
                INDEX idx_logs_ts (timestamp),
                INDEX idx_logs_org (organization_id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
            """
            CREATE TABLE IF NOT EXISTS access_requests (
                request_id VARCHAR(64) PRIMARY KEY,
                user_id VARCHAR(64) NULL,
                name VARCHAR(255) NOT NULL,
                email VARCHAR(255) NOT NULL,
                password_hash TEXT NOT NULL,
                organization_id VARCHAR(64) NOT NULL,
                reason TEXT NOT NULL,
                status VARCHAR(32) NOT NULL DEFAULT 'PENDING',
                requested_at VARCHAR(64) NOT NULL,
                reviewed_at VARCHAR(64) NULL,
                reviewed_by VARCHAR(255) NULL,
                INDEX idx_access_req_status (status)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
            """
            CREATE TABLE IF NOT EXISTS password_resets (
                token VARCHAR(255) PRIMARY KEY,
                user_id VARCHAR(64) NOT NULL,
                email VARCHAR(255) NOT NULL,
                expires_at VARCHAR(64) NOT NULL,
                used TINYINT(1) NOT NULL DEFAULT 0,
                created_at VARCHAR(64) NOT NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
            """
            CREATE TABLE IF NOT EXISTS activation_tokens (
                token VARCHAR(255) PRIMARY KEY,
                user_id VARCHAR(64) NOT NULL,
                email VARCHAR(255) NOT NULL,
                organization_id VARCHAR(64) NOT NULL,
                expires_at VARCHAR(64) NOT NULL,
                used TINYINT(1) NOT NULL DEFAULT 0,
                created_at VARCHAR(64) NOT NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
            """
            CREATE TABLE IF NOT EXISTS platform_settings (
                setting_key VARCHAR(64) PRIMARY KEY,
                value_json LONGTEXT NOT NULL,
                updated_at VARCHAR(64) NOT NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
            """
            CREATE TABLE IF NOT EXISTS issue_reports (
                report_id VARCHAR(64) PRIMARY KEY,
                analyst_id VARCHAR(64) NOT NULL,
                analyst_name VARCHAR(255) NOT NULL,
                analyst_email VARCHAR(255) NOT NULL,
                organization_id VARCHAR(64) NOT NULL,
                organization_name VARCHAR(255) NOT NULL,
                problem VARCHAR(255) NOT NULL,
                description TEXT NOT NULL,
                status VARCHAR(32) NOT NULL DEFAULT 'NEW',
                admin_response TEXT NOT NULL,
                responded_by VARCHAR(255) NULL,
                responded_at VARCHAR(64) NULL,
                is_read TINYINT(1) NOT NULL DEFAULT 0,
                created_at VARCHAR(64) NOT NULL,
                updated_at VARCHAR(64) NOT NULL,
                INDEX idx_issue_analyst (analyst_id),
                INDEX idx_issue_org (organization_id),
                INDEX idx_issue_status (status),
                INDEX idx_issue_created (created_at)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
            """
            CREATE TABLE IF NOT EXISTS tenant_records (
                collection_name VARCHAR(64) NOT NULL,
                record_id VARCHAR(191) NOT NULL,
                organization_id VARCHAR(64) NOT NULL,
                data_json LONGTEXT NOT NULL,
                PRIMARY KEY (collection_name, record_id),
                INDEX idx_tenant_coll_org (collection_name, organization_id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
            """,
        ]

        with cls.connection(use_database=True, ensure_schema=False) as conn:
            with conn.cursor() as cur:
                for statement in ddl_statements:
                    cur.execute(statement)
        cls._schema_initialized = True

    @classmethod
    def is_available(cls, force_refresh: bool = False) -> bool:
        now = time.monotonic()
        if not force_refresh and cls._last_probe_at and (now - cls._last_probe_at) < 30.0:
            return cls._last_probe_ok
        try:
            cls.ensure_schema()
            with cls.connection(use_database=True, ensure_schema=False) as conn:
                with conn.cursor() as cur:
                    cur.execute('SELECT 1 AS ok')
                    cur.fetchone()
            cls._last_probe_ok = True
            cls._last_error = ''
        except Exception as exc:
            cls._last_probe_ok = False
            cls._last_error = str(exc)
        cls._last_probe_at = now
        return cls._last_probe_ok

    @classmethod
    def health_check(cls) -> dict[str, Any]:
        cfg = cls.config()
        try:
            ok = cls.is_available(force_refresh=True)
            if ok:
                return {
                    'status': 'ok',
                    'host': cfg['host'],
                    'port': cfg['port'],
                    'database': cfg['database'],
                }
            return {
                'status': 'error',
                'host': cfg['host'],
                'port': cfg['port'],
                'database': cfg['database'],
                'message': cls._last_error or 'Unable to connect to MySQL.',
            }
        except Exception as exc:
            return {
                'status': 'error',
                'host': cfg['host'],
                'port': cfg['port'],
                'database': cfg['database'],
                'message': str(exc),
            }
