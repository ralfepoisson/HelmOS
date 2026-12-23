"""One bounded, explicitly allowed local tool call per direct completion."""

import json

from app.services.provider_errors import DirectProviderError
from app.services.provider_json import matches_schema
from app.tools.base import ToolInvocation
from app.tools.registry import ToolRegistry


class NativeProviderTools:
    def __init__(self, registry: ToolRegistry, allowed: list[str], actor: str):
        self.registry = registry
        self.actor = actor
        self.specs = {spec["name"]: spec for spec in registry.native_tools(allowed)}
        self.called_name: str | None = None
        self.provider_requests = 0

    def audit(self) -> dict:
        return {"native_tool": self.called_name, "provider_request_count": self.provider_requests}

    async def execute(self, name: object, call_id: object, arguments: object) -> str:
        if (
            self.called_name is not None
            or not isinstance(name, str)
            or name not in self.specs
            or not isinstance(call_id, str)
            or not call_id.strip()
            or not isinstance(arguments, dict)
            or not matches_schema(arguments, self.specs[name]["parameters"])
        ):
            raise DirectProviderError("Provider requested an invalid or unauthorized tool call")
        self.called_name = name
        result = await self.registry.invoke(
            list(self.specs),
            ToolInvocation(tool_name=name, action="execute", payload=arguments, actor=self.actor),
        )
        if not result.success:
            raise DirectProviderError("Native tool execution failed")
        return json.dumps(result.payload, separators=(",", ":"), allow_nan=False)


def combine_usage(first: dict | None, final: dict | None) -> dict | None:
    if first is None or final is None:
        return None
    return {key: first[key] + value for key, value in final.items()}
