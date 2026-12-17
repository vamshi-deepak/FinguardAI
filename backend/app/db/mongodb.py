import os
import time
from typing import Any

from dotenv import find_dotenv, load_dotenv
from pymongo import MongoClient

load_dotenv(find_dotenv(usecwd=True))


class MongoDBClient:
    _instance: MongoClient | None = None
    _last_probe_at: float = 0.0
    _last_probe_ok: bool = False

    @classmethod
    def get_client(cls, timeout_ms: int = 1200) -> MongoClient:
        if cls._instance is None:
            uri = os.getenv('MONGODB_URI', 'mongodb://localhost:27017')
            cls._instance = MongoClient(
                uri,
                serverSelectionTimeoutMS=timeout_ms,
                connectTimeoutMS=timeout_ms,
                socketTimeoutMS=timeout_ms,
            )
        return cls._instance

    @classmethod
    def get_db(cls) -> Any:
        db_name = os.getenv('MONGODB_DATABASE', 'finguard')
        return cls.get_client()[db_name]

    @classmethod
    def is_available(cls, force_refresh: bool = False) -> bool:
        now = time.monotonic()
        if not force_refresh and cls._last_probe_at and (now - cls._last_probe_at) < 30.0:
            return cls._last_probe_ok
        try:
            cls.get_client().admin.command('ping')
            cls._last_probe_ok = True
        except Exception:
            cls._last_probe_ok = False
        cls._last_probe_at = now
        return cls._last_probe_ok

    @classmethod
    def ensure_indexes(cls) -> None:
        db = cls.get_db()
        db.organizations.create_index('organization_id', unique=True)
        db.organizations.create_index('status')

        db.users.create_index('user_id', unique=True)
        db.users.create_index('email', unique=True)
        db.users.create_index('organization_id')
        db.users.create_index('role')

        db.activity_logs.create_index('log_id', unique=True)
        db.activity_logs.create_index('user_id')
        db.activity_logs.create_index('organization_id')
        db.activity_logs.create_index('timestamp')

        db.access_requests.create_index('request_id', unique=True)
        db.access_requests.create_index('email')
        db.access_requests.create_index('status')

        db.password_resets.create_index('token', unique=True)
        db.activation_tokens.create_index('token', unique=True)
        db.activation_tokens.create_index('user_id')

        for coll in (
            'transactions',
            'customers',
            'accounts',
            'fraud_flags',
            'investigations',
            'alerts',
            'reports',
            'graph_nodes',
            'graph_edges',
            'datasets',
            'agent_decisions',
        ):
            db[coll].create_index('organization_id')

        transaction_indexes = db.transactions.index_information()
        for index_name, index_info in transaction_indexes.items():
            if (
                index_info.get('unique')
                and index_info.get('key') == [('transaction_id', 1)]
            ):
                db.transactions.drop_index(index_name)
        db.transactions.create_index(
            [('organization_id', 1), ('transaction_id', 1)],
            unique=True,
            name='organization_transaction_id_unique',
        )
        db.transactions.create_index([('organization_id', 1), ('timestamp', -1)])
        db.transactions.create_index([('organization_id', 1), ('amount', 1)])
        db.transactions.create_index([('organization_id', 1), ('customerId', 1)])
        db.transactions.create_index('account_id')
        db.transactions.create_index('timestamp')

        db.accounts.create_index('account_id', unique=True)
        db.customers.create_index('customer_id', unique=True)
        db.investigations.create_index('investigation_id', unique=True)
        db.alerts.create_index('alert_id', unique=True)
        db.reports.create_index('report_id', unique=True)
        db.datasets.create_index('dataset_id', unique=True)

        db.blocklist.create_index('entity_id')
        db.blocklist.create_index('entity_type')

        db.issue_reports.create_index('report_id', unique=True)
        db.issue_reports.create_index('analyst_id')
        db.issue_reports.create_index('organization_id')
        db.issue_reports.create_index('status')
        db.issue_reports.create_index('created_at')

    @classmethod
    def health_check(cls) -> dict[str, Any]:
        try:
            client = cls.get_client()
            client.admin.command('ping')
            db_name = os.getenv('MONGODB_DATABASE', 'finguard')
            database = client[db_name]
            collection_names = database.list_collection_names()
            cls._last_probe_ok = True
            cls._last_probe_at = time.monotonic()
            return {'status': 'ok', 'database': db_name, 'collections': collection_names}
        except Exception as exc:  # pragma: no cover
            cls._last_probe_ok = False
            cls._last_probe_at = time.monotonic()
            return {'status': 'error', 'message': str(exc)}
