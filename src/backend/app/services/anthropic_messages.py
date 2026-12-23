"""Bounded text completion using the Anthropic Messages API."""

import asyncio
from collections.abc import Iterator

import httpx
from httpx import AsyncClient

from app.services.native_provider_tools import NativeProviderTools, combine_usage
from app.services.provider_errors import DirectProviderError
from app.services.provider_json import load_strict_json, matches_schema

ANTHROPIC_DIRECT = "anthropic_direct"
ANTHROPIC_API_URL = "https://api.anthropic.com/v1"
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
TOKEN_COUNTERS = (
    "input_tokens",
    "output_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
)


def _message_events(body: bytearray) -> Iterator[dict]:
    wire = body.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    *frames, remainder = wire.split("\n\n")
    for frame in frames:
        fields = [line.partition(":") for line in frame.split("\n")]
        names = [value.lstrip(" ") for field, _, value in fields if field == "event"]
        data = "\n".join(value.removeprefix(" ") for field, _, value in fields if field == "data")
        if not names and not data:
            continue
        event = load_strict_json(data)
        if not isinstance(event, dict) or names != [event.get("type")]:
            raise ValueError("Invalid event envelope")
        yield event
    if remainder.strip():
        raise ValueError("Incomplete event frame")


def _assemble_stream(body: bytearray, *, allow_tools: bool = False) -> dict:
    message = None
    content = []
    block = None
    fragments = []
    stop_received = False
    message_stopped = False
    try:
        for event in _message_events(body):
            kind = event["type"]
            if message_stopped:
                raise ValueError("Unexpected event after message stop")
            if kind == "ping":
                continue
            if kind == "error":
                raise DirectProviderError("Anthropic reported a stream error")
            if kind == "message_start" and message is None:
                message = event["message"]
                if not isinstance(message, dict) or message.get("content") != []:
                    raise ValueError("Invalid initial message")
                if not isinstance(message.get("usage"), dict) or message.get("stop_reason") is not None:
                    raise ValueError("Invalid initial message state")
                _validate_cumulative_usage({}, message["usage"])
                continue
            if message is None:
                raise ValueError("Missing initial message")

            if kind == "message_stop" and stop_received and block is None:
                message_stopped = True
                continue
            if stop_received:
                raise ValueError("Unexpected event after terminal message delta")
            if kind == "message_delta" and block is None:
                delta = event["delta"]
                if not isinstance(delta, dict):
                    raise ValueError("Invalid message delta")
                stop_reason = delta.get("stop_reason")
                if stop_reason is not None:
                    if not isinstance(stop_reason, str):
                        raise ValueError("Invalid stop reason")
                    stop_received = True
                    message["stop_reason"] = stop_reason
                if "stop_sequence" in delta:
                    message["stop_sequence"] = delta["stop_sequence"]
                usage = event.get("usage", {})
                if not isinstance(usage, dict) or (stop_reason is not None and "output_tokens" not in usage):
                    raise ValueError("Invalid usage delta")
                _validate_cumulative_usage(message["usage"], usage)
                message["usage"].update(usage)
                continue

            index = event.get("index")
            if type(index) is not int or index != len(content):
                raise ValueError("Unexpected content index")
            if kind == "content_block_start" and block is None:
                initial = event["content_block"]
                kind = initial.get("type")
                if kind == "text" and isinstance(initial.get("text"), str):
                    fragments = [initial["text"]]
                elif allow_tools and kind == "tool_use" and initial.get("input") == {}:
                    fragments = []
                else:
                    raise ValueError("Unsupported content block")
                block = initial
            elif kind == "content_block_delta" and block is not None:
                delta = event["delta"]
                delta_type, field = (
                    ("text_delta", "text") if block["type"] == "text" else ("input_json_delta", "partial_json")
                )
                if delta.get("type") != delta_type or not isinstance(delta.get(field), str):
                    raise ValueError("Unsupported content delta")
                fragments.append(delta[field])
            elif kind == "content_block_stop" and block is not None:
                if block["type"] == "text":
                    block["text"] = "".join(fragments)
                else:
                    block["input"] = load_strict_json("".join(fragments))
                content.append(block)
                block = None
            else:
                raise ValueError("Unexpected stream event")
    except (AttributeError, KeyError, ValueError, RecursionError):
        raise DirectProviderError("Anthropic returned an invalid stream") from None
    if not message_stopped:
        raise DirectProviderError("Anthropic stream ended before completion")
    message["content"] = content
    return message


def _validate_cumulative_usage(previous: dict, update: dict) -> None:
    for key in TOKEN_COUNTERS:
        if key not in update:
            continue
        count = update[key]
        prior = previous.get(key)
        if count is None and key.startswith("cache_") and prior is None:
            continue
        if type(count) is not int or count < (prior if prior is not None else 0):
            raise ValueError("Invalid cumulative token count")


async def _request_anthropic(
    client: AsyncClient, request: dict, api_key: str, *, allow_tools: bool,
) -> dict:
    async with client.stream(
        "POST",
        f"{ANTHROPIC_API_URL}/messages",
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "accept-encoding": "identity",
        },
        json=request,
    ) as response:
        response.raise_for_status()
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            raise DirectProviderError("Anthropic returned an unsupported content encoding")
        streaming = request.get("stream") is True
        content_type = response.headers.get("content-type", "").partition(";")[0]
        if streaming and content_type.strip().lower() != "text/event-stream":
            raise DirectProviderError("Anthropic returned an invalid stream content type")
        body = bytearray()
        async for chunk in response.aiter_bytes():
            if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                raise DirectProviderError("Anthropic response exceeded its size limit")
            body.extend(chunk)
    return _assemble_stream(body, allow_tools=allow_tools) if streaming else load_strict_json(body)


def _validate_message(payload: object) -> None:
    if (
        not isinstance(payload, dict)
        or payload.get("type") != "message"
        or payload.get("role") != "assistant"
        or not isinstance(payload.get("content"), list)
    ):
        raise DirectProviderError("Anthropic did not return completed text")


async def _anthropic_tool_follow_up(
    payload: dict, request: dict, tools: NativeProviderTools,
) -> dict:
    calls = [block for block in payload["content"]
             if isinstance(block, dict) and block.get("type") == "tool_use"]
    if len(calls) != 1 or any(
        not isinstance(block, dict)
        or (block.get("type") != "tool_use"
            and (block.get("type") != "text" or not isinstance(block.get("text"), str)))
        for block in payload["content"]
    ):
        raise DirectProviderError("Anthropic returned an invalid tool response")
    call = calls[0]
    result = await tools.execute(call.get("name"), call.get("id"), call.get("input"))
    return {
        **request,
        "tool_choice": {"type": "none"},
        "messages": [
            *request["messages"],
            {"role": "assistant", "content": payload["content"]},
            {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": call["id"], "content": result},
            ]},
        ],
    }


async def complete_anthropic(
    request: dict, *, api_key: str, timeout_seconds: float, json_object: bool,
    tools: NativeProviderTools | None = None,
) -> tuple[str, dict | None, dict]:
    if not api_key.strip():
        raise DirectProviderError("Anthropic direct credentials are not configured")
    if not request["model"].strip():
        raise DirectProviderError("Anthropic model binding is missing")

    first_usage = None
    try:
        async with asyncio.timeout(timeout_seconds):
            async with AsyncClient(
                timeout=timeout_seconds, trust_env=False, follow_redirects=False,
            ) as client:
                if tools is not None:
                    tools.provider_requests += 1
                payload = await _request_anthropic(client, request, api_key, allow_tools=tools is not None)
                _validate_message(payload)
                if tools is not None and payload.get("stop_reason") == "tool_use":
                    first_usage = _anthropic_usage(payload)
                    follow_up = await _anthropic_tool_follow_up(payload, request, tools)
                    tools.provider_requests += 1
                    payload = await _request_anthropic(client, follow_up, api_key, allow_tools=False)
                    _validate_message(payload)
    except (TimeoutError, httpx.TimeoutException):
        raise DirectProviderError("Anthropic request exceeded its timeout") from None
    except httpx.HTTPStatusError as exc:
        status_code = exc.response.status_code
        raise DirectProviderError(f"Anthropic request failed (HTTP {status_code})") from None
    except httpx.HTTPError:
        raise DirectProviderError("Anthropic request failed (transport error)") from None
    except (ValueError, RecursionError):
        raise DirectProviderError("Anthropic returned invalid JSON") from None

    if payload.get("stop_reason") != "end_turn":
        raise DirectProviderError("Anthropic did not return completed text")
    content = []
    for item in payload["content"]:
        if (
            not isinstance(item, dict)
            or item.get("type") != "text"
            or not isinstance(item.get("text"), str)
        ):
            raise DirectProviderError("Anthropic returned an unsupported output item")
        content.append(item["text"])
    text = "".join(content)
    if not text.strip():
        raise DirectProviderError("Anthropic did not return completed text")

    if json_object:
        try:
            structured_output = load_strict_json(text)
        except (ValueError, RecursionError):
            raise DirectProviderError("Anthropic did not return a JSON object") from None
        if not isinstance(structured_output, dict):
            raise DirectProviderError("Anthropic did not return a JSON object")

        schema = request.get("output_config", {}).get("format", {}).get("schema")
        if schema is not None and not matches_schema(structured_output, schema):
            raise DirectProviderError("Anthropic response did not match the requested schema")

    usage = _anthropic_usage(payload)
    if first_usage is not None:
        usage = combine_usage(first_usage, usage)
    return text, usage, payload


def _anthropic_usage(payload: dict) -> dict:
    raw_usage = payload.get("usage")
    if not isinstance(raw_usage, dict):
        raise DirectProviderError("Anthropic returned invalid usage")
    input_tokens = raw_usage.get("input_tokens")
    output_tokens = raw_usage.get("output_tokens")
    cache_tokens = (
        raw_usage.get("cache_read_input_tokens"),
        raw_usage.get("cache_creation_input_tokens"),
    )
    counts = [input_tokens, output_tokens, *(value for value in cache_tokens if value is not None)]
    if any(type(value) is not int or value < 0 for value in counts):
        raise DirectProviderError("Anthropic returned invalid usage")
    prompt_tokens = sum(counts) - output_tokens
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": output_tokens,
        "total_tokens": prompt_tokens + output_tokens,
    }
