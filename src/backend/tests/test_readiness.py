from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from app.api.routers import health
from app.config.settings import Settings
from app.services.readiness import check_readiness


class DatabaseStub:
    def __init__(self, error: Exception | None = None, active_models=None):
        self.error = error
        self.active_models = (
            active_models if active_models is not None else [("research", "helmos-research")]
        )

    @asynccontextmanager
    async def session_factory(self):
        yield SimpleNamespace(
            execute=AsyncMock(return_value=SimpleNamespace(all=lambda: self.active_models))
        )

    async def check_connection(self):
        if self.error:
            raise self.error


class ResponseStub:
    def __init__(self, status_code: int):
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("upstream unavailable")


class HttpClientStub:
    def __init__(self, status_code=200):
        self.status_code = status_code
        self.requests = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    async def get(self, url, **kwargs):
        self.requests.append((url, kwargs))
        return ResponseStub(self.status_code)


@pytest.mark.asyncio
async def test_readiness_checks_runtime_registry_and_litellm():
    http_client = HttpClientStub()
    settings = SimpleNamespace(
        llm_gateway_provider="litellm_proxy",
        litellm_proxy_url="http://litellm:4000",
        litellm_api_key="test-key",
        litellm_timeout_seconds=2.0,
    )

    result = await check_readiness(
        database=DatabaseStub(),
        registry_database=DatabaseStub(),
        settings=settings,
        http_client_factory=lambda **_kwargs: http_client,
    )

    assert result == {
        "service": "helmos-agent-gateway",
        "status": "ready",
        "checks": {"runtime_database": "ok", "registry_database": "ok", "litellm": "ok"},
    }
    assert http_client.requests[0][0] == "http://litellm:4000/health/liveliness"
    assert http_client.requests[0][1]["headers"] == {"Authorization": "Bearer test-key"}


@pytest.mark.asyncio
async def test_readiness_fails_closed_and_does_not_return_exception_text():
    settings = SimpleNamespace(
        llm_gateway_provider="litellm_proxy",
        litellm_proxy_url="http://litellm:4000",
        litellm_api_key="test-key",
        litellm_timeout_seconds=2.0,
    )

    result = await check_readiness(
        database=DatabaseStub(RuntimeError("secret runtime detail")),
        registry_database=DatabaseStub(),
        settings=settings,
        http_client_factory=lambda **_kwargs: HttpClientStub(status_code=503),
    )

    assert result == {
        "service": "helmos-agent-gateway",
        "status": "not_ready",
        "checks": {"runtime_database": "failed", "registry_database": "ok", "litellm": "failed"},
    }
    assert "secret runtime detail" not in str(result)


@pytest.mark.asyncio
async def test_health_routes_keep_liveness_separate_from_readiness():
    app = FastAPI()
    app.include_router(health.router, prefix="/api/v1")
    app.state.database = DatabaseStub()
    app.state.registry_database = DatabaseStub()
    app.state.settings = SimpleNamespace()

    async def not_ready(**_kwargs):
        return {
            "service": "helmos-agent-gateway",
            "status": "not_ready",
            "checks": {
                "runtime_database": "failed",
                "registry_database": "ok",
                "litellm": "ok",
            },
        }

    app.state.readiness_checker = not_ready
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        liveness = await client.get("/api/v1/health")
        readiness = await client.get("/api/v1/ready")

    assert liveness.status_code == 200
    assert liveness.json()["status"] == "ok"
    assert readiness.status_code == 503
    assert readiness.json()["status"] == "not_ready"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bindings, expected",
    [
        (
            {
                "helmos-default": "default",
                "helmos-supervisor": "supervisor",
                "helmos-research": "research",
            },
            "ok",
        ),
        ({"helmos-default": "default", "helmos-supervisor": "supervisor"}, "failed"),
        ({"helmos-default": "default"}, "failed"),
    ],
)
async def test_direct_readiness_checks_configuration_without_upstream_requests(bindings, expected):
    def reject_network(**kwargs):
        pytest.fail("direct readiness should not contact the provider or proxy")

    result = await check_readiness(
        database=DatabaseStub(),
        registry_database=DatabaseStub(),
        settings=Settings(
            _env_file=None,
            HELMOS_LLM_GATEWAY_PROVIDER="openai_direct",
            HELMOS_OPENAI_API_KEY="test-key",
            HELMOS_OPENAI_MODEL_BINDINGS=bindings,
        ),
        http_client_factory=reject_network,
    )

    assert result["checks"] == {
        "runtime_database": "ok",
        "registry_database": "ok",
        "openai_configuration": expected,
    }
    assert result["status"] == ("ready" if expected == "ok" else "not_ready")


@pytest.mark.asyncio
@pytest.mark.parametrize("research_model, expected", [(None, "failed"), ("helmos-default", "ok")])
async def test_direct_readiness_checks_the_research_runtime_fallback(research_model, expected):
    result = await check_readiness(
        database=DatabaseStub(),
        registry_database=DatabaseStub(active_models=[("research", research_model), ("roadmap", None)]),
        settings=Settings(
            _env_file=None,
            HELMOS_LLM_GATEWAY_PROVIDER="openai_direct",
            HELMOS_OPENAI_API_KEY="test-key",
            HELMOS_OPENAI_MODEL_BINDINGS={
                "helmos-default": "default",
                "helmos-supervisor": "supervisor",
            },
        ),
    )
    assert result["checks"]["openai_configuration"] == expected
    assert result["status"] == ("ready" if expected == "ok" else "not_ready")


@pytest.mark.asyncio
async def test_direct_readiness_refuses_ambient_openai_request_settings(monkeypatch):
    monkeypatch.setenv("OPENAI_CUSTOM_HEADERS", "X-Unapproved: sensitive-value")
    result = await check_readiness(
        database=DatabaseStub(),
        registry_database=DatabaseStub(),
        settings=Settings(
            _env_file=None,
            HELMOS_LLM_GATEWAY_PROVIDER="openai_direct",
            HELMOS_OPENAI_API_KEY="test-key",
            HELMOS_OPENAI_MODEL_BINDINGS={
                "helmos-default": "default",
                "helmos-supervisor": "supervisor",
                "helmos-research": "research",
            },
        ),
    )
    assert result["checks"]["openai_configuration"] == "failed"
    assert result["status"] == "not_ready"


@pytest.mark.asyncio
@pytest.mark.parametrize("claude_key, openai_bindings, expected", [
    ("test-claude-key", {"helmos-default": "default", "helmos-supervisor": "supervisor"}, "ok"),
    ("", {"helmos-default": "default", "helmos-supervisor": "supervisor"}, "failed"),
    ("test-claude-key", {
        "helmos-default": "default", "helmos-supervisor": "supervisor", "helmos-research": "overlap",
    }, "failed"),
])
async def test_direct_readiness_requires_one_credentialed_provider_per_alias(
    claude_key, openai_bindings, expected
):
    def reject_network(**kwargs):
        pytest.fail("direct readiness should not contact the provider or proxy")

    result = await check_readiness(
        database=DatabaseStub(),
        registry_database=DatabaseStub(),
        settings=Settings(
            _env_file=None,
            HELMOS_LLM_GATEWAY_PROVIDER="openai_direct",
            HELMOS_OPENAI_API_KEY="test-openai-key",
            HELMOS_OPENAI_MODEL_BINDINGS=openai_bindings,
            HELMOS_ANTHROPIC_API_KEY=claude_key,
            HELMOS_ANTHROPIC_MODEL_BINDINGS={"helmos-research": "claude"},
        ),
        http_client_factory=reject_network,
    )
    assert result["checks"] == {
        "runtime_database": "ok",
        "registry_database": "ok",
        "direct_provider_configuration": expected,
    }
