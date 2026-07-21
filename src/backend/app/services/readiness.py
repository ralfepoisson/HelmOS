"""Dependency checks used by the FastAPI readiness endpoint."""

import asyncio

import httpx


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
    """Check runtime DB, registry DB, and LiteLLM without exposing failure details."""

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

    runtime_status, registry_status, litellm_status = await asyncio.gather(
        _status(database.check_connection),
        _status(registry_database.check_connection),
        _status(check_litellm),
    )
    checks = {
        "runtime_database": runtime_status,
        "registry_database": registry_status,
        "litellm": litellm_status,
    }
    return {
        "service": "helmos-agent-gateway",
        "status": "ready" if all(value == "ok" for value in checks.values()) else "not_ready",
        "checks": checks,
    }
