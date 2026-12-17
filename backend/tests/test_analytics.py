from __future__ import annotations

import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from app.db.store import DataStore
from app.routers.analyst import get_org_analytics
from app.routers.dashboard import dashboard_summary
from app.services.analytics_service import risk_score


class DashboardAnalyticsTests(unittest.TestCase):
    def test_risk_score_falls_back_to_legacy_field_when_current_field_is_empty(self):
        self.assertEqual(risk_score({'riskScore': None, 'risk_score': 82}), 82)

    def test_dashboard_metrics_and_charts_use_current_org_records(self):
        timestamp = datetime.now(timezone.utc).isoformat()
        transactions = [
            {
                'id': 'TX-LOW',
                'timestamp': timestamp,
                'customerId': 'C-LOW',
                'customerName': 'Customer One',
                'riskScore': None,
                'fraudStatus': 'Not analyzed',
                'status': 'Pending',
                'country': 'Canada',
                'merchantName': 'Merchant One',
            },
            {
                'id': 'TX-HIGH',
                'timestamp': timestamp,
                'customerId': 'C-HIGH',
                'customerName': 'Customer Two',
                'riskScore': 91,
                'fraudStatus': 'High Risk',
                'status': 'Flagged',
                'country': 'USA',
                'merchantName': 'Merchant Two',
            },
        ]
        records = {
            'transactions': transactions,
            'customers': [{'riskScore': None}, {'riskScore': 82}],
            'investigations': [
                {'id': 'INV-OPEN', 'status': 'Open', 'timestamp': timestamp},
                {'id': 'INV-CLOSED', 'status': 'Closed', 'timestamp': timestamp},
            ],
            'alerts': [{'id': 'AL-1', 'transactionId': 'TX-HIGH', 'timestamp': timestamp}],
        }

        with patch.object(DataStore, 'list_org_items', side_effect=lambda collection, *_args, **_kwargs: records[collection]):
            result = dashboard_summary(
                current_user={'organization_name': 'Org A'},
                org_id='ORG-A',
            )

        self.assertEqual(result['summary']['total_transactions'], 2)
        self.assertEqual(result['summary']['high_risk_transactions'], 1)
        self.assertEqual(result['summary']['confirmed_fraud_transactions'], 0)
        self.assertEqual(result['summary']['flagged_transactions'], 1)
        self.assertEqual(result['summary']['high_risk_customers'], 1)
        self.assertEqual(result['summary']['active_cases'], 1)
        self.assertEqual(result['summary']['analyzed_transactions'], 1)
        self.assertEqual(result['risk_distribution'][-1], {'name': 'Not analyzed', 'value': 1})
        self.assertEqual(result['fraud_by_country'], [])
        self.assertEqual(result['recent_alerts'][0]['riskScore'], 91)
        self.assertEqual(sum(point['transactions'] for point in result['transaction_trend']), 2)

    def test_analytics_endpoint_returns_monthly_transaction_counts(self):
        timestamp = datetime.now(timezone.utc).isoformat()
        transactions = [
            {'id': 'TX-A', 'timestamp': timestamp, 'riskScore': 60, 'fraudStatus': 'Review'},
            {'id': 'TX-B', 'timestamp': timestamp, 'riskScore': None, 'fraudStatus': 'Not analyzed'},
        ]

        with patch.object(DataStore, 'list_org_items', return_value=transactions):
            result = get_org_analytics(org_id='ORG-A')

        self.assertEqual(result['transaction_count'], 2)
        self.assertEqual(result['analyzed_count'], 1)
        self.assertEqual(result['high_risk_count'], 0)
        self.assertEqual(result['confirmed_fraud_count'], 0)
        self.assertEqual(sum(point['transactions'] for point in result['transaction_trend']), 2)
        self.assertEqual(sum(point['value'] for point in result['risk_distribution']), 2)
        self.assertEqual(result['fraud_by_country'], [])

    def test_confirmed_fraud_and_not_fraud_outcomes_override_model_risk_in_metrics(self):
        timestamp = datetime.now(timezone.utc).isoformat()
        transactions = [
            {
                'id': 'TX-FRAUD',
                'transaction_id': 'TX-FRAUD',
                'timestamp': timestamp,
                'riskScore': None,
                'fraudStatus': 'Fraudulent',
                'fraudOutcome': 'Fraud',
                'country': 'India',
                'merchantName': 'Merchant Fraud',
            },
            {
                'id': 'TX-CLEARED',
                'timestamp': timestamp,
                'riskScore': 95,
                'fraudStatus': 'Legitimate',
                'fraudOutcome': 'Not Fraud',
                'country': 'USA',
                'merchantName': 'Merchant Cleared',
            },
        ]
        records = {
            'transactions': transactions,
            'customers': [],
            'investigations': [],
            'alerts': [],
        }

        with patch.object(DataStore, 'list_org_items', side_effect=lambda collection, *_args, **_kwargs: records[collection]):
            dashboard = dashboard_summary(
                current_user={'organization_name': 'Org A'},
                org_id='ORG-A',
            )
        with patch.object(DataStore, 'list_org_items', return_value=transactions):
            analytics = get_org_analytics(org_id='ORG-A')

        self.assertEqual(dashboard['summary']['high_risk_transactions'], 1)
        self.assertEqual(dashboard['summary']['confirmed_fraud_transactions'], 1)
        self.assertEqual(dashboard['fraud_by_country'], [{'country': 'India', 'fraud': 1}])
        self.assertEqual(analytics['confirmed_fraud_count'], 1)
        self.assertEqual(analytics['high_risk_count'], 1)
        self.assertEqual(sum(point['confirmed_fraud'] for point in analytics['transaction_trend']), 1)


if __name__ == '__main__':
    unittest.main()
