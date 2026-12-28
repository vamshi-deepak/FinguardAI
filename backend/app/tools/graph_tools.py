from __future__ import annotations

import os
from typing import Any

from app.db.neo4j import Neo4jClient


def _neo4j_session():
    return Neo4jClient.session()


def analyze_graph_relationships(account_id: str) -> dict[str, Any]:
    """Query Neo4j to detect shared devices, cards, merchants and suspicious related accounts."""
    try:
        with _neo4j_session() as session:
            result = session.run(
                """
                MATCH (a:Account {account_id: $account_id})
                OPTIONAL MATCH (a)-[:USES_DEVICE]->(d:Device)<-[:USES_DEVICE]-(other:Account)
                OPTIONAL MATCH (a)-[:OWNS_CARD]->(c:Card)<-[:OWNS_CARD]-(otherCard:Account)
                OPTIONAL MATCH (a)-[:MADE]->(t:Transaction)-[:AT_MERCHANT]->(m:Merchant)
                OPTIONAL MATCH (a)-[:ASSOCIATED_WITH]->(ra:Account)
                RETURN {
                    shared_device_count: count(DISTINCT d),
                    shared_card_count: count(DISTINCT c),
                    associated_accounts: collect(DISTINCT ra.account_id),
                    recent_merchants: collect(DISTINCT m.merchant_id),
                    device_accounts: collect(DISTINCT other.account_id),
                    card_accounts: collect(DISTINCT otherCard.account_id)
                } AS summary
                """,
                account_id=account_id,
            )
            row = result.single()
            if row is None:
                return {'status': 'success', 'data': {'shared_device_count': 0, 'shared_card_count': 0, 'associated_accounts': [], 'recent_merchants': [], 'device_accounts': [], 'card_accounts': [], 'suspicious_related_account_count': 0}}
            summary = row['summary']
            suspicious_count = len(summary.get('associated_accounts', [])) + len(summary.get('device_accounts', [])) + len(summary.get('card_accounts', []))
            return {
                'status': 'success',
                'data': {
                    'shared_device_count': summary.get('shared_device_count', 0) or 0,
                    'shared_card_count': summary.get('shared_card_count', 0) or 0,
                    'associated_accounts': summary.get('associated_accounts', []) or [],
                    'recent_merchants': summary.get('recent_merchants', []) or [],
                    'device_accounts': summary.get('device_accounts', []) or [],
                    'card_accounts': summary.get('card_accounts', []) or [],
                    'suspicious_related_account_count': suspicious_count,
                },
            }
    except Exception as exc:  # pragma: no cover
        return {'status': 'error', 'message': f'Graph analysis failed: {exc}'}


def get_transaction_relationships(transaction_id: str) -> dict[str, Any]:
    """Get a transaction's direct graph relationships from Neo4j."""
    try:
        with _neo4j_session() as session:
            result = session.run(
                """
                MATCH (t:Transaction {transaction_id: $transaction_id})
                OPTIONAL MATCH (t)-[:USED_CARD]->(c:Card)
                OPTIONAL MATCH (t)-[:USED_DEVICE]->(d:Device)
                OPTIONAL MATCH (t)-[:AT_MERCHANT]->(m:Merchant)
                OPTIONAL MATCH (t)-[:FROM_LOCATION]->(l:Location)
                OPTIONAL MATCH (t)<-[:MADE]-(a:Account)
                RETURN {
                    transaction_id: t.transaction_id,
                    account_id: a.account_id,
                    card_id: c.card_id,
                    device_id: d.device_id,
                    merchant_id: m.merchant_id,
                    location: l.location_name
                } AS node_summary
                """,
                transaction_id=transaction_id,
            )
            row = result.single()
            if row is None:
                return {'status': 'error', 'message': 'No graph node found for the transaction.'}
            return {'status': 'success', 'data': row['node_summary']}
    except Exception as exc:  # pragma: no cover
        return {'status': 'error', 'message': f'Failed to extract graph relationships: {exc}'}


def get_previous_transactions_for_account(account_id: str, limit: int = 20) -> dict[str, Any]:
    try:
        with _neo4j_session() as session:
            result = session.run(
                """
                MATCH (a:Account {account_id: $account_id})-[:MADE]->(t:Transaction)
                RETURN t.transaction_id AS transaction_id, t.amount AS amount, t.timestamp AS timestamp
                ORDER BY t.timestamp DESC
                LIMIT $limit
                """,
                account_id=account_id,
                limit=limit,
            )
            return {'status': 'success', 'data': [dict(record) for record in result]}
    except Exception as exc:
        return {'status': 'error', 'message': f'Query failed: {exc}'}


def get_recent_transactions_for_account(account_id: str, hours: int = 24, limit: int = 20) -> dict[str, Any]:
    try:
        with _neo4j_session() as session:
            result = session.run(
                """
                MATCH (a:Account {account_id: $account_id})-[:MADE]->(t:Transaction)
                WHERE t.timestamp >= datetime() - duration({hours: $hours})
                RETURN t.transaction_id AS transaction_id, t.amount AS amount, t.timestamp AS timestamp
                ORDER BY t.timestamp DESC
                LIMIT $limit
                """,
                account_id=account_id,
                hours=hours,
                limit=limit,
            )
            return {'status': 'success', 'data': [dict(record) for record in result]}
    except Exception as exc:
        return {'status': 'error', 'message': f'Query failed: {exc}'}


def get_historical_average_transaction_amount(account_id: str) -> dict[str, Any]:
    try:
        with _neo4j_session() as session:
            result = session.run(
                """
                MATCH (a:Account {account_id: $account_id})-[:MADE]->(t:Transaction)
                RETURN avg(toFloat(t.amount)) AS average_amount, count(t) AS transaction_count
                """,
                account_id=account_id,
            )
            row = result.single()
            return {'status': 'success', 'data': {'average_amount': row['average_amount'], 'transaction_count': row['transaction_count']} if row else {'average_amount': 0, 'transaction_count': 0}}
    except Exception as exc:
        return {'status': 'error', 'message': f'Query failed: {exc}'}


def get_transaction_count_for_period(account_id: str, start_time: str, end_time: str) -> dict[str, Any]:
    try:
        with _neo4j_session() as session:
            result = session.run(
                """
                MATCH (a:Account {account_id: $account_id})-[:MADE]->(t:Transaction)
                WHERE datetime(t.timestamp) >= datetime($start_time) AND datetime(t.timestamp) <= datetime($end_time)
                RETURN count(t) AS count
                """,
                account_id=account_id,
                start_time=start_time,
                end_time=end_time,
            )
            row = result.single()
            return {'status': 'success', 'data': {'count': row['count'] if row else 0}}
    except Exception as exc:
        return {'status': 'error', 'message': f'Query failed: {exc}'}


def get_accounts_using_same_device(device_id: str) -> dict[str, Any]:
    try:
        with _neo4j_session() as session:
            result = session.run(
                """
                MATCH (a:Account)-[:USES_DEVICE]->(d:Device {device_id: $device_id})
                RETURN DISTINCT a.account_id AS account_id
                """,
                device_id=device_id,
            )
            return {'status': 'success', 'data': [record['account_id'] for record in result]}
    except Exception as exc:
        return {'status': 'error', 'message': f'Query failed: {exc}'}


def get_accounts_using_same_card(card_id: str) -> dict[str, Any]:
    try:
        with _neo4j_session() as session:
            result = session.run(
                """
                MATCH (a:Account)-[:OWNS_CARD]->(c:Card {card_id: $card_id})
                RETURN DISTINCT a.account_id AS account_id
                """,
                card_id=card_id,
            )
            return {'status': 'success', 'data': [record['account_id'] for record in result]}
    except Exception as exc:
        return {'status': 'error', 'message': f'Query failed: {exc}'}


def get_previous_transactions_for_merchant(merchant_id: str, limit: int = 20) -> dict[str, Any]:
    try:
        with _neo4j_session() as session:
            result = session.run(
                """
                MATCH (t:Transaction)-[:AT_MERCHANT]->(m:Merchant {merchant_id: $merchant_id})
                RETURN t.transaction_id AS transaction_id, t.account_id AS account_id, t.amount AS amount
                ORDER BY t.timestamp DESC
                LIMIT $limit
                """,
                merchant_id=merchant_id,
                limit=limit,
            )
            return {'status': 'success', 'data': [dict(record) for record in result]}
    except Exception as exc:
        return {'status': 'error', 'message': f'Query failed: {exc}'}


def get_previous_transactions_for_location(location_name: str, limit: int = 20) -> dict[str, Any]:
    try:
        with _neo4j_session() as session:
            result = session.run(
                """
                MATCH (t:Transaction)-[:FROM_LOCATION]->(l:Location {location_name: $location_name})
                RETURN t.transaction_id AS transaction_id, t.account_id AS account_id, t.amount AS amount
                ORDER BY t.timestamp DESC
                LIMIT $limit
                """,
                location_name=location_name,
                limit=limit,
            )
            return {'status': 'success', 'data': [dict(record) for record in result]}
    except Exception as exc:
        return {'status': 'error', 'message': f'Query failed: {exc}'}


def get_related_accounts(account_id: str, max_depth: int = 2) -> dict[str, Any]:
    try:
        with _neo4j_session() as session:
            result = session.run(
                f"""
                MATCH path = (a:Account {{account_id: $account_id}})-[:ASSOCIATED_WITH*1..{max_depth}]->(related:Account)
                RETURN DISTINCT related.account_id AS account_id
                """,
                account_id=account_id,
            )
            return {'status': 'success', 'data': [record['account_id'] for record in result]}
    except Exception as exc:
        return {'status': 'error', 'message': f'Query failed: {exc}'}


def get_flagged_transactions_for_account(account_id: str) -> dict[str, Any]:
    try:
        with _neo4j_session() as session:
            result = session.run(
                """
                MATCH (a:Account {account_id: $account_id})-[:MADE]->(t:Transaction)
                WHERE t.is_flagged = true
                RETURN t.transaction_id AS transaction_id, t.amount AS amount
                """,
                account_id=account_id,
            )
            return {'status': 'success', 'data': [dict(record) for record in result]}
    except Exception as exc:
        return {'status': 'error', 'message': f'Query failed: {exc}'}


def get_suspicious_graph_relationships(account_id: str) -> dict[str, Any]:
    try:
        with _neo4j_session() as session:
            result = session.run(
                """
                MATCH (a:Account {account_id: $account_id})
                OPTIONAL MATCH (a)-[:USES_DEVICE]->(d:Device)<-[:USES_DEVICE]-(shared_device_account:Account)
                OPTIONAL MATCH (a)-[:OWNS_CARD]->(c:Card)<-[:OWNS_CARD]-(shared_card_account:Account)
                OPTIONAL MATCH (a)-[:ASSOCIATED_WITH]->(related:Account)
                RETURN {
                    shared_device_accounts: collect(DISTINCT shared_device_account.account_id),
                    shared_card_accounts: collect(DISTINCT shared_card_account.account_id),
                    related_accounts: collect(DISTINCT related.account_id)
                } AS suspicious_summary
                """,
                account_id=account_id,
            )
            row = result.single()
            return {'status': 'success', 'data': row['suspicious_summary'] if row else {'shared_device_accounts': [], 'shared_card_accounts': [], 'related_accounts': []}}
    except Exception as exc:
        return {'status': 'error', 'message': f'Query failed: {exc}'}
