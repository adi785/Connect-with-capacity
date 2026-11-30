"""Regression tests for startup compatibility DDL execution."""

from unittest.mock import AsyncMock

import pytest

import app.main as main


class _RecordingConnection:
    def __init__(self):
        self.statements = []

    async def execute(self, statement):
        self.statements.append(str(statement))


class _BeginContext:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _RecordingEngine:
    def __init__(self, connection):
        self.connection = connection

    def begin(self):
        return _BeginContext(self.connection)


@pytest.mark.asyncio
async def test_startup_executes_compatibility_ddl_one_statement_at_a_time(monkeypatch):
    connection = _RecordingConnection()
    dispose_engine = AsyncMock()

    monkeypatch.setattr(main, "engine", _RecordingEngine(connection))
    monkeypatch.setattr(main, "dispose_engine", dispose_engine)

    async with main.lifespan(main.app):
        pass

    assert connection.statements[0].strip().lower() == "select 1"

    ddl_statements = connection.statements[1:]
    assert len(ddl_statements) == 10
    assert all(statement.lstrip().upper().startswith("ALTER TABLE") for statement in ddl_statements)
    assert all(";" not in statement for statement in ddl_statements)
    dispose_engine.assert_awaited_once()
