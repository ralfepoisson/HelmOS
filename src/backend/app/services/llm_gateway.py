"""Provider dispatch and audit for agent text completion."""

import asyncio
import json
import os

import structlog
from openai import APIError, APIStatusError, AsyncOpenAI, DefaultAsyncHttpxClient
from openai.types.responses import Response

from app.config.settings import OpenAIResponseOptions
from app.services.anthropic_messages import (
    ANTHROPIC_API_URL,
    ANTHROPIC_DIRECT,
    complete_anthropic,
)
from app.services.native_provider_tools import NativeProviderTools, combine_usage
from app.services.provider_errors import DirectProviderError
from app.services.provider_json import load_strict_json, matches_schema
from app.services.runtime_log import persist_run_audit_log, persist_runtime_log
from app.tools.registry import ToolRegistry

logger = structlog.get_logger(__name__)

OPENAI_DIRECT = "openai_direct"
OPENAI_API_URL = "https://api.openai.com/v1"
MALFORMED_OPENAI_RESPONSE = "OpenAI returned malformed response data"


def _json_safe(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    if hasattr(value, "model_dump"):
        return _json_safe(value.model_dump(mode="json"))
    if hasattr(value, "dict"):
        return _json_safe(value.dict())
    return str(value)


class OpenAIDirectError(DirectProviderError):
    """Report a safe direct-transport failure to the agent runtime."""


def check_openai_request_environment() -> None:
    """Keep credential routing and request headers scoped to HelmOS."""
    for variable in ("OPENAI_CUSTOM_HEADERS", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID"):
        if variable in os.environ:
            raise OpenAIDirectError(
                f"Remove ambient OpenAI request settings from direct mode ({variable})"
            )


class LLMGateway:
    """Use the selected completion transport and preserve the application audit."""

    def __init__(
        self,
        *,
        provider: str,
        base_url: str,
        api_key: str,
        timeout_seconds: float,
        model_bindings: dict[str, str] | None = None,
        stream_responses: bool = False,
        model_options: dict[str, OpenAIResponseOptions] | None = None,
        anthropic_stream_messages: bool = False,
        anthropic_api_key: str = "",
        anthropic_model_bindings: dict[str, str] | None = None,
        anthropic_timeout_seconds: float = 60.0,
        anthropic_max_output_tokens: int = 4096,
    ):
        self.provider = provider
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self._run_traces: dict[str, list[dict]] = {}
        self._model_bindings = dict(model_bindings or {})
        self._stream_responses = stream_responses
        self._model_options = dict(model_options or {})
        self._anthropic_stream_messages = anthropic_stream_messages
        self._anthropic_api_key = anthropic_api_key
        self._anthropic_model_bindings = dict(anthropic_model_bindings or {})
        self._anthropic_timeout_seconds = anthropic_timeout_seconds
        self._anthropic_max_output_tokens = anthropic_max_output_tokens
        self._client = None
        if provider != OPENAI_DIRECT:
            self._client = AsyncOpenAI(
                api_key=api_key,
                base_url=self.base_url,
                timeout=timeout_seconds,
            )

    @property
    def is_enabled(self) -> bool:
        if self.provider == OPENAI_DIRECT:
            # Explicit direct selection must surface misconfiguration in the audit.
            return True
        return self.provider == "litellm_proxy" and bool(self.base_url and self.api_key)

    async def _complete_openai(
        self, request: dict, tools: NativeProviderTools | None = None,
    ) -> tuple[str, dict | None, dict]:
        if not self.api_key.strip() or self.base_url != OPENAI_API_URL:
            raise OpenAIDirectError("OpenAI direct credentials or endpoint are not configured")
        if not request["model"].strip():
            raise OpenAIDirectError("OpenAI model binding is missing")
        check_openai_request_environment()

        first_usage = None
        try:
            async with asyncio.timeout(self.timeout_seconds):
                async with AsyncOpenAI(
                    api_key=self.api_key,
                    base_url=self.base_url,
                    timeout=self.timeout_seconds,
                    max_retries=0,
                    http_client=DefaultAsyncHttpxClient(
                        timeout=self.timeout_seconds, trust_env=False, follow_redirects=False
                    ),
                ) as client:
                    response = await self._request_openai(client, request, tools)
                    if tools is not None:
                        follow_up = await self._openai_tool_follow_up(response, request, tools)
                        if follow_up is not None:
                            request_with_result, first_usage = follow_up
                            response = await self._request_openai(client, request_with_result, tools)
        except TimeoutError:
            raise OpenAIDirectError("OpenAI request exceeded its total timeout") from None
        except APIError as exc:
            detail = type(exc).__name__
            if isinstance(exc, APIStatusError):
                detail += f", HTTP {exc.status_code}"
            raise OpenAIDirectError(f"OpenAI request failed ({detail})") from None
        except (json.JSONDecodeError, UnicodeError):
            raise OpenAIDirectError(MALFORMED_OPENAI_RESPONSE) from None

        content = self._extract_openai_text(response)
        if not content.strip():
            raise OpenAIDirectError("OpenAI did not return completed text")
        if "text" in request:
            try:
                structured_output = load_strict_json(content)
            except (ValueError, RecursionError):
                raise OpenAIDirectError("OpenAI did not return a JSON object") from None
            if not isinstance(structured_output, dict):
                raise OpenAIDirectError("OpenAI did not return a JSON object")
            schema = request["text"]["format"].get("schema")
            if schema is not None and not matches_schema(structured_output, schema):
                raise OpenAIDirectError("OpenAI response did not match the requested schema")
        usage = self._openai_usage(response)
        if tools is not None and tools.called_name is not None:
            usage = combine_usage(first_usage, usage)
        return content, usage, response.model_dump(mode="json")

    async def _request_openai(
        self, client: AsyncOpenAI, request: dict, tools: NativeProviderTools | None,
    ) -> Response:
        if tools is not None:
            tools.provider_requests += 1
        if self._stream_responses:
            return await self._receive_openai_stream(client, request)
        return await client.responses.create(**request)

    @staticmethod
    async def _openai_tool_follow_up(
        response: Response, request: dict, tools: NativeProviderTools,
    ) -> tuple[dict, dict | None] | None:
        if not isinstance(response, Response) or not isinstance(response.output, list):
            raise OpenAIDirectError(MALFORMED_OPENAI_RESPONSE)
        calls = [item for item in response.output if getattr(item, "type", None) == "function_call"]
        if not calls:
            return None
        if (
            response.status != "completed"
            or len(calls) != 1
            or getattr(calls[0], "status", None) not in ("completed", None)
        ):
            raise OpenAIDirectError("OpenAI returned an invalid tool response")
        call = calls[0]
        try:
            arguments = load_strict_json(getattr(call, "arguments", None))
        except (ValueError, TypeError, RecursionError):
            raise OpenAIDirectError("OpenAI returned invalid tool arguments") from None
        # A provider may produce a text preamble before calling the function.
        # Apply the same refusal and payload checks before replaying that context.
        LLMGateway._extract_openai_text(
            response.model_copy(update={"output": [item for item in response.output if item is not call]})
        )
        output_items = [item.model_dump(mode="json", exclude_none=True) for item in response.output]
        usage = LLMGateway._openai_usage(response)
        call_id = getattr(call, "call_id", None)
        result = await tools.execute(getattr(call, "name", None), call_id, arguments)
        follow_up = {
            key: value for key, value in request.items() if key not in {"tools", "parallel_tool_calls"}
        }
        follow_up["input"] = [
            {"role": "user", "content": request["input"]},
            *output_items,
            {"type": "function_call_output", "call_id": call_id, "output": result},
        ]
        return follow_up, usage

    @staticmethod
    def _openai_usage(response: Response) -> dict | None:
        usage = None
        if response.usage is not None:
            input_tokens = getattr(response.usage, "input_tokens", None)
            output_tokens = getattr(response.usage, "output_tokens", None)
            total_tokens = getattr(response.usage, "total_tokens", None)
            if (
                any(type(count) is not int or count < 0 for count in (
                    input_tokens, output_tokens, total_tokens
                ))
                or total_tokens != input_tokens + output_tokens
            ):
                raise OpenAIDirectError("OpenAI returned invalid usage")
            usage = {
                "prompt_tokens": input_tokens,
                "completion_tokens": output_tokens,
                "total_tokens": total_tokens,
            }
        return usage

    @staticmethod
    def _extract_openai_text(response: object) -> str:
        # The SDK permits malformed wire values in otherwise typed responses.
        if not isinstance(response, Response):
            raise OpenAIDirectError(MALFORMED_OPENAI_RESPONSE)
        if response.status != "completed":
            raise OpenAIDirectError("OpenAI did not return completed text")
        if not isinstance(response.output, list):
            raise OpenAIDirectError(MALFORMED_OPENAI_RESPONSE)

        text = []
        for item in response.output:
            item_type = getattr(item, "type", None)
            if item_type == "reasoning":
                continue
            if item_type != "message":
                raise OpenAIDirectError("OpenAI returned an unsupported output item")
            if item.status in ("in_progress", "incomplete"):
                raise OpenAIDirectError("OpenAI did not return completed text")
            if item.status not in (None, "completed"):
                raise OpenAIDirectError(MALFORMED_OPENAI_RESPONSE)
            if not isinstance(item.content, list):
                raise OpenAIDirectError(MALFORMED_OPENAI_RESPONSE)
            for part in item.content:
                part_type = getattr(part, "type", None)
                if part_type == "refusal":
                    raise OpenAIDirectError("OpenAI refused the request")
                if part_type != "output_text" or not isinstance(part.text, str):
                    raise OpenAIDirectError(MALFORMED_OPENAI_RESPONSE)
                text.append(part.text)
        return "".join(text)

    @staticmethod
    async def _receive_openai_stream(client: AsyncOpenAI, request: dict):
        supported_items = {"message", "reasoning"}
        if request.get("tools"):
            supported_items.add("function_call")
        response_id = None
        completed_response = None
        tool_event_seen = False
        async with await client.responses.create(**request) as stream:
            async for event in stream:
                if completed_response is not None:
                    raise OpenAIDirectError("OpenAI stream received an event after completion")
                event_type = getattr(event, "type", None)
                if not isinstance(event_type, str) or not event_type:
                    raise OpenAIDirectError(MALFORMED_OPENAI_RESPONSE)
                if event_type in {"response.created", "response.completed"} and not isinstance(
                    getattr(event, "response", None), Response
                ):
                    raise OpenAIDirectError(MALFORMED_OPENAI_RESPONSE)
                if event_type == "response.created":
                    created_id = event.response.id
                    if response_id is not None or not isinstance(created_id, str) or not created_id.strip():
                        raise OpenAIDirectError("OpenAI stream response identity is invalid")
                    response_id = created_id
                elif event_type == "response.completed":
                    if response_id is None or event.response.id != response_id:
                        raise OpenAIDirectError("OpenAI stream response identity is inconsistent")
                    completed_response = event.response
                elif event_type in {"response.incomplete", "response.failed"}:
                    raise OpenAIDirectError("OpenAI did not return completed text")
                elif event_type == "error":
                    raise OpenAIDirectError("OpenAI stream reported an error")
                elif response_id is None:
                    raise OpenAIDirectError("OpenAI stream began before response creation")
                elif event_type in {"response.output_item.added", "response.output_item.done"}:
                    item_type = getattr(getattr(event, "item", None), "type", None)
                    if item_type not in supported_items:
                        raise OpenAIDirectError("OpenAI returned an unsupported stream output item")
                    tool_event_seen |= item_type == "function_call"
                elif event_type in {"response.refusal.delta", "response.refusal.done"}:
                    raise OpenAIDirectError("OpenAI refused the request")
                elif event_type.startswith("response.function_call_arguments."):
                    if not request.get("tools"):
                        raise OpenAIDirectError("OpenAI returned an unsupported stream output item")
                    tool_event_seen = True
        if completed_response is None:
            raise OpenAIDirectError("OpenAI stream ended before returning a terminal response")
        if tool_event_seen and (
            not isinstance(completed_response.output, list)
            or not any(getattr(item, "type", None) == "function_call" for item in completed_response.output)
        ):
            raise OpenAIDirectError("OpenAI did not complete its streamed tool call")
        return completed_response

    def _append_run_trace(self, run_id: str | None, trace: dict) -> None:
        if not run_id:
            return
        self._run_traces.setdefault(run_id, []).append(trace)

    def consume_run_traces(self, run_id: str | None) -> list[dict]:
        if not run_id:
            return []
        return list(self._run_traces.pop(run_id, []))

    async def generate_text(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        metadata: dict | None = None,
        json_object: bool = False,
        output_schema: dict | None = None,
        tool_registry: ToolRegistry | None = None,
        allowed_tools: list[str] | None = None,
    ) -> str:
        """Generate text through the configured gateway."""

        run_id = str((metadata or {}).get("run_id") or "") or None
        session_id = str((metadata or {}).get("session_id") or "") or None
        provider, base_url = self.provider, self.base_url
        direct = provider == OPENAI_DIRECT
        if direct and model in self._anthropic_model_bindings:
            provider, base_url = ANTHROPIC_DIRECT, ANTHROPIC_API_URL
            request_payload = {
                "model": self._anthropic_model_bindings[model].strip(),
                "max_tokens": self._anthropic_max_output_tokens,
                "temperature": temperature,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_prompt}],
            }
            if self._anthropic_stream_messages:
                request_payload["stream"] = True
            if json_object and output_schema is not None:
                request_payload["output_config"] = {
                    "format": {"type": "json_schema", "schema": output_schema},
                }
            elif json_object:
                request_payload["system"] = f"{system_prompt}\nReturn a JSON object."
        elif provider == OPENAI_DIRECT:
            request_payload = {
                "model": self._model_bindings.get(model, "").strip(),
                "instructions": system_prompt,
                "input": user_prompt,
                "store": False,
            }
            options = self._model_options.get(model)
            if options is not None:
                if options.reasoning_effort is not None:
                    request_payload["reasoning"] = {"effort": options.reasoning_effort}
                if options.max_output_tokens is not None:
                    request_payload["max_output_tokens"] = options.max_output_tokens
                if options.temperature is not None:
                    request_payload["temperature"] = options.temperature
            if self._stream_responses:
                request_payload["stream"] = True
            if json_object:
                request_payload["instructions"] = f"{system_prompt}\nReturn a JSON object."
                response_format = {"type": "json_object"}
                if output_schema is not None:
                    response_format = {
                        "type": "json_schema",
                        "name": "agent_output",
                        "strict": True,
                        "schema": output_schema,
                    }
                request_payload["text"] = {"format": response_format}
        else:
            request_payload = {
                "model": model,
                "temperature": temperature,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }

        native_tools = None
        if direct and tool_registry is not None and allowed_tools:
            actor = str((metadata or {}).get("agent_key") or "agent")
            access = NativeProviderTools(tool_registry, allowed_tools, actor)
            if access.specs:
                native_tools = access
                if provider == ANTHROPIC_DIRECT:
                    request_payload["tools"] = [
                        {"name": spec["name"], "description": spec["description"],
                         "input_schema": spec["parameters"]}
                        for spec in access.specs.values()
                    ]
                    request_payload["tool_choice"] = {"type": "auto", "disable_parallel_tool_use": True}
                else:
                    request_payload["tools"] = [
                        {"type": "function", "strict": True, **spec} for spec in access.specs.values()
                    ]
                    request_payload["parallel_tool_calls"] = False
                    request_payload["include"] = ["reasoning.encrypted_content"]
                    request_payload.setdefault("max_output_tokens", 4096)

        requested_temperature = request_payload.get("temperature")

        await persist_runtime_log(
            level="info",
            scope="llm-gateway",
            event="llm_completion_requested",
            message=f"Requested LLM completion for model {model}",
            context={
                "provider": provider,
                "base_url": base_url,
                "model": model,
                "temperature": requested_temperature,
                "metadata": metadata or {},
                "request": request_payload,
                "system_prompt": system_prompt,
                "user_prompt": user_prompt,
            },
            full_context=True,
        )
        await persist_run_audit_log(
            run_id=run_id,
            session_id=session_id,
            actor="llm-gateway",
            event_type="llm.completion_requested",
            message=f"Requested LLM completion for model {model}",
            payload={
                "provider": provider,
                "base_url": base_url,
                "model": model,
                "temperature": requested_temperature,
                "metadata": metadata or {},
                "request": request_payload,
            },
        )
        self._append_run_trace(
            run_id,
            {
                "event_type": "llm.completion_requested",
                "actor": "llm-gateway",
                "message": f"Requested LLM completion for model {model}",
                "payload": {
                    "provider": provider,
                    "base_url": base_url,
                    "model": model,
                    "temperature": requested_temperature,
                    "metadata": metadata or {},
                    "request": request_payload,
                },
            },
        )
        logger.info(
            "llm_gateway.request",
            provider=provider,
            model=model,
            metadata=metadata or {},
            request=request_payload,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
        )
        model_attribution = {}
        try:
            if direct:
                if provider == ANTHROPIC_DIRECT:
                    if model in self._model_bindings:
                        raise DirectProviderError("Model alias has multiple direct provider bindings")
                    content, usage_payload, response_payload = await complete_anthropic(
                        request_payload,
                        api_key=self._anthropic_api_key,
                        timeout_seconds=self._anthropic_timeout_seconds,
                        json_object=json_object,
                        tools=native_tools,
                    )
                else:
                    content, usage_payload, response_payload = await self._complete_openai(
                        request_payload, native_tools,
                    )
                logged_usage = usage_payload
                model_attribution = {
                    "requested_provider_model": request_payload["model"],
                    "reported_provider_model": response_payload.get("model"),
                }
                if native_tools is not None:
                    model_attribution.update(native_tools.audit())
            else:
                response = await self._client.chat.completions.create(**request_payload)
                content = response.choices[0].message.content or ""
                logged_usage = getattr(response, "usage", None)
                usage_payload = _json_safe(logged_usage)
                response_payload = (
                    response.model_dump(mode="json") if hasattr(response, "model_dump") else None
                )
        except (Exception, asyncio.CancelledError) as exc:
            cancelled = isinstance(exc, asyncio.CancelledError)
            if cancelled and not direct:
                raise
            outcome = "cancelled" if cancelled else "failed"
            message = f"LLM completion {outcome} for model {model}"
            provider_name = "Anthropic" if provider == ANTHROPIC_DIRECT else "OpenAI"
            error = f"{provider_name} request cancelled" if cancelled else str(exc)
            tool_audit = native_tools.audit() if native_tools is not None else {}
            await persist_runtime_log(
                level="info" if cancelled else "error",
                scope="llm-gateway",
                event=f"llm_completion_{outcome}",
                message=message,
                context={
                    "provider": provider,
                    "base_url": base_url,
                    "model": model,
                    "temperature": requested_temperature,
                    "metadata": metadata or {},
                    "request": request_payload,
                    "system_prompt": system_prompt,
                    "user_prompt": user_prompt,
                    "error": error,
                    **tool_audit,
                },
                full_context=True,
            )
            await persist_run_audit_log(
                run_id=run_id,
                session_id=session_id,
                actor="llm-gateway",
                event_type=f"llm.completion_{outcome}",
                message=message,
                payload={
                    "provider": provider,
                    "base_url": base_url,
                    "model": model,
                    "temperature": requested_temperature,
                    "metadata": metadata or {},
                    "request": request_payload,
                    "error": error,
                    **tool_audit,
                },
            )
            self._append_run_trace(
                run_id,
                {
                    "event_type": f"llm.completion_{outcome}",
                    "actor": "llm-gateway",
                    "message": message,
                    "payload": {
                        "provider": provider,
                        "base_url": base_url,
                        "model": model,
                        "temperature": requested_temperature,
                        "metadata": metadata or {},
                        "request": request_payload,
                        "error": error,
                        **tool_audit,
                    },
                },
            )
            raise
        logger.info(
            "llm_gateway.response",
            provider=provider,
            model=model,
            usage=logged_usage,
            **model_attribution,
            metadata=metadata or {},
            response_content=content,
            response=response_payload,
        )
        await persist_runtime_log(
            level="info",
            scope="llm-gateway",
            event="llm_completion_succeeded",
            message=f"LLM completion succeeded for model {model}",
            context={
                "provider": provider,
                "base_url": base_url,
                "model": model,
                "temperature": requested_temperature,
                "metadata": metadata or {},
                "request": request_payload,
                "usage": usage_payload,
                **model_attribution,
                "response_content": content,
                "response": response_payload,
            },
            full_context=True,
        )
        await persist_run_audit_log(
            run_id=run_id,
            session_id=session_id,
            actor="llm-gateway",
            event_type="llm.completion_succeeded",
            message=f"LLM completion succeeded for model {model}",
            payload={
                "provider": provider,
                "base_url": base_url,
                "model": model,
                "temperature": requested_temperature,
                "metadata": metadata or {},
                "request": request_payload,
                "response": response_payload,
                "response_content": content,
                "usage": usage_payload,
                **model_attribution,
            },
        )
        self._append_run_trace(
            run_id,
            {
                "event_type": "llm.completion_succeeded",
                "actor": "llm-gateway",
                "message": f"LLM completion succeeded for model {model}",
                "payload": {
                    "provider": provider,
                    "base_url": base_url,
                    "model": model,
                    "temperature": requested_temperature,
                    "metadata": metadata or {},
                    "request": request_payload,
                    "response": response_payload,
                    "response_content": content,
                    "usage": usage_payload,
                    **model_attribution,
                },
            },
        )
        return content
