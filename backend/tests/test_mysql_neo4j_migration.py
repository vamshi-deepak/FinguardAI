from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from app.db.migrate_sqlite_to_mysql import migrate_to_mysql
from app.db.mongodb import MongoDBClient
from app.db.mysql import MySQLClient
from app.db.neo4j import Neo4jClient
from app.db.store import DataStore
from app.routers.analyst import get_graph_entities
from app.services.neo4j_sync_service import Neo4jSyncService


class _FakeMigrationCursor:
    def __init__(self, executed: list[tuple[str, tuple]]):
        self.executed = executed
        self._last_count = 0

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, sql: str, params=()):
        self.executed.append((sql.strip(), tuple(params) if isinstance(params, (list, tuple)) else (params,)))
        if 'SELECT COUNT(*) AS cnt' in sql:
            self._last_count = 1
        else:
            self._last_count = 0

    def fetchone(self):
        return {'cnt': self._last_count}


class _FakeMigrationConn:
    def __init__(self, executed: list[tuple[str, tuple]]):
        self.executed = executed

    def cursor(self):
        return _FakeMigrationCursor(self.executed)


class MySQLAndNeo4jIntegrationTests(unittest.TestCase):
    def test_migrate_sqlite_to_mysql_reads_all_tables_and_preserves_sqlite_file(self):
        base_tmp = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(dir=str(base_tmp)) as tmp_dir:
            db_path = Path(tmp_dir) / 'sample.db'
            s_conn = sqlite3.connect(str(db_path))
            try:
                s_conn.executescript(
                    """
                    CREATE TABLE organizations (
                        organization_id TEXT PRIMARY KEY, organization_name TEXT, organization_type TEXT,
                        registration_number TEXT, official_email TEXT, alternate_email TEXT,
                        contact_person TEXT, phone TEXT, address TEXT, city TEXT, state TEXT,
                        country TEXT, postal_code TEXT, requested_analysts INTEGER, status TEXT,
                        rejection_reason TEXT, info_request_message TEXT, info_requested_at TEXT,
                        approved_at TEXT, approved_by TEXT, created_at TEXT
                    );
                    CREATE TABLE users (
                        user_id TEXT PRIMARY KEY, name TEXT, email TEXT, password_hash TEXT,
                        role TEXT, organization_id TEXT, status TEXT, access_status TEXT,
                        last_login TEXT, created_at TEXT
                    );
                    CREATE TABLE tenant_records (
                        collection TEXT, record_id TEXT, organization_id TEXT, data_json TEXT
                    );
                    INSERT INTO organizations VALUES (
                        'ORG-T1', 'Test Org', 'Bank', 'REG-1', 't@org.example', '', 'Lead',
                        '12345', 'Addr', 'Hyd', 'TS', 'India', '500001', 2, 'APPROVED',
                        '', '', NULL, NULL, NULL, '2026-12-17T00:00:00Z'
                    );
                    INSERT INTO users VALUES (
                        'USR-1', 'Alice', 'alice@org.example', 'hash', 'ANALYST',
                        'ORG-T1', 'ACTIVE', 'GRANTED', NULL, '2026-12-17T00:00:00Z'
                    );
                    INSERT INTO tenant_records VALUES (
                        'customers', 'C-1', 'ORG-T1', '{"customer_id":"C-1","name":"Cust One","country":"India","accountCount":1}'
                    );
                    INSERT INTO tenant_records VALUES (
                        'accounts', 'A-1', 'ORG-T1', '{"account_id":"A-1","customer_id":"C-1","customer_name":"Cust One","status":"ACTIVE"}'
                    );
                    """
                )
                s_conn.commit()
            finally:
                s_conn.close()

            executed: list[tuple[str, tuple]] = []

            @contextmanager
            def fake_conn(**_kwargs):
                yield _FakeMigrationConn(executed)

            with patch.object(MySQLClient, 'ensure_schema'), patch.object(
                MySQLClient, 'connection', side_effect=fake_conn
            ), patch.object(MongoDBClient, 'is_available', return_value=False), patch.object(
                DataStore, 'backend_mode', return_value='mysql'
            ):
                result = migrate_to_mysql(db_path, include_mongo_relational=False)

            self.assertEqual(result['status'], 'ok')
            self.assertTrue(db_path.exists())
            self.assertEqual(result['processed_rows']['organizations'], 1)
            self.assertEqual(result['processed_rows']['users'], 1)
            self.assertEqual(result['processed_rows']['customers'], 1)
            self.assertEqual(result['processed_rows']['accounts'], 1)
            sql_text = '\n'.join(stmt for stmt, _ in executed)
            self.assertIn('INSERT INTO organizations', sql_text)
            self.assertIn('INSERT INTO users', sql_text)
            self.assertIn('INSERT INTO customers', sql_text)
            self.assertIn('INSERT INTO accounts', sql_text)

    def test_get_graph_queries_neo4j_and_handles_offline_gracefully(self):
        with patch.object(Neo4jClient, 'is_available', return_value=False):
            res = get_graph_entities(entity_type='All', org_id='ORG-APEX')
        self.assertEqual(res['source'], 'neo4j')
        self.assertFalse(res['neo4j_connected'])
        self.assertEqual(res['nodes'], [])
        self.assertEqual(res['edges'], [])

    def test_sync_and_retrieve_neo4j_graph_with_mocked_session(self):
        cypher_calls: list[tuple[str, dict]] = []

        class FakeSession:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def run(self, query: str, **params):
                cypher_calls.append((query, params))
                if 'RETURN labels(n) AS labels' in query:
                    return [
                        {
                            'labels': ['Customer'],
                            'props': {
                                'node_key': 'ORG-APEX:Customer:C101',
                                'entity_id': 'C101',
                                'organization_id': 'ORG-APEX',
                                'name': 'Rohan Mehta',
                                'risk_score': 82.0,
                                'fraud_cases': 4,
                            },
                            'degree': 2,
                        },
                        {
                            'labels': ['Transaction'],
                            'props': {
                                'node_key': 'ORG-APEX:Transaction:T1024',
                                'entity_id': 'T1024',
                                'organization_id': 'ORG-APEX',
                                'risk_score': 92.0,
                                'is_flagged': True,
                            },
                            'degree': 3,
                        },
                    ]
                if 'RETURN type(r) AS rel_type' in query:
                    return [
                        {
                            'rel_type': 'INITIATED',
                            'src_props': {'node_key': 'ORG-APEX:Customer:C101', 'entity_id': 'C101', 'risk_score': 82.0},
                            'dst_props': {'node_key': 'ORG-APEX:Transaction:T1024', 'entity_id': 'T1024', 'risk_score': 92.0},
                            'rel_props': {},
                        }
                    ]
                return []

        with patch.object(Neo4jClient, 'is_available', return_value=True), patch.object(
            Neo4jClient, 'ensure_constraints'
        ), patch.object(
            Neo4jClient, 'session', side_effect=lambda: FakeSession()
        ), patch.object(
            DataStore, 'list_organizations', return_value=[{'organization_id': 'ORG-APEX', 'organization_name': 'Apex Bank', 'status': 'APPROVED'}]
        ), patch.object(
            DataStore, 'list_users', return_value=[{'user_id': 'U1', 'name': 'Aisha', 'email': 'a@apex.test', 'role': 'ANALYST', 'organization_id': 'ORG-APEX', 'status': 'ACTIVE'}]
        ), patch.object(
            DataStore,
            'list_org_items',
            side_effect=lambda coll, *_a, **_kw: {
                'customers': [{'customer_id': 'C101', 'organization_id': 'ORG-APEX', 'name': 'Rohan Mehta', 'country': 'India'}],
                'accounts': [{'account_id': 'A501', 'organization_id': 'ORG-APEX', 'customer_id': 'C101', 'device_id': 'D44', 'card_id': 'CARD-1'}],
                'transactions': [{'transaction_id': 'T1024', 'organization_id': 'ORG-APEX', 'sender_account_id': 'A501', 'merchantName': 'JetWave', 'amount': 50000}],
                'investigations': [],
            }[coll],
        ):
            sync_res = Neo4jSyncService.sync_all_from_mysql_and_mongo('ORG-APEX')
            graph_res = get_graph_entities(entity_type='All', org_id='ORG-APEX')

        self.assertEqual(sync_res['status'], 'success')
        self.assertEqual(sync_res['synced']['transactions'], 1)
        self.assertEqual(sync_res['synced']['customers'], 1)
        self.assertEqual(graph_res['source'], 'neo4j')
        self.assertTrue(graph_res['neo4j_connected'])
        self.assertEqual(len(graph_res['nodes']), 2)
        self.assertEqual(graph_res['edges'][0]['type'], 'INITIATED')
        self.assertTrue(any('MERGE (t:Transaction' in q for q, _ in cypher_calls))


if __name__ == '__main__':
    unittest.main()
