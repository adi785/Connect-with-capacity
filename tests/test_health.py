"""Regression tests for liveness and database readiness endpoints."""

import pytest
from httpx import AsyncClient

import app.main as main


class _ReadinessConnection:
    def __init__(self, failure_statement: str | None = None):
        self.failure_statement = failure_statement
        self.statements: list[str] = []

    async def execute(self, statement):
        sql = str(statement)
        self.statements.append(sql)
        if sql == self.failure_statement:
            raise RuntimeError("simulated database or schema failure")


class _ConnectContext:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _ReadinessEngine:
    def __init__(self, connection):
        self.connection = connection

    def connect(self):
        return _ConnectContext(self.connection)


@pytest.mark.asyncio
async def test_health_check(client: AsyncClient):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_root_endpoint(client: AsyncClient):
    response = await client.get("/")
    assert response.status_code == 200
    assert "CAPACITY CONNECT API" in response.json()["name"]


@pytest.mark.asyncio
async def test_readiness_requires_database_and_compatibility_schema(
    client: AsyncClient, monkeypatch
):
    connection = _ReadinessConnection()
    monkeypatch.setattr(main, "engine", _ReadinessEngine(connection))

    response = await client.get("/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "database": "ok"}
    assert connection.statements == ["select 1", *main._READINESS_SCHEMA_CHECKS]


@pytest.mark.parametrize(
    "failure_statement",
    ["select 1", *main._READINESS_SCHEMA_CHECKS],
)
@pytest.mark.asyncio
async def test_readiness_returns_503_when_database_or_schema_is_unavailable(
    client: AsyncClient, monkeypatch, failure_statement: str
):
    connection = _ReadinessConnection(failure_statement=failure_statement)
    monkeypatch.setattr(main, "engine", _ReadinessEngine(connection))

    response = await client.get("/health/ready")

    assert response.status_code == 503
    assert response.json()["error"] == {
        "code": "service_unavailable",
        "message": "Database unavailable or required schema incomplete",
    }
    assert connection.statements[-1] == failure_statement

    # Liveness stays independent from database readiness.
    health_response = await client.get("/health")
    assert health_response.status_code == 200
