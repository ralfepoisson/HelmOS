from contextlib import asynccontextmanager

import pytest

from app.services import runtime_log


class _FailingEngine:
    @asynccontextmanager
    async def begin(self):
        raise RuntimeError("database unavailable")
        yield


@pytest.mark.asyncio
async def test_runtime_log_failure_remains_best_effort(monkeypatch):
    monkeypatch.setattr(runtime_log, "_get_engine", lambda: _FailingEngine())

    result = await runtime_log.persist_runtime_log(
        event="agent_test_execution_started",
        message="Started agent test execution",
    )

    assert result is None
