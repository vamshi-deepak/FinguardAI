from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from app.db.mongodb import MongoDBClient
from app.db.mysql import MySQLClient
from app.db.neo4j import Neo4jClient
from app.db.seed_admin import seed_admin_and_platform
from app.db.store import DataStore
from app.services.neo4j_sync_service import Neo4jSyncService
from app.routers.admin import router as admin_router
from app.routers.agent import router as agent_router
from app.routers.analyst import router as analyst_router
from app.routers.auth import router as auth_router
from app.routers.dashboard import router as dashboard_router
from app.routers.issue_reports import admin_issues_router, analyst_issues_router
from app.routers.transactions import router as transactions_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        seed_admin_and_platform(verbose=False)
        if Neo4jClient.is_available():
            Neo4jSyncService.sync_all_from_mysql_and_mongo()
    except Exception:
        pass
    yield
    Neo4jClient.close()


app = FastAPI(title='FinGuard AI', version='0.2.0', lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=['*'],
    allow_methods=['*'],
    allow_headers=['*'],
)

app.include_router(auth_router, prefix='/api/auth', tags=['auth'])
app.include_router(admin_router, prefix='/api/admin', tags=['admin'])
app.include_router(admin_issues_router, prefix='/api/admin/issues', tags=['admin-issues'])
app.include_router(analyst_issues_router, prefix='/api/issues', tags=['issues'])
app.include_router(analyst_router, prefix='/api', tags=['analyst'])
app.include_router(agent_router, prefix='/api/agent', tags=['agent'])
app.include_router(transactions_router, prefix='/api/transactions', tags=['transactions'])
app.include_router(dashboard_router, prefix='/api/dashboard', tags=['dashboard'])


@app.get('/health')
def health_check() -> dict:
    mysql_status = MySQLClient.health_check()
    mongo_status = MongoDBClient.health_check()
    neo4j_status = Neo4jClient.health_check()
    storage_mode = DataStore.backend_mode()
    overall = (
        'ok'
        if mysql_status['status'] == 'ok' and mongo_status['status'] == 'ok' and neo4j_status['status'] == 'ok'
        else 'degraded'
    )
    return {
        'status': overall,
        'service': 'finguard-ai',
        'storage_mode': storage_mode,
        'mysql': 'healthy' if mysql_status['status'] == 'ok' else 'unhealthy',
        'mongodb': 'healthy' if mongo_status['status'] == 'ok' else 'unhealthy',
        'neo4j': 'healthy' if neo4j_status['status'] == 'ok' else 'unhealthy',
        'details': {
            'mysql': mysql_status,
            'mongodb': mongo_status,
            'neo4j': neo4j_status,
        },
    }


@app.get('/health/mysql')
def mysql_health() -> dict:
    status = MySQLClient.health_check()
    if status['status'] != 'ok':
        raise HTTPException(status_code=503, detail=status)
    return {'mysql': 'healthy', 'details': status}


@app.get('/health/mongodb')
def mongodb_health() -> dict:
    status = MongoDBClient.health_check()
    if status['status'] != 'ok':
        raise HTTPException(status_code=503, detail=status)
    return {'mongodb': 'healthy', 'details': status}


@app.get('/health/neo4j')
def neo4j_health() -> dict:
    status = Neo4jClient.health_check()
    if status['status'] != 'ok':
        raise HTTPException(status_code=503, detail=status)
    return {'neo4j': 'healthy', 'details': status}
