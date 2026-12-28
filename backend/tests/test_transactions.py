from __future__ import annotations

from contextlib import contextmanager
import json
import unittest
from unittest.mock import patch

import pymysql
from fastapi import HTTPException
from pydantic import ValidationError

from app.db.mongodb import MongoDBClient
from app.db.mysql import MySQLClient
from app.db.store import DataStore, DuplicateOrgRecordError
from app.routers.transactions import TransactionCreatePayload, create_transaction, list_transactions


def valid_payload(**updates):
    values = {
        'transaction_id': 'TX-TEST-1',
        'amount': 100.5,
        'currency': 'USD',
        'transaction_type': 'Transfer',
        'sender_account_id': 'SRC-1',
        'receiver_account_id': 'DST-1',
        'customer_name': 'Alex Customer',
        'transaction_datetime': '2026-12-17T10:00:00Z',
        'location': 'New York, USA',
    }
    values.update(updates)
    return TransactionCreatePayload(**values)


class TransactionRouteTests(unittest.TestCase):
    def test_create_transaction_uses_authenticated_organization(self):
        created = {}
        customer_record = {}

        def capture_transaction(collection, id_field, document):
            created.update(document)
            return document

        def capture_customer(collection, id_field, document):
            customer_record.update(document)
            return document

        with patch.object(DataStore, 'get_org_item', return_value=None), patch.object(
            DataStore, 'upsert_org_item', side_effect=capture_customer
        ), patch.object(
            DataStore, 'create_org_item', side_effect=capture_transaction
        ), patch('app.routers.transactions.log_activity'):
            result = create_transaction(
                valid_payload(),
                current_user={
                    'user_id': 'analyst-a',
                    'name': 'Analyst A',
                    'email': 'analyst-a@example.test',
                    'role': 'ANALYST',
                    'organization_id': 'ORG-A',
                    'organization_name': 'Org A',
                },
                org_id='ORG-A',
            )

        self.assertEqual(result['transaction']['organization_id'], 'ORG-A')
        self.assertEqual(result['transaction']['customerName'], 'Alex Customer')
        self.assertEqual(result['transaction']['customerId'], customer_record['customer_id'])
        self.assertEqual(result['transaction']['status'], 'Pending')
        self.assertEqual(result['transaction']['status_label'], 'Pending')
        self.assertEqual(customer_record['name'], 'Alex Customer')
        self.assertEqual(customer_record['organization_id'], 'ORG-A')
        self.assertEqual(created['created_by'], 'analyst-a')
        self.assertEqual(created['fraudStatus'], 'Not analyzed')
        self.assertNotIn('riskScore', created)

    def test_create_transaction_updates_existing_sender_customer(self):
        customer_record = {
            'id': 'C101',
            'customer_id': 'C101',
            'organization_id': 'ORG-A',
            'name': 'Previous Name',
            'country': 'USA',
            'accountCount': 2,
            'riskScore': 42,
            'fraudCases': 1,
            'status': 'Monitoring',
        }
        created = {}

        def find_record(collection, id_field, item_id, organization_id=None):
            if collection == 'transactions':
                return None
            if collection == 'accounts':
                return {'customer_id': 'C101'}
            if collection == 'customers':
                return customer_record
            return None

        def capture_customer(collection, id_field, document):
            created.update(document)
            return document

        with patch.object(DataStore, 'get_org_item', side_effect=find_record), patch.object(
            DataStore, 'upsert_org_item', side_effect=capture_customer
        ), patch.object(DataStore, 'create_org_item', return_value={}), patch(
            'app.routers.transactions.log_activity'
        ):
            result = create_transaction(
                valid_payload(customer_name='Updated Customer'),
                current_user={
                    'user_id': 'analyst-a',
                    'name': 'Analyst A',
                    'email': 'analyst-a@example.test',
                    'role': 'ANALYST',
                    'organization_id': 'ORG-A',
                },
                org_id='ORG-A',
            )

        self.assertEqual(result['transaction']['customerId'], 'C101')
        self.assertEqual(result['transaction']['customerName'], 'Updated Customer')
        self.assertEqual(created['name'], 'Updated Customer')
        self.assertEqual(created['riskScore'], 42)
        self.assertEqual(created['accountCount'], 2)

    def test_selected_transaction_status_is_saved(self):
        created = {}

        with patch.object(DataStore, 'get_org_item', return_value=None), patch.object(
            DataStore, 'upsert_org_item'
        ), patch.object(DataStore, 'create_org_item', side_effect=lambda _, __, doc: created.update(doc)), patch(
            'app.routers.transactions.log_activity'
        ):
            result = create_transaction(
                valid_payload(status='Reviewed'),
                current_user={
                    'user_id': 'analyst-a',
                    'name': 'Analyst A',
                    'email': 'analyst-a@example.test',
                    'role': 'ANALYST',
                    'organization_id': 'ORG-A',
                },
                org_id='ORG-A',
            )

        self.assertEqual(result['transaction']['status'], 'Reviewed')
        self.assertEqual(result['transaction']['status_label'], 'Reviewed')
        self.assertEqual(created['status'], 'Reviewed')

    def test_admin_cannot_use_analyst_transaction_route(self):
        with self.assertRaises(HTTPException) as raised:
            create_transaction(
                valid_payload(),
                current_user={
                    'user_id': 'admin',
                    'name': 'Admin',
                    'email': 'admin@example.test',
                    'role': 'ADMIN',
                },
                org_id=None,
            )
        self.assertEqual(raised.exception.status_code, 403)

    def test_transaction_scope_must_match_authenticated_organization(self):
        with self.assertRaises(HTTPException) as raised:
            create_transaction(
                valid_payload(),
                current_user={
                    'user_id': 'analyst-a',
                    'name': 'Analyst A',
                    'email': 'analyst-a@example.test',
                    'role': 'ANALYST',
                    'organization_id': 'ORG-A',
                },
                org_id='ORG-B',
            )
        self.assertEqual(raised.exception.status_code, 403)

    def test_payload_rejects_client_selected_organization(self):
        with self.assertRaises(ValidationError):
            valid_payload(organization_id='ORG-B')

    def test_nonpositive_amount_is_rejected(self):
        with self.assertRaises(ValidationError):
            valid_payload(amount=0)

    def test_blank_customer_name_is_rejected(self):
        with self.assertRaises(ValidationError):
            valid_payload(customer_name='   ')

    def test_unknown_transaction_status_is_rejected(self):
        with self.assertRaises(ValidationError):
            valid_payload(status='Settled')

    def test_customer_filter_is_forwarded_to_transaction_storage(self):
        captured = {}

        def capture(organization_id, **filters):
            captured.update(filters)
            return [], 0

        with patch.object(DataStore, 'list_org_transactions', side_effect=capture):
            list_transactions(
                search='',
                customer_id='C101',
                country='All',
                transaction_type='',
                date_from=None,
                date_to=None,
                min_amount=None,
                max_amount=None,
                sort_by='date',
                sort_order='desc',
                page=1,
                page_size=25,
                current_user={
                    'user_id': 'analyst-a',
                    'name': 'Analyst A',
                    'email': 'analyst-a@example.test',
                    'role': 'ANALYST',
                    'organization_id': 'ORG-A',
                },
                org_id='ORG-A',
            )

        self.assertEqual(captured['customer_id'], 'C101')

    def test_duplicate_transaction_returns_conflict(self):
        with patch.object(DataStore, 'get_org_item', return_value=None), patch.object(
            DataStore, 'upsert_org_item'
        ), patch.object(
            DataStore,
            'create_org_item',
            side_effect=DuplicateOrgRecordError('duplicate'),
        ), patch('app.routers.transactions.log_activity'):
            with self.assertRaises(HTTPException) as raised:
                create_transaction(
                    valid_payload(),
                    current_user={
                        'user_id': 'analyst-a',
                        'name': 'Analyst A',
                        'email': 'analyst-a@example.test',
                        'role': 'ANALYST',
                        'organization_id': 'ORG-A',
                    },
                    org_id='ORG-A',
                )
        self.assertEqual(raised.exception.status_code, 409)


class _InMemoryMySQLCursor:
    def __init__(self, store_rows: dict[tuple[str, str], tuple[str, str]]):
        self._rows = store_rows
        self._result: list[dict] = []

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, sql: str, params=()):
        normalized = ' '.join(sql.split())
        if normalized.startswith('SELECT data_json FROM tenant_records WHERE collection_name = %s AND organization_id = %s AND record_id IN'):
            collection, org_id, *record_ids = params
            found = []
            for rid in record_ids:
                if (collection, rid) in self._rows and self._rows[(collection, rid)][0] == org_id:
                    found.append({'data_json': self._rows[(collection, rid)][1]})
                    break
            self._result = found
        elif normalized.startswith('SELECT data_json FROM tenant_records WHERE collection_name = %s AND record_id = %s AND organization_id = %s'):
            collection, rid, org_id = params
            item = self._rows.get((collection, rid))
            self._result = [{'data_json': item[1]}] if item and item[0] == org_id else []
        elif normalized.startswith('SELECT data_json FROM tenant_records WHERE collection_name = %s AND organization_id = %s'):
            collection, org_id = params
            self._result = [
                {'data_json': val[1]}
                for (c, _rid), val in self._rows.items()
                if c == collection and val[0] == org_id
            ]
        elif normalized.startswith('INSERT INTO tenant_records'):
            collection, rid, org_id, data_json = params
            if (collection, rid) in self._rows and 'ON DUPLICATE KEY UPDATE' not in normalized:
                raise pymysql.err.IntegrityError(1062, 'Duplicate entry')
            self._rows[(collection, rid)] = (org_id, data_json)
            self._result = []
        elif normalized.startswith('UPDATE tenant_records SET data_json = %s'):
            data_json, collection, rid, org_id = params
            if (collection, rid) in self._rows and self._rows[(collection, rid)][0] == org_id:
                self._rows[(collection, rid)] = (org_id, data_json)
            self._result = []

    def fetchone(self):
        return self._result[0] if self._result else None

    def fetchall(self):
        return list(self._result)


class _InMemoryMySQLConnection:
    def __init__(self, store_rows: dict[tuple[str, str], tuple[str, str]]):
        self._rows = store_rows

    def cursor(self):
        return _InMemoryMySQLCursor(self._rows)


class MySQLTenantTransactionTests(unittest.TestCase):
    def setUp(self):
        self.tenant_rows: dict[tuple[str, str], tuple[str, str]] = {}

        @contextmanager
        def fake_mysql_conn():
            yield _InMemoryMySQLConnection(self.tenant_rows)

        self.mysql_conn_patch = patch('app.db.store._get_mysql_conn', side_effect=fake_mysql_conn)
        self.mysql_avail_patch = patch.object(MySQLClient, 'is_available', return_value=True)
        self.mongo_avail_patch = patch.object(MongoDBClient, 'is_available', return_value=False)
        self.mysql_conn_patch.start()
        self.mysql_avail_patch.start()
        self.mongo_avail_patch.start()

    def tearDown(self):
        self.mongo_avail_patch.stop()
        self.mysql_avail_patch.stop()
        self.mysql_conn_patch.stop()

    def test_same_id_is_unique_per_organization_and_reads_are_scoped(self):
        org_a_tx = {'organization_id': 'ORG-A', 'transaction_id': 'TX-SAME', 'amount': 15}
        org_b_tx = {'organization_id': 'ORG-B', 'transaction_id': 'TX-SAME', 'amount': 25}

        DataStore.create_org_item('transactions', 'transaction_id', org_a_tx)
        DataStore.create_org_item('transactions', 'transaction_id', org_b_tx)

        self.assertEqual(
            DataStore.get_org_item('transactions', 'transaction_id', 'TX-SAME', 'ORG-A')['amount'],
            15,
        )
        self.assertEqual(
            DataStore.get_org_item('transactions', 'transaction_id', 'TX-SAME', 'ORG-B')['amount'],
            25,
        )
        rows, total = DataStore.list_org_transactions('ORG-A')
        self.assertEqual(total, 1)
        self.assertEqual(rows[0]['transaction_id'], 'TX-SAME')
        with self.assertRaises(DuplicateOrgRecordError):
            DataStore.create_org_item('transactions', 'transaction_id', org_a_tx)

    def test_alert_read_state_is_persisted_per_analyst_and_organization(self):
        DataStore.create_org_item(
            'alerts',
            'alert_id',
            {'alert_id': 'AL-A', 'organization_id': 'ORG-A', 'read_by': []},
        )
        DataStore.create_org_item(
            'alerts',
            'alert_id',
            {'alert_id': 'AL-B', 'organization_id': 'ORG-B', 'read_by': []},
        )

        DataStore.add_org_alert_read('AL-A', 'ORG-A', 'analyst-a')
        DataStore.add_org_alert_read('AL-A', 'ORG-A', 'analyst-a')

        org_a_alert = DataStore.get_org_item('alerts', 'alert_id', 'AL-A', 'ORG-A')
        org_b_alert = DataStore.get_org_item('alerts', 'alert_id', 'AL-B', 'ORG-B')
        self.assertEqual(org_a_alert['read_by'], ['analyst-a'])
        self.assertEqual(org_b_alert['read_by'], [])

    def test_investigation_claim_uses_conditional_tenant_scoped_update(self):
        DataStore.create_org_item(
            'investigations',
            'investigation_id',
            {
                'investigation_id': 'INV-A',
                'organization_id': 'ORG-A',
                'status': 'Open',
                'assigned_analyst_id': None,
            },
        )

        claimed = DataStore.update_org_item_if_matches(
            'investigations',
            'investigation_id',
            'INV-A',
            'ORG-A',
            {'status': 'Open', 'assigned_analyst_id': None},
            {'status': 'Investigating', 'assigned_analyst_id': 'analyst-a'},
        )
        competing_claim = DataStore.update_org_item_if_matches(
            'investigations',
            'investigation_id',
            'INV-A',
            'ORG-A',
            {'status': 'Open', 'assigned_analyst_id': None},
            {'status': 'Investigating', 'assigned_analyst_id': 'analyst-b'},
        )

        self.assertEqual(claimed['assigned_analyst_id'], 'analyst-a')
        self.assertIsNone(competing_claim)

    def test_filtered_page_is_scoped_and_sorted(self):
        for transaction_id, organization_id, amount, country in (
            ('TX-A1', 'ORG-A', 10, 'US'),
            ('TX-A2', 'ORG-A', 30, 'US'),
            ('TX-B1', 'ORG-B', 100, 'US'),
        ):
            DataStore.create_org_item(
                'transactions',
                'transaction_id',
                {
                    'transaction_id': transaction_id,
                    'organization_id': organization_id,
                    'amount': amount,
                    'country': country,
                    'timestamp': '2026-12-17T10:00:00+00:00',
                    'transaction_type': 'Transfer',
                },
            )

        rows, total = DataStore.list_org_transactions(
            'ORG-A',
            transaction_type='Transfer',
            min_amount=10,
            max_amount=30,
            sort_by='amount',
            page=2,
            page_size=1,
        )
        self.assertEqual(total, 2)
        self.assertEqual(rows[0]['transaction_id'], 'TX-A1')

    def test_customer_filter_only_returns_transactions_for_that_customer(self):
        stored_rows = [
            {
                'data_json': json.dumps({
                    'transaction_id': 'TX-A',
                    'customerId': 'C-A',
                    'amount': 10,
                    'timestamp': '2026-12-17T10:00:00+00:00',
                }),
            },
            {
                'data_json': json.dumps({
                    'transaction_id': 'TX-B',
                    'customerId': 'C-B',
                    'amount': 20,
                    'timestamp': '2026-12-17T11:00:00+00:00',
                }),
            },
        ]

        class FakeCursor:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def execute(self, *_args):
                return None

            def fetchall(self):
                return stored_rows

        class FakeConnection:
            def cursor(self):
                return FakeCursor()

        @contextmanager
        def fake_conn():
            yield FakeConnection()

        with patch.object(DataStore, 'backend_mode', return_value='mysql'), patch(
            'app.db.store._get_mysql_conn',
            side_effect=fake_conn,
        ):
            rows, total = DataStore.list_org_transactions('ORG-A', customer_id='C-A')

        self.assertEqual(total, 1)
        self.assertEqual(rows[0]['transaction_id'], 'TX-A')


if __name__ == '__main__':
    unittest.main()
