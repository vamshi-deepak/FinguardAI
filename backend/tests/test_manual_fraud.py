from __future__ import annotations

import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app.db.store import DataStore
from app.services.analytics_service import is_confirmed_fraud, is_high_risk
from app.services.manual_fraud_service import (
    claim_investigation,
    flag_transaction_for_investigation,
    mark_organization_alerts_read,
    resolve_investigation,
)


ANALYST_A = {
    'user_id': 'analyst-a',
    'name': 'Analyst A',
    'email': 'analyst-a@example.test',
    'role': 'ANALYST',
}
ANALYST_B = {
    'user_id': 'analyst-b',
    'name': 'Analyst B',
    'email': 'analyst-b@example.test',
    'role': 'ANALYST',
}


class ManualFraudWorkflowTests(unittest.TestCase):
    def test_flag_creates_reasoned_investigation_and_organization_alert(self):
        transaction = {
            'transaction_id': 'TX-1',
            'organization_id': 'ORG-A',
            'customerName': 'Customer One',
            'riskScore': None,
            'fraudStatus': 'Not analyzed',
        }
        saved = {}

        def find_record(collection, _id_field, item_id, organization_id=None):
            if collection == 'transactions' and item_id == 'TX-1' and organization_id == 'ORG-A':
                return transaction
            return None

        def save_record(collection, _id_field, document):
            saved[collection] = document
            return document

        with patch.object(DataStore, 'get_org_item', side_effect=find_record), patch.object(
            DataStore, 'list_org_items', return_value=[]
        ), patch.object(DataStore, 'upsert_org_item', side_effect=save_record), patch.object(
            DataStore, 'create_org_item', side_effect=save_record
        ):
            result = flag_transaction_for_investigation(
                'TX-1',
                'ORG-A',
                ANALYST_A,
                'Unrecognized destination account',
            )

        self.assertEqual(result['transaction']['organization_id'], 'ORG-A')
        self.assertEqual(result['transaction']['fraudStatus'], 'High Risk')
        self.assertIsNone(result['transaction'].get('riskScore'))
        self.assertEqual(result['investigation']['status'], 'Open')
        self.assertEqual(result['investigation']['reason'], 'Unrecognized destination account')
        self.assertEqual(result['alert']['status'], 'New')
        self.assertEqual(result['alert']['read_by'], [])
        self.assertEqual(saved['investigations']['organization_id'], 'ORG-A')

    def test_another_analyst_sees_claim_and_must_take_over_before_resolving(self):
        transaction = {
            'transaction_id': 'TX-2',
            'organization_id': 'ORG-A',
            'manualFlagAlertId': 'AL-2',
            'riskScore': 95,
        }
        investigation = {
            'investigation_id': 'INV-2',
            'organization_id': 'ORG-A',
            'transactionId': 'TX-2',
            'status': 'Open',
            'assigned_analyst_id': None,
            'analyst': 'Unassigned',
        }
        alert = {'alert_id': 'AL-2', 'organization_id': 'ORG-A', 'status': 'New'}

        def find_record(collection, _id_field, item_id, organization_id=None):
            records = {'transactions': transaction, 'alerts': alert}
            record = records.get(collection)
            return record if record and item_id in {'TX-2', 'AL-2'} and organization_id == 'ORG-A' else None

        def list_records(collection, organization_id=None, **_kwargs):
            return [investigation] if collection == 'investigations' and organization_id == 'ORG-A' else []

        def compare_update(_collection, _id_field, _item_id, _organization_id, expected, updates):
            if any(investigation.get(key) != value for key, value in expected.items()):
                return None
            investigation.update(updates)
            return investigation

        with patch.object(DataStore, 'get_org_item', side_effect=find_record), patch.object(
            DataStore, 'list_org_items', side_effect=list_records
        ), patch.object(DataStore, 'update_org_item_if_matches', side_effect=compare_update), patch.object(
            DataStore, 'upsert_org_item', return_value={}
        ):
            claimed = claim_investigation('TX-2', 'ORG-A', ANALYST_A, take_over=False)
            self.assertEqual(claimed['status'], 'Investigating')
            self.assertEqual(claimed['analyst'], 'Analyst A')

            with self.assertRaises(HTTPException) as raised:
                claim_investigation('TX-2', 'ORG-A', ANALYST_B, take_over=False)
            self.assertEqual(raised.exception.status_code, 409)

            resolved = resolve_investigation(
                'TX-2',
                'ORG-A',
                ANALYST_A,
                'Not Fraud',
                'Review confirmed the destination account belongs to the customer.',
            )

        self.assertEqual(resolved['transaction']['fraudOutcome'], 'Not Fraud')
        self.assertEqual(resolved['transaction']['fraudStatus'], 'Legitimate')
        self.assertEqual(resolved['transaction']['status'], 'Reviewed')
        self.assertEqual(resolved['investigation']['status'], 'Resolved')
        self.assertFalse(is_high_risk(resolved['transaction']))
        self.assertFalse(is_confirmed_fraud(resolved['transaction']))

    def test_confirmed_fraud_is_classified_separately_from_suspicion(self):
        suspected = {'fraudStatus': 'High Risk'}
        confirmed = {'fraudStatus': 'Fraudulent', 'fraudOutcome': 'Fraud'}

        self.assertTrue(is_high_risk(suspected))
        self.assertFalse(is_confirmed_fraud(suspected))
        self.assertTrue(is_high_risk(confirmed))
        self.assertTrue(is_confirmed_fraud(confirmed))

    def test_only_assigned_analyst_can_resolve_investigation(self):
        investigation = {
            'investigation_id': 'INV-4',
            'organization_id': 'ORG-A',
            'transactionId': 'TX-4',
            'status': 'Investigating',
            'assigned_analyst_id': ANALYST_A['user_id'],
        }

        with patch.object(DataStore, 'list_org_items', return_value=[investigation]):
            with self.assertRaises(HTTPException) as raised:
                resolve_investigation(
                    'TX-4',
                    'ORG-A',
                    ANALYST_B,
                    'Fraud',
                    'Evidence supports fraud.',
                )

        self.assertEqual(raised.exception.status_code, 403)

    def test_marking_alerts_read_only_marks_current_analyst(self):
        alert = {'alert_id': 'AL-3', 'organization_id': 'ORG-A', 'read_by': ['analyst-b']}
        updates = []

        def add_read(alert_id, organization_id, user_id):
            self.assertEqual((alert_id, organization_id, user_id), ('AL-3', 'ORG-A', 'analyst-a'))
            alert['read_by'] = [*alert.get('read_by', []), user_id]
            updates.append(alert)
            return alert

        with patch.object(DataStore, 'list_org_items', return_value=[alert]), patch.object(
            DataStore, 'add_org_alert_read', side_effect=add_read
        ):
            result = mark_organization_alerts_read('ORG-A', 'analyst-a')

        self.assertEqual(result[0]['read_by'], ['analyst-b', 'analyst-a'])
        self.assertEqual(updates[0]['read_by'], ['analyst-b', 'analyst-a'])


if __name__ == '__main__':
    unittest.main()
