import inspect

import pytest

from app.repositories.database import DatabaseManager


class ConnectionStub:
    def __init__(self, schema="public"):
        self.schema = schema
        self.statements = []

    async def execute(self, statement):
        self.statements.append(str(statement))
        if "current_schema" in str(statement):
            return SimpleResult(self.schema)
        return SimpleResult(1)


class SimpleResult:
    def __init__(self, value):
        self.value = value

    def scalar_one(self):
        return self.value


class BeginContext:
    def __init__(self, connection):
        self.connection = connection

    async def __aenter__(self):
        return self.connection

    async def __aexit__(self, *_args):
        return None


class EngineStub:
    def __init__(self, connection):
        self.connection = connection

    def begin(self):
        return BeginContext(self.connection)


@pytest.mark.asyncio
async def test_initialize_validates_connection_and_schema_without_creating_objects():
    manager = object.__new__(DatabaseManager)
    connection = ConnectionStub(schema="public")
    manager.engine = EngineStub(connection)
    manager.expected_schema = "public"

    await manager.initialize()

    assert connection.statements == ["SELECT 1", "SELECT current_schema()"]
    source = inspect.getsource(DatabaseManager.initialize)
    assert "create_all" not in source
    assert "CREATE EXTENSION" not in source


@pytest.mark.asyncio
async def test_initialize_rejects_the_wrong_schema():
    manager = object.__new__(DatabaseManager)
    manager.engine = EngineStub(ConnectionStub(schema="public"))
    manager.expected_schema = "helmos"

    with pytest.raises(RuntimeError, match="expected schema 'helmos'.*'public'"):
        await manager.initialize()
