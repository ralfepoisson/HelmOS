"""Dependency checks used by the FastAPI readiness endpoint."""

import asyncio

import httpx

from app.repositories.registry_repository import RegistryRepository
from app.services.llm_gateway import OPENAI_DIRECT, check_openai_request_environment
from app.services.model_router import ModelRouter


async def _status(check) -> str:
    try:
        await check()
        return "ok"
    except Exception:
        return "failed"


async def check_readiness(
    *,
    database,
    registry_database,
    settings,
    http_client_factory=httpx.AsyncClient,
) -> dict:
    """Check runtime DB, registry DB, and the selected completion transport."""

    async def check_litellm() -> None:
        base_url = settings.litellm_proxy_url.rstrip("/")
        if not base_url or not settings.litellm_api_key:
            raise RuntimeError("LiteLLM is not configured")
        timeout = min(float(settings.litellm_timeout_seconds), 5.0)
        async with http_client_factory(timeout=timeout) as client:
            response = await client.get(
                f"{base_url}/health/liveliness",
                headers={"Authorization": f"Bearer {settings.litellm_api_key}"},
            )
            response.raise_for_status()

    async def check_direct_configuration() -> None:
        openai_bindings = settings.openai_model_bindings
        anthropic_bindings = settings.anthropic_model_bindings
        if openai_bindings.keys() & anthropic_bindings.keys():
            raise RuntimeError("Model alias has multiple direct provider bindings")
        if openai_bindings or not anthropic_bindings:
            check_openai_request_environment()
            if not settings.openai_api_key.get_secret_value().strip():
                raise RuntimeError("OpenAI direct configuration is incomplete")
        if anthropic_bindings and not settings.anthropic_api_key.get_secret_value().strip():
            raise RuntimeError("Anthropic direct configuration is incomplete")

        router = ModelRouter(settings.default_model, settings.supervisor_model)
        required_aliases = {settings.default_model, router.for_supervisor()}
        async with registry_database.session_factory() as session:
            selections = await RegistryRepository(session).list_active_model_selections()
        required_aliases.update(router.for_agent(key, model) for key, model in selections)
        bindings = openai_bindings | anthropic_bindings
        if any(not bindings.get(alias, "").strip() for alias in required_aliases):
            raise RuntimeError("Direct provider configuration is incomplete")

    transport_name, transport_check = "litellm", check_litellm
    if settings.llm_gateway_provider == OPENAI_DIRECT:
        transport_check = check_direct_configuration
        transport_name = (
            "direct_provider_configuration"
            if settings.anthropic_model_bindings
            else "openai_configuration"
        )
    runtime_status, registry_status, transport_status = await asyncio.gather(
        _status(database.check_connection),
        _status(registry_database.check_connection),
        _status(transport_check),
    )
    checks = {
        "runtime_database": runtime_status,
        "registry_database": registry_status,
        transport_name: transport_status,
    }
    return {
        "service": "helmos-agent-gateway",
        "status": "ready" if all(value == "ok" for value in checks.values()) else "not_ready",
        "checks": checks,
    }
