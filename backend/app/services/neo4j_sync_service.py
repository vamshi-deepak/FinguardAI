from __future__ import annotations

from typing import Any

from app.db.neo4j import Neo4jClient
from app.db.store import DataStore


def _node_key(organization_id: str, entity_type: str, entity_id: str) -> str:
    return f'{organization_id}:{entity_type}:{entity_id}'


def _run_neo4j_write(query: str, **params: Any) -> bool:
    if not Neo4jClient.is_available():
        return False
    try:
        Neo4jClient.ensure_constraints()
        with Neo4jClient.session() as session:
            session.run(query, **params)
        return True
    except Exception:
        return False


class Neo4jSyncService:
    """Synchronizes MySQL + MongoDB entities into Neo4j and retrieves org-isolated graph data."""

    @classmethod
    def sync_organization(cls, org: dict[str, Any]) -> bool:
        org_id = str(org.get('organization_id') or '')
        if not org_id:
            return False
        return _run_neo4j_write(
            """
            MERGE (o:Organization {organization_id: $organization_id})
            SET o.organization_name = $organization_name,
                o.status = $status
            """,
            organization_id=org_id,
            organization_name=org.get('organization_name', org_id),
            status=org.get('status', 'APPROVED'),
        )

    @classmethod
    def sync_user(cls, user: dict[str, Any]) -> bool:
        user_id = str(user.get('user_id') or '')
        if not user_id:
            return False
        org_id = str(user.get('organization_id') or 'GLOBAL')
        return _run_neo4j_write(
            """
            MERGE (u:User {user_id: $user_id})
            SET u.name = $name,
                u.email = $email,
                u.role = $role,
                u.organization_id = $organization_id,
                u.status = $status
            WITH u
            MATCH (o:Organization {organization_id: $organization_id})
            MERGE (o)-[:HAS_USER]->(u)
            """,
            user_id=user_id,
            name=user.get('name', ''),
            email=user.get('email', ''),
            role=user.get('role', 'ANALYST'),
            organization_id=org_id,
            status=user.get('status', 'ACTIVE'),
        )

    @classmethod
    def sync_customer(cls, customer: dict[str, Any]) -> bool:
        org_id = str(customer.get('organization_id') or '')
        customer_id = str(customer.get('customer_id') or customer.get('id') or '')
        if not org_id or not customer_id:
            return False
        return _run_neo4j_write(
            """
            MERGE (o:Organization {organization_id: $organization_id})
            MERGE (c:Customer {node_key: $node_key})
            SET c.entity_id = $customer_id,
                c.customer_id = $customer_id,
                c.organization_id = $organization_id,
                c.name = $name,
                c.country = $country,
                c.status = $status,
                c.risk_score = $risk_score,
                c.fraud_cases = $fraud_cases
            MERGE (o)-[:HAS_CUSTOMER]->(c)
            """,
            organization_id=org_id,
            node_key=_node_key(org_id, 'Customer', customer_id),
            customer_id=customer_id,
            name=customer.get('name', customer_id),
            country=customer.get('country', ''),
            status=customer.get('status', 'Active'),
            risk_score=float(customer['riskScore']) if customer.get('riskScore') is not None else 0.0,
            fraud_cases=int(customer.get('fraudCases') or 0),
        )

    @classmethod
    def sync_account(cls, account: dict[str, Any]) -> bool:
        org_id = str(account.get('organization_id') or '')
        account_id = str(account.get('account_id') or '')
        if not org_id or not account_id:
            return False

        device_id = str(account.get('device_id') or '').strip()
        card_id = str(account.get('card_id') or '').strip()
        customer_id = str(account.get('customer_id') or '').strip()

        ok = _run_neo4j_write(
            """
            MERGE (a:Account {node_key: $node_key})
            SET a.entity_id = $account_id,
                a.account_id = $account_id,
                a.organization_id = $organization_id,
                a.customer_id = $customer_id,
                a.customer_name = $customer_name,
                a.status = $status,
                a.risk_score = $risk_score
            WITH a
            FOREACH (_ IN CASE WHEN $customer_id <> '' THEN [1] ELSE [] END |
                MERGE (c:Customer {node_key: $customer_key})
                SET c.entity_id = $customer_id,
                    c.customer_id = $customer_id,
                    c.organization_id = $organization_id,
                    c.name = COALESCE(c.name, $customer_name)
                MERGE (c)-[:OWNS_ACCOUNT]->(a)
            )
            FOREACH (_ IN CASE WHEN $device_id <> '' THEN [1] ELSE [] END |
                MERGE (d:Device {node_key: $device_key})
                SET d.entity_id = $device_id,
                    d.device_id = $device_id,
                    d.organization_id = $organization_id
                MERGE (a)-[:USES_DEVICE]->(d)
            )
            FOREACH (_ IN CASE WHEN $card_id <> '' THEN [1] ELSE [] END |
                MERGE (card:Card {node_key: $card_key})
                SET card.entity_id = $card_id,
                    card.card_id = $card_id,
                    card.organization_id = $organization_id
                MERGE (a)-[:OWNS_CARD]->(card)
            )
            """,
            organization_id=org_id,
            node_key=_node_key(org_id, 'Account', account_id),
            account_id=account_id,
            customer_id=customer_id,
            customer_key=_node_key(org_id, 'Customer', customer_id) if customer_id else '',
            customer_name=account.get('customer_name', ''),
            status=account.get('status', 'ACTIVE'),
            risk_score=float(account['risk_score']) if account.get('risk_score') is not None else 0.0,
            device_id=device_id,
            device_key=_node_key(org_id, 'Device', device_id) if device_id else '',
            card_id=card_id,
            card_key=_node_key(org_id, 'Card', card_id) if card_id else '',
        )
        return ok

    @classmethod
    def sync_transaction(cls, tx: dict[str, Any]) -> bool:
        org_id = str(tx.get('organization_id') or '')
        tx_id = str(tx.get('transaction_id') or tx.get('id') or '')
        if not org_id or not tx_id:
            return False

        sender_acct = str(tx.get('sender_account_id') or tx.get('accountId') or tx.get('account_id') or '').strip()
        receiver_acct = str(tx.get('receiver_account_id') or '').strip()
        customer_id = str(tx.get('customerId') or tx.get('customer_id') or '').strip()
        customer_name = str(tx.get('customerName') or '').strip()
        device_id = str(tx.get('device_id') or tx.get('deviceId') or '').strip()
        card_id = str(tx.get('card_id') or '').strip()
        merchant_id = str(tx.get('merchantId') or tx.get('merchant_id') or '').strip()
        merchant_name = str(tx.get('merchantName') or tx.get('merchant_name') or merchant_id).strip()
        if not merchant_id and merchant_name:
            merchant_id = merchant_name
        location = str(tx.get('country') or tx.get('location') or '').strip()
        ip_id = str(tx.get('ip_address') or tx.get('ipId') or '').strip()
        created_by = str(tx.get('created_by') or '').strip()
        risk_val = tx.get('riskScore')
        is_flagged = str(tx.get('status_label') or tx.get('status') or '').strip().lower() == 'flagged' or tx.get('fraudOutcome') == 'Fraud'

        return _run_neo4j_write(
            """
            MERGE (t:Transaction {node_key: $tx_key})
            SET t.entity_id = $tx_id,
                t.transaction_id = $tx_id,
                t.organization_id = $organization_id,
                t.amount = $amount,
                t.currency = $currency,
                t.timestamp = $timestamp,
                t.status = $status,
                t.fraud_status = $fraud_status,
                t.fraud_outcome = $fraud_outcome,
                t.risk_score = $risk_score,
                t.is_flagged = $is_flagged
            WITH t
            FOREACH (_ IN CASE WHEN $sender_acct <> '' THEN [1] ELSE [] END |
                MERGE (sa:Account {node_key: $sender_key})
                SET sa.entity_id = $sender_acct,
                    sa.account_id = $sender_acct,
                    sa.organization_id = $organization_id
                MERGE (sa)-[:MADE]->(t)
            )
            FOREACH (_ IN CASE WHEN $receiver_acct <> '' THEN [1] ELSE [] END |
                MERGE (ra:Account {node_key: $receiver_key})
                SET ra.entity_id = $receiver_acct,
                    ra.account_id = $receiver_acct,
                    ra.organization_id = $organization_id
                MERGE (t)-[:TO_ACCOUNT]->(ra)
            )
            FOREACH (_ IN CASE WHEN $sender_acct <> '' AND $receiver_acct <> '' THEN [1] ELSE [] END |
                MERGE (sa2:Account {node_key: $sender_key})
                MERGE (ra2:Account {node_key: $receiver_key})
                MERGE (sa2)-[:TRANSACTED_WITH]->(ra2)
            )
            FOREACH (_ IN CASE WHEN $customer_id <> '' THEN [1] ELSE [] END |
                MERGE (c:Customer {node_key: $customer_key})
                SET c.entity_id = $customer_id,
                    c.customer_id = $customer_id,
                    c.organization_id = $organization_id,
                    c.name = COALESCE(c.name, $customer_name)
                MERGE (c)-[:INITIATED]->(t)
            )
            FOREACH (_ IN CASE WHEN $customer_id <> '' AND $sender_acct <> '' THEN [1] ELSE [] END |
                MERGE (c2:Customer {node_key: $customer_key})
                MERGE (sa3:Account {node_key: $sender_key})
                MERGE (c2)-[:OWNS_ACCOUNT]->(sa3)
            )
            FOREACH (_ IN CASE WHEN $device_id <> '' THEN [1] ELSE [] END |
                MERGE (d:Device {node_key: $device_key})
                SET d.entity_id = $device_id,
                    d.device_id = $device_id,
                    d.organization_id = $organization_id
                MERGE (t)-[:USED_DEVICE]->(d)
            )
            FOREACH (_ IN CASE WHEN $device_id <> '' AND $sender_acct <> '' THEN [1] ELSE [] END |
                MERGE (sa4:Account {node_key: $sender_key})
                MERGE (d2:Device {node_key: $device_key})
                MERGE (sa4)-[:USES_DEVICE]->(d2)
            )
            FOREACH (_ IN CASE WHEN $card_id <> '' THEN [1] ELSE [] END |
                MERGE (card:Card {node_key: $card_key})
                SET card.entity_id = $card_id,
                    card.card_id = $card_id,
                    card.organization_id = $organization_id
                MERGE (t)-[:USED_CARD]->(card)
            )
            FOREACH (_ IN CASE WHEN $merchant_id <> '' THEN [1] ELSE [] END |
                MERGE (m:Merchant {node_key: $merchant_key})
                SET m.entity_id = $merchant_id,
                    m.merchant_id = $merchant_id,
                    m.merchant_name = $merchant_name,
                    m.organization_id = $organization_id
                MERGE (t)-[:AT_MERCHANT]->(m)
            )
            FOREACH (_ IN CASE WHEN $location <> '' THEN [1] ELSE [] END |
                MERGE (l:Location {node_key: $location_key})
                SET l.entity_id = $location,
                    l.location_name = $location,
                    l.organization_id = $organization_id
                MERGE (t)-[:FROM_LOCATION]->(l)
            )
            FOREACH (_ IN CASE WHEN $ip_id <> '' THEN [1] ELSE [] END |
                MERGE (ip:IPAddress {node_key: $ip_key})
                SET ip.entity_id = $ip_id,
                    ip.ip_address = $ip_id,
                    ip.organization_id = $organization_id
                MERGE (t)-[:FROM_IP]->(ip)
            )
            FOREACH (_ IN CASE WHEN $created_by <> '' THEN [1] ELSE [] END |
                MERGE (u:User {user_id: $created_by})
                MERGE (u)-[:RECORDED_TRANSACTION]->(t)
            )
            """,
            tx_key=_node_key(org_id, 'Transaction', tx_id),
            tx_id=tx_id,
            organization_id=org_id,
            amount=float(tx.get('amount') or 0),
            currency=tx.get('currency', 'USD'),
            timestamp=str(tx.get('timestamp') or tx.get('date') or ''),
            status=str(tx.get('status_label') or tx.get('status') or 'Pending'),
            fraud_status=str(tx.get('fraudStatus') or 'Not analyzed'),
            fraud_outcome=str(tx.get('fraudOutcome') or ''),
            risk_score=float(risk_val) if risk_val is not None else 0.0,
            is_flagged=bool(is_flagged),
            sender_acct=sender_acct,
            sender_key=_node_key(org_id, 'Account', sender_acct) if sender_acct else '',
            receiver_acct=receiver_acct,
            receiver_key=_node_key(org_id, 'Account', receiver_acct) if receiver_acct else '',
            customer_id=customer_id,
            customer_key=_node_key(org_id, 'Customer', customer_id) if customer_id else '',
            customer_name=customer_name,
            device_id=device_id,
            device_key=_node_key(org_id, 'Device', device_id) if device_id else '',
            card_id=card_id,
            card_key=_node_key(org_id, 'Card', card_id) if card_id else '',
            merchant_id=merchant_id,
            merchant_name=merchant_name,
            merchant_key=_node_key(org_id, 'Merchant', merchant_id) if merchant_id else '',
            location=location,
            location_key=_node_key(org_id, 'Location', location) if location else '',
            ip_id=ip_id,
            ip_key=_node_key(org_id, 'IPAddress', ip_id) if ip_id else '',
            created_by=created_by,
        )

    @classmethod
    def sync_investigation(cls, investigation: dict[str, Any]) -> bool:
        org_id = str(investigation.get('organization_id') or '')
        tx_id = str(investigation.get('transaction_id') or investigation.get('transactionId') or '')
        analyst_id = str(investigation.get('assigned_analyst_id') or '').strip()
        if not org_id or not tx_id or not analyst_id:
            return False
        return _run_neo4j_write(
            """
            MATCH (t:Transaction {node_key: $tx_key})
            MERGE (u:User {user_id: $analyst_id})
            SET u.name = COALESCE(u.name, $analyst_name),
                u.organization_id = $organization_id
            MERGE (u)-[r:INVESTIGATED]->(t)
            SET r.status = $status,
                r.outcome = $outcome
            """,
            tx_key=_node_key(org_id, 'Transaction', tx_id),
            analyst_id=analyst_id,
            analyst_name=investigation.get('analyst', ''),
            organization_id=org_id,
            status=investigation.get('status', 'Open'),
            outcome=investigation.get('outcome') or '',
        )

    @classmethod
    def sync_all_from_mysql_and_mongo(cls, organization_id: str | None = None) -> dict[str, Any]:
        """Fetch relevant entities from MySQL and MongoDB and merge nodes/edges into Neo4j."""
        if not Neo4jClient.is_available(force_refresh=True):
            return {
                'status': 'skipped',
                'neo4j_connected': False,
                'reason': Neo4jClient.health_check().get('message', 'Neo4j is not reachable.'),
            }

        orgs = DataStore.list_organizations()
        if organization_id:
            orgs = [o for o in orgs if o.get('organization_id') == organization_id]
        users = DataStore.list_users(organization_id=organization_id)
        customers = DataStore.list_org_items('customers', organization_id, limit=5000)
        accounts = DataStore.list_org_items('accounts', organization_id, limit=5000)
        transactions = DataStore.list_org_items('transactions', organization_id, limit=5000)
        investigations = DataStore.list_org_items('investigations', organization_id, limit=5000)

        synced = {
            'organizations': 0,
            'users': 0,
            'customers': 0,
            'accounts': 0,
            'transactions': 0,
            'investigations': 0,
        }
        for org in orgs:
            if cls.sync_organization(org):
                synced['organizations'] += 1
        for user in users:
            if cls.sync_user(user):
                synced['users'] += 1
        for customer in customers:
            if cls.sync_customer(customer):
                synced['customers'] += 1
        for account in accounts:
            if cls.sync_account(account):
                synced['accounts'] += 1
        for tx in transactions:
            if cls.sync_transaction(tx):
                synced['transactions'] += 1
        for inv in investigations:
            if cls.sync_investigation(inv):
                synced['investigations'] += 1

        return {
            'status': 'success',
            'neo4j_connected': True,
            'organization_id': organization_id,
            'synced': synced,
        }

    @classmethod
    def get_organization_graph(
        cls,
        organization_id: str | None,
        entity_type: str = 'All',
        limit: int = 150,
    ) -> dict[str, Any]:
        """Retrieve actual organization-scoped nodes and relationships directly from Neo4j."""
        if not Neo4jClient.is_available():
            return {
                'status': 'degraded',
                'source': 'neo4j',
                'neo4j_connected': False,
                'organization_id': organization_id,
                'nodes': [],
                'edges': [],
                'message': 'Neo4j is not currently running. Start Neo4j and run graph sync to view live relationships.',
            }

        try:
            with Neo4jClient.session() as session:
                node_rows = session.run(
                    """
                    MATCH (n)
                    WHERE ($org_id IS NULL OR n.organization_id = $org_id)
                      AND NOT n:Organization
                    OPTIONAL MATCH (n)-[r]-()
                    RETURN labels(n) AS labels,
                           properties(n) AS props,
                           count(r) AS degree
                    LIMIT $limit
                    """,
                    org_id=organization_id,
                    limit=limit,
                )

                nodes: list[dict[str, Any]] = []
                allowed_keys: set[str] = set()
                label_type_map = {
                    'Customer': 'Customer',
                    'Account': 'Account',
                    'Transaction': 'Transaction',
                    'Merchant': 'Merchant',
                    'Device': 'Device',
                    'IPAddress': 'IP Address',
                    'User': 'User',
                    'Card': 'Card',
                    'Location': 'Location',
                }

                for record in node_rows:
                    labels = record['labels'] or []
                    props = record['props'] or {}
                    primary_label = labels[0] if labels else 'Entity'
                    display_type = label_type_map.get(primary_label, primary_label)
                    if entity_type != 'All' and display_type != entity_type:
                        continue

                    entity_id = str(
                        props.get('entity_id')
                        or props.get('transaction_id')
                        or props.get('account_id')
                        or props.get('customer_id')
                        or props.get('user_id')
                        or props.get('device_id')
                        or props.get('merchant_id')
                        or props.get('ip_address')
                        or props.get('location_name')
                        or props.get('node_key')
                        or ''
                    )
                    label_text = str(
                        props.get('name')
                        or props.get('merchant_name')
                        or props.get('customer_name')
                        or props.get('location_name')
                        or entity_id
                    )
                    node_key = str(props.get('node_key') or props.get('user_id') or entity_id)
                    allowed_keys.add(node_key)
                    nodes.append({
                        'id': entity_id,
                        'node_key': node_key,
                        'organization_id': props.get('organization_id', organization_id),
                        'type': display_type,
                        'label': label_text,
                        'riskScore': round(float(props.get('risk_score') or 0), 2),
                        'fraudHistory': int(props.get('fraud_cases') or (1 if props.get('is_flagged') else 0)),
                        'connections': int(record['degree'] or 0),
                    })

                edge_rows = session.run(
                    """
                    MATCH (src)-[r]->(dst)
                    WHERE ($org_id IS NULL OR src.organization_id = $org_id)
                      AND NOT src:Organization AND NOT dst:Organization
                    RETURN type(r) AS rel_type,
                           properties(src) AS src_props,
                           properties(dst) AS dst_props,
                           properties(r) AS rel_props
                    LIMIT $edge_limit
                    """,
                    org_id=organization_id,
                    edge_limit=limit * 3,
                )

                edges: list[dict[str, Any]] = []
                for idx, record in enumerate(edge_rows):
                    sp = record['src_props'] or {}
                    dp = record['dst_props'] or {}
                    rp = record['rel_props'] or {}
                    src_key = str(sp.get('node_key') or sp.get('user_id') or sp.get('entity_id') or '')
                    dst_key = str(dp.get('node_key') or dp.get('user_id') or dp.get('entity_id') or '')
                    if entity_type != 'All' and src_key not in allowed_keys and dst_key not in allowed_keys:
                        continue
                    src_id = str(sp.get('entity_id') or sp.get('user_id') or src_key)
                    dst_id = str(dp.get('entity_id') or dp.get('user_id') or dst_key)
                    edges.append({
                        'id': f'neo4j-e-{idx + 1}',
                        'source': src_id,
                        'target': dst_id,
                        'type': record['rel_type'],
                        'risk': int(rp.get('risk') or max(float(sp.get('risk_score') or 0), float(dp.get('risk_score') or 0))),
                    })

            return {
                'status': 'success',
                'source': 'neo4j',
                'neo4j_connected': True,
                'organization_id': organization_id,
                'nodes': nodes,
                'edges': edges,
            }
        except Exception as exc:
            return {
                'status': 'degraded',
                'source': 'neo4j',
                'neo4j_connected': False,
                'organization_id': organization_id,
                'nodes': [],
                'edges': [],
                'message': f'Failed to query Neo4j graph: {exc}',
            }

    @classmethod
    def get_ml_ready_context(cls, transaction_id: str, organization_id: str) -> dict[str, Any] | None:
        """
        Future AI/ML readiness helper: combines MongoDB transaction data,
        MySQL customer/account records, and Neo4j graph relationships without
        performing ML inference or generating fraud predictions.
        """
        tx = DataStore.get_org_item('transactions', 'transaction_id', transaction_id, organization_id)
        if not tx:
            return None

        customer_id = str(tx.get('customerId') or tx.get('customer_id') or '')
        account_id = str(tx.get('sender_account_id') or tx.get('accountId') or tx.get('account_id') or '')

        customer = (
            DataStore.get_org_item('customers', 'customer_id', customer_id, organization_id)
            if customer_id
            else None
        )
        account = (
            DataStore.get_org_item('accounts', 'account_id', account_id, organization_id)
            if account_id
            else None
        )

        graph_relationships: dict[str, Any] = {
            'neo4j_connected': Neo4jClient.is_available(),
            'shared_device_accounts': [],
            'shared_card_accounts': [],
            'transacted_with_accounts': [],
            'merchant_id': tx.get('merchantId') or tx.get('merchant_name') or '',
            'location': tx.get('country') or tx.get('location') or '',
        }
        if graph_relationships['neo4j_connected']:
            try:
                with Neo4jClient.session() as session:
                    row = session.run(
                        """
                        MATCH (t:Transaction {node_key: $tx_key})
                        OPTIONAL MATCH (a:Account)-[:MADE]->(t)
                        OPTIONAL MATCH (a)-[:USES_DEVICE]->(d:Device)<-[:USES_DEVICE]-(shared_dev:Account)
                        WHERE shared_dev.organization_id = $org_id AND shared_dev.account_id <> a.account_id
                        OPTIONAL MATCH (a)-[:OWNS_CARD]->(c:Card)<-[:OWNS_CARD]-(shared_card:Account)
                        WHERE shared_card.organization_id = $org_id AND shared_card.account_id <> a.account_id
                        OPTIONAL MATCH (a)-[:TRANSACTED_WITH]->(peer:Account)
                        WHERE peer.organization_id = $org_id
                        RETURN collect(DISTINCT shared_dev.account_id) AS shared_device_accounts,
                               collect(DISTINCT shared_card.account_id) AS shared_card_accounts,
                               collect(DISTINCT peer.account_id) AS transacted_with_accounts
                        """,
                        tx_key=_node_key(organization_id, 'Transaction', transaction_id),
                        org_id=organization_id,
                    ).single()
                    if row:
                        graph_relationships['shared_device_accounts'] = row['shared_device_accounts'] or []
                        graph_relationships['shared_card_accounts'] = row['shared_card_accounts'] or []
                        graph_relationships['transacted_with_accounts'] = row['transacted_with_accounts'] or []
            except Exception as exc:
                graph_relationships['error'] = str(exc)

        return {
            'organization_id': organization_id,
            'transaction_source': 'mongodb',
            'entity_source': 'mysql',
            'graph_source': 'neo4j',
            'transaction': tx,
            'customer': customer,
            'account': account,
            'graph_relationships': graph_relationships,
        }
