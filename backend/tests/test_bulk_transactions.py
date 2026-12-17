from __future__ import annotations

import asyncio
import csv
import io
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

from app.db.store import DataStore
from app.routers.transactions import (
    _parse_bulk_csv,
    process_bulk_csv,
    retry_bulk_transaction_analysis,
    upload_bulk_transactions,
)


CSV_HEADERS = [
    'transaction_id',
    'amount',
    'currency',
    'transaction_type',
    'sender_account_id',
    'receiver_account_id',
    'customer_name',
    'transaction_datetime',
    'location',
    'status',
]
ANALYST = {
    'user_id': 'analyst-a',
    'name': 'Analyst A',
    'email': 'analyst-a@example.test',
    'role': 'ANALYST',
    'organization_id': 'ORG-A',
    'organization_name': 'Org A',
}


def csv_content(*rows: list[str], bom: bool = False) -> bytes:
    output = io.StringIO(newline='')
    writer = csv.writer(output)
    writer.writerow(CSV_HEADERS)
    writer.writerows(rows)
    content = output.getvalue().encode('utf-8')
    return (b'\xef\xbb\xbf' + content) if bom else content


def request_with_body(body: bytes, content_type: str = 'text/csv') -> Request:
    scope = {
        'type': 'http',
        'method': 'POST',
        'path': '/api/transactions/bulk',
        'headers': [(b'content-type', content_type.encode('ascii'))],
    }

    async def receive():
        return {'type': 'http.request', 'body': body, 'more_body': False}

    return Request(scope, receive)


class BulkTransactionTests(unittest.TestCase):
    def setUp(self):
        self.transactions: dict[str, dict] = {}
        self.batches: dict[str, dict] = {}

        def find_record(collection, id_field, item_id, organization_id=None):
            records = self.transactions if collection == 'transactions' else self.batches
            return next((
                record for record in records.values()
                if record.get(id_field) == item_id
                and (organization_id is None or record.get('organization_id') == organization_id)
            ), None)

        def create_record(collection, id_field, document):
            records = self.transactions if collection == 'transactions' else self.batches
            if any(
                record.get(id_field) == document[id_field]
                and record.get('organization_id') == document.get('organization_id')
                for record in records.values()
            ):
                from app.db.store import DuplicateOrgRecordError

                raise DuplicateOrgRecordError('duplicate')
            key = document[id_field]
            if key in records:
                key = f"{document.get('organization_id')}:{key}"
            records[key] = dict(document)
            return document

        def upsert_record(collection, id_field, document):
            records = self.transactions if collection == 'transactions' else self.batches
            existing_key = next((
                key for key, record in records.items()
                if record.get(id_field) == document[id_field]
                and record.get('organization_id') == document.get('organization_id')
            ), document[id_field])
            records[existing_key] = dict(document)
            return document

        def list_records(collection, organization_id=None, extra_filter=None, limit=500):
            return [
                dict(item)
                for item in self.transactions.values()
                if item.get('organization_id') == organization_id
            ][:limit]

        self.patches = [
            patch.object(DataStore, 'get_org_item', side_effect=find_record),
            patch.object(DataStore, 'create_org_item', side_effect=create_record),
            patch.object(DataStore, 'upsert_org_item', side_effect=upsert_record),
            patch.object(DataStore, 'list_org_items', side_effect=list_records),
            patch('app.routers.transactions.save_transaction_customer', return_value='CUS-1'),
            patch('app.routers.transactions.log_activity'),
        ]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in reversed(self.patches):
            item.stop()

    def test_imports_valid_rows_and_reports_invalid_and_duplicate_rows(self):
        result = process_bulk_csv(
            csv_content(
                ['TX-1', '120', 'USD', 'Transfer', 'A-1', 'A-2', 'Alex Customer', '2026-12-17T10:00:00Z', 'New York', 'Reviewed'],
                ['TX-1', '150', 'USD', 'Transfer', 'A-1', 'A-3', 'Alex Customer', '2026-12-17T11:00:00Z', 'New York', 'Pending'],
                ['TX-2', '-1', 'USD', 'Purchase', 'A-1', 'A-4', 'Alex Customer', '2026-12-17T12:00:00Z', 'New York', 'Pending'],
                bom=True,
            ),
            ANALYST,
            'ORG-A',
        )

        self.assertEqual(result['imported_count'], 1)
        self.assertEqual(result['duplicate_count'], 1)
        self.assertEqual(result['invalid_count'], 1)
        self.assertEqual([row['row_number'] for row in result['results']], [2, 3, 4])
        transaction = self.transactions['TX-1']
        self.assertEqual(transaction['organization_id'], 'ORG-A')
        self.assertEqual(transaction['customerName'], 'Alex Customer')
        self.assertEqual(transaction['status'], 'Reviewed')
        self.assertEqual(transaction['analysisEngine'], 'RuleEngine (rules-only)')
        self.assertIn('riskScore', transaction)
        self.assertNotIn('fraudProbability', transaction)

    def test_imported_existing_transaction_is_duplicate_and_scoped(self):
        self.transactions['TX-EXISTING'] = {
            'transaction_id': 'TX-EXISTING',
            'organization_id': 'ORG-A',
        }
        content = csv_content(
            ['TX-EXISTING', '50', 'USD', 'Transfer', 'A-1', 'A-2', 'Alex Customer', '2026-12-17T10:00:00Z', 'New York', 'Pending'],
        )

        result = process_bulk_csv(content, ANALYST, 'ORG-A')

        self.assertEqual(result['duplicate_count'], 1)
        self.assertEqual(result['imported_count'], 0)
        self.assertEqual(len(self.transactions), 1)

    def test_same_transaction_id_can_be_imported_for_another_organization(self):
        self.transactions['TX-SHARED'] = {
            'transaction_id': 'TX-SHARED',
            'organization_id': 'ORG-A',
        }
        content = csv_content(
            ['TX-SHARED', '50', 'USD', 'Transfer', 'A-1', 'A-2', 'Alex Customer', '2026-12-17T10:00:00Z', 'New York', 'Pending'],
        )

        result = process_bulk_csv(content, ANALYST, 'ORG-B')

        self.assertEqual(result['imported_count'], 1)
        transaction = next(item for item in self.transactions.values() if item['organization_id'] == 'ORG-B')
        self.assertEqual(transaction['transaction_id'], 'TX-SHARED')

    def test_analysis_failure_imports_without_fabricated_score_and_can_retry(self):
        content = csv_content(
            ['TX-RETRY', '50', 'USD', 'Transfer', 'A-1', 'A-2', 'Alex Customer', '2026-12-17T10:00:00Z', 'New York', 'Pending'],
        )
        with patch('app.routers.transactions.RuleEngine.evaluate', side_effect=RuntimeError('unavailable')):
            result = process_bulk_csv(content, ANALYST, 'ORG-A')

        self.assertEqual(result['analysis_unavailable_count'], 1)
        transaction = self.transactions['TX-RETRY']
        self.assertNotIn('riskScore', transaction)
        self.assertEqual(transaction['fraudStatus'], 'Not analyzed')

        with patch(
            'app.routers.transactions.RuleEngine.evaluate',
            return_value={'rule_score': 25, 'severity': 'LOW', 'triggered_rules': [], 'evidence': []},
        ):
            retried = retry_bulk_transaction_analysis(result['batch_id'], ANALYST, 'ORG-A')

        self.assertEqual(retried['retried_count'], 1)
        self.assertEqual(retried['analysis_completed_count'], 1)
        self.assertEqual(self.transactions['TX-RETRY']['riskScore'], 25)

    def test_csv_rejects_client_supplied_organization_column(self):
        content = (
            ','.join([*CSV_HEADERS, 'organization_id']) + '\n'
        ).encode('utf-8')
        with self.assertRaises(HTTPException) as raised:
            _parse_bulk_csv(content)
        self.assertEqual(raised.exception.status_code, 400)
        self.assertIn('Unsupported columns', raised.exception.detail)

    def test_csv_limits_row_count_and_file_size(self):
        row = ['TX', '1', 'USD', 'Transfer', 'A-1', 'A-2', 'Alex Customer', '2026-12-17T10:00:00Z', 'New York', 'Pending']
        too_many_rows = csv_content(*[row for _ in range(501)])
        with self.assertRaises(HTTPException) as raised_rows:
            _parse_bulk_csv(too_many_rows)
        self.assertEqual(raised_rows.exception.status_code, 413)

        with self.assertRaises(HTTPException) as raised_size:
            _parse_bulk_csv(b'x' * (2 * 1024 * 1024 + 1))
        self.assertEqual(raised_size.exception.status_code, 413)

    def test_upload_endpoint_rejects_non_analysts_and_non_csv_content(self):
        with self.assertRaises(HTTPException) as raised_role:
            asyncio.run(upload_bulk_transactions(request_with_body(b''), {**ANALYST, 'role': 'ADMIN'}, None))
        self.assertEqual(raised_role.exception.status_code, 403)

        with self.assertRaises(HTTPException) as raised_type:
            asyncio.run(upload_bulk_transactions(request_with_body(b'not csv', 'application/json'), ANALYST, 'ORG-A'))
        self.assertEqual(raised_type.exception.status_code, 415)

    def test_upload_endpoint_uses_authenticated_organization_scope(self):
        content = csv_content(
            ['TX-SCOPED', '50', 'USD', 'Transfer', 'A-1', 'A-2', 'Alex Customer', '2026-12-17T10:00:00Z', 'New York', 'Pending'],
        )

        result = asyncio.run(upload_bulk_transactions(request_with_body(content), ANALYST, 'ORG-A'))

        self.assertEqual(result['imported_count'], 1)
        self.assertEqual(self.transactions['TX-SCOPED']['organization_id'], 'ORG-A')


if __name__ == '__main__':
    unittest.main()
