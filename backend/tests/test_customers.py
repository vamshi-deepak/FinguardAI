from __future__ import annotations

import asyncio
import csv
import io
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError
from starlette.requests import Request

from app.db.store import DataStore
from app.routers.analyst import (
    CustomerCreatePayload,
    _parse_customer_csv,
    create_customer,
    upload_bulk_customers,
)


class CustomerCreateRouteTests(unittest.TestCase):
    def setUp(self):
        self.payload = CustomerCreatePayload(
            name='Taylor Customer',
            account_number='ACCT-NEW-1',
            country='Canada',
        )
        self.analyst = {
            'user_id': 'analyst-a',
            'name': 'Analyst A',
            'email': 'analyst-a@example.test',
            'role': 'ANALYST',
            'organization_id': 'ORG-A',
        }

    def test_create_customer_saves_org_scoped_customer_and_account(self):
        created_records = {}

        def capture(collection, id_field, document):
            created_records[collection] = document
            return document

        with patch.object(DataStore, 'get_org_item', return_value=None), patch.object(
            DataStore, 'create_org_item', side_effect=capture
        ), patch('app.routers.analyst.log_activity'):
            result = create_customer(self.payload, current_user=self.analyst, org_id='ORG-A')

        customer = created_records['customers']
        account = created_records['accounts']
        self.assertEqual(result['customer']['name'], 'Taylor Customer')
        self.assertEqual(customer['organization_id'], 'ORG-A')
        self.assertEqual(customer['accountNumber'], 'ACCT-NEW-1')
        self.assertIsNone(customer['riskScore'])
        self.assertEqual(account['customer_id'], customer['customer_id'])
        self.assertEqual(account['organization_id'], 'ORG-A')

    def test_duplicate_account_number_is_rejected(self):
        with patch.object(DataStore, 'get_org_item', return_value={'account_id': 'ACCT-NEW-1'}):
            with self.assertRaises(HTTPException) as raised:
                create_customer(self.payload, current_user=self.analyst, org_id='ORG-A')
        self.assertEqual(raised.exception.status_code, 409)

    def test_admin_cannot_create_organization_customer(self):
        admin = {**self.analyst, 'role': 'ADMIN'}
        with self.assertRaises(HTTPException) as raised:
            create_customer(self.payload, current_user=admin, org_id=None)
        self.assertEqual(raised.exception.status_code, 403)

    def test_customer_creation_rejects_mismatched_authenticated_organization(self):
        with self.assertRaises(HTTPException) as raised:
            create_customer(self.payload, current_user=self.analyst, org_id='ORG-B')
        self.assertEqual(raised.exception.status_code, 403)

    def test_blank_customer_fields_are_rejected(self):
        with self.assertRaises(ValidationError):
            CustomerCreatePayload(name='  ', account_number='ACCT-NEW-1', country='Canada')

    def test_customer_csv_rejects_client_supplied_organization(self):
        with self.assertRaises(HTTPException) as raised:
            _parse_customer_csv(b'name,account_number,country,organization_id\nCustomer,ACCT-1,Canada,ORG-B\n')
        self.assertEqual(raised.exception.status_code, 400)
        self.assertIn('Unsupported columns', raised.exception.detail)

    def test_bulk_customer_import_reports_row_results_and_uses_analyst_organization(self):
        output = io.StringIO(newline='')
        writer = csv.writer(output)
        writer.writerow(['name', 'account_number', 'country'])
        writer.writerow(['Taylor Customer', 'ACCT-1', 'Canada'])
        writer.writerow(['', 'ACCT-2', 'USA'])
        writer.writerow(['Duplicate Customer', 'ACCT-1', 'USA'])
        body = output.getvalue().encode('utf-8')
        scope = {
            'type': 'http',
            'method': 'POST',
            'path': '/api/customers/bulk',
            'headers': [(b'content-type', b'text/csv')],
        }

        async def receive():
            return {'type': 'http.request', 'body': body, 'more_body': False}

        request = Request(scope, receive)
        created_records = []

        def capture(collection, _id_field, document):
            created_records.append((collection, document))
            return document

        with patch.object(DataStore, 'get_org_item', return_value=None), patch.object(
            DataStore, 'create_org_item', side_effect=capture
        ), patch('app.routers.analyst.log_activity'):
            result = asyncio.run(upload_bulk_customers(request, self.analyst, 'ORG-A'))

        self.assertEqual(result['imported_count'], 1)
        self.assertEqual(result['invalid_count'], 1)
        self.assertEqual(result['duplicate_count'], 1)
        self.assertEqual([row['row_number'] for row in result['results']], [2, 3, 4])
        self.assertEqual(len(created_records), 2)
        self.assertTrue(all(record['organization_id'] == 'ORG-A' for _, record in created_records))


if __name__ == '__main__':
    unittest.main()
