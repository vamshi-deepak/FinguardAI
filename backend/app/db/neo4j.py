from __future__ import annotations

import os
import time
from typing import Any

from dotenv import find_dotenv, load_dotenv
from neo4j import GraphDatabase

load_dotenv(find_dotenv(usecwd=True))


class Neo4jClient:
    _driver: Any | None = None
    _last_probe_at: float = 0.0
    _last_probe_ok: bool = False
    _last_error: str = ''
    _constraints_ready: bool = False

    @classmethod
    def config(cls) -> dict[str, str]:
        return {
            'uri': os.getenv('NEO4J_URI', 'bolt://localhost:7687').strip() or 'bolt://localhost:7687',
            'username': os.getenv('NEO4J_USERNAME', 'neo4j').strip() or 'neo4j',
            'password': os.getenv('NEO4J_PASSWORD', 'password'),
            'database': os.getenv('NEO4J_DATABASE', 'neo4j').strip() or 'neo4j',
        }

    @classmethod
    def get_driver(cls) -> Any:
        if cls._driver is None:
            cfg = cls.config()
            cls._driver = GraphDatabase.driver(
                cfg['uri'],
                auth=(cfg['username'], cfg['password']),
                connection_timeout=1.5,
                connection_acquisition_timeout=2.0,
            )
        return cls._driver

    @classmethod
    def close(cls) -> None:
        if cls._driver is not None:
            cls._driver.close()
            cls._driver = None
        cls._constraints_ready = False
        cls._last_probe_at = 0.0
        cls._last_probe_ok = False
        cls._last_error = ''

    @classmethod
    def reset_probe(cls) -> None:
        cls._last_probe_at = 0.0

    @classmethod
    def session(cls) -> Any:
        cfg = cls.config()
        return cls.get_driver().session(database=cfg['database'])

    @classmethod
    def is_available(cls, force_refresh: bool = False) -> bool:
        now = time.monotonic()
        if not force_refresh and cls._last_probe_at and (now - cls._last_probe_at) < 15.0:
            return cls._last_probe_ok
        try:
            with cls.session() as session:
                session.run('RETURN 1 AS ok').single()
            cls._last_probe_ok = True
            cls._last_error = ''
        except Exception as exc:
            cls._last_probe_ok = False
            cls._last_error = str(exc)
        cls._last_probe_at = now
        return cls._last_probe_ok

    @classmethod
    def ensure_constraints(cls) -> None:
        if cls._constraints_ready:
            return
        statements = [
            'CREATE CONSTRAINT org_id_unique IF NOT EXISTS FOR (o:Organization) REQUIRE o.organization_id IS UNIQUE',
            'CREATE CONSTRAINT user_id_unique IF NOT EXISTS FOR (u:User) REQUIRE u.user_id IS UNIQUE',
            'CREATE CONSTRAINT customer_key_unique IF NOT EXISTS FOR (c:Customer) REQUIRE c.node_key IS UNIQUE',
            'CREATE CONSTRAINT account_key_unique IF NOT EXISTS FOR (a:Account) REQUIRE a.node_key IS UNIQUE',
            'CREATE CONSTRAINT tx_key_unique IF NOT EXISTS FOR (t:Transaction) REQUIRE t.node_key IS UNIQUE',
            'CREATE CONSTRAINT device_key_unique IF NOT EXISTS FOR (d:Device) REQUIRE d.node_key IS UNIQUE',
            'CREATE CONSTRAINT card_key_unique IF NOT EXISTS FOR (c:Card) REQUIRE c.node_key IS UNIQUE',
            'CREATE CONSTRAINT merchant_key_unique IF NOT EXISTS FOR (m:Merchant) REQUIRE m.node_key IS UNIQUE',
            'CREATE CONSTRAINT location_key_unique IF NOT EXISTS FOR (l:Location) REQUIRE l.node_key IS UNIQUE',
            'CREATE CONSTRAINT ip_key_unique IF NOT EXISTS FOR (ip:IPAddress) REQUIRE ip.node_key IS UNIQUE',
        ]
        with cls.session() as session:
            for stmt in statements:
                session.run(stmt)
        cls._constraints_ready = True

    @classmethod
    def health_check(cls) -> dict[str, Any]:
        cfg = cls.config()
        try:
            with cls.session() as session:
                result = session.run('RETURN 1 AS ok')
                value = result.single()['ok']
            cls._last_probe_ok = True
            cls._last_probe_at = time.monotonic()
            cls._last_error = ''
            return {
                'status': 'ok',
                'result': value,
                'uri': cfg['uri'],
                'database': cfg['database'],
            }
        except Exception as exc:  # pragma: no cover
            cls._last_probe_ok = False
            cls._last_probe_at = time.monotonic()
            cls._last_error = str(exc)
            return {
                'status': 'error',
                'uri': cfg['uri'],
                'database': cfg['database'],
                'message': str(exc),
            }
