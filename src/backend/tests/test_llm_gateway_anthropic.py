"""Contract coverage for Anthropic Messages within the direct gateway."""

import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from app.api.deps import build_llm_gateway
from app.config.settings import Settings
from app.services import anthropic_messages
from app.services import llm_gateway as gateway_module


@pytest.fixture
def direct_gateway(monkeypatch, request):
    requests = []
    replies = []
    audit_log = AsyncMock()
    client_settings = []

    async def respond(request):
        requests.append(request)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if callable(reply):
            return await reply()
        return reply

    def build_client(**kwargs):
        client_settings.append(kwargs)
        return httpx.AsyncClient(**kwargs, transport=httpx.MockTransport(respond))

    monkeypatch.setattr(anthropic_messages, "AsyncClient", build_client)
    monkeypatch.setattr(gateway_module, "DefaultAsyncHttpxClient", build_client)
    monkeypatch.setattr(gateway_module, "persist_runtime_log", AsyncMock())
    monkeypatch.setattr(gateway_module, "persist_run_audit_log", audit_log)
    config = getattr(request, "param", {})
    settings = Settings(
        _env_file=None,
        HELMOS_LLM_GATEWAY_PROVIDER="openai_direct",
        HELMOS_OPENAI_API_KEY="openai-unit-test-key",
        HELMOS_OPENAI_MODEL_BINDINGS=config.get(
            "openai_model_bindings", {"helmos-default": "openai-test-model"},
        ),
        HELMOS_ANTHROPIC_API_KEY=config.get("key", "claude-unit-test-key"),
        HELMOS_ANTHROPIC_MODEL_BINDINGS={"helmos-research": "claude-test-model"},
        HELMOS_ANTHROPIC_MAX_OUTPUT_TOKENS=512,
        HELMOS_ANTHROPIC_TIMEOUT_SECONDS=config.get("timeout_seconds", 60),
        HELMOS_ANTHROPIC_STREAM_MESSAGES=config.get("stream", False),
    )
    return build_llm_gateway(settings), requests, replies, audit_log, client_settings


def response(**overrides):
    return httpx.Response(200, json={
        "type": "message",
        "role": "assistant",
        "stop_reason": "end_turn",
        "model": "claude-reported-model",
        "content": [{"type": "text", "text": "first"}, {"type": "text", "text": " second"}],
        "usage": {
            "input_tokens": 10,
            "cache_read_input_tokens": 5,
            "cache_creation_input_tokens": 3,
            "output_tokens": 2,
        },
        **overrides,
    })


@pytest.mark.asyncio
async def test_research_alias_uses_messages_and_audits_actual_provider(direct_gateway):
    gateway, requests, replies, audit, client_settings = direct_gateway
    replies.extend([
        response(),
        httpx.Response(200, json={
            "status": "completed",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": "OpenAI"}]}],
        }),
    ])
    common = {"system_prompt": "System", "user_prompt": "Research", "temperature": 0.3}
    assert (await gateway.generate_text(
        model="helmos-research", metadata={"run_id": "test-run"}, **common,
    )) == "first second"
    trace = gateway.consume_run_traces("test-run")
    for payload in (trace[-1]["payload"], audit.await_args.kwargs["payload"]):
        assert payload["model"] == "helmos-research"
        assert payload["provider"] == "anthropic_direct"
        assert payload["base_url"] == "https://api.anthropic.com/v1"
        assert payload["temperature"] == 0.3
        assert payload["requested_provider_model"] == "claude-test-model"
        assert payload["reported_provider_model"] == "claude-reported-model"
        assert payload["usage"] == {
            "prompt_tokens": 18, "completion_tokens": 2, "total_tokens": 20,
        }
        assert "unit-test-key" not in repr(payload)
    assert (await gateway.generate_text(model="helmos-default", **common)) == "OpenAI"

    request, openai_request = requests
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["x-api-key"] == "claude-unit-test-key"
    assert request.headers["anthropic-version"] == "2023-06-01"
    assert "authorization" not in request.headers
    assert json.loads(request.content) == {
        "model": "claude-test-model",
        "max_tokens": 512,
        "temperature": 0.3,
        "system": "System",
        "messages": [{"role": "user", "content": "Research"}],
    }
    assert str(openai_request.url) == "https://api.openai.com/v1/responses"
    assert "x-api-key" not in openai_request.headers
    assert client_settings[0]["trust_env"] is False
    assert client_settings[0]["follow_redirects"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("reply, error", [
    (response(stop_reason="max_tokens"), "Anthropic did not return completed text"),
    (response(stop_reason="refusal"), "Anthropic did not return completed text"),
    (response(content=[{"type": "tool_use", "name": "unregistered"}]), "unsupported output item"),
    (response(usage={"input_tokens": True, "output_tokens": 2}), "invalid usage"),
    (httpx.Response(401, json={"error": "private provider detail"}), "Anthropic request failed"),
    (httpx.Response(307, headers={"location": "https://unapproved.example"}), "Anthropic request failed"),
])
async def test_invalid_anthropic_reply_is_never_replayed_or_reported_as_success(
    direct_gateway, reply, error
):
    gateway, requests, replies, audit, _ = direct_gateway
    replies.append(reply)

    with pytest.raises(RuntimeError, match=error):
        await gateway.generate_text(
            model="helmos-research", system_prompt="System", user_prompt="Research",
        )
    assert len(requests) == 1
    assert audit.await_args.kwargs["event_type"] == "llm.completion_failed"
    assert "private provider detail" not in str(audit.await_args)


@pytest.mark.parametrize("direct_gateway", [{"key": ""}], indirect=True)
@pytest.mark.asyncio
async def test_missing_anthropic_credential_fails_before_network(direct_gateway):
    gateway, requests, _, audit, _ = direct_gateway
    with pytest.raises(RuntimeError, match="Anthropic direct credentials"):
        await gateway.generate_text(
            model="helmos-research", system_prompt="System", user_prompt="Research",
        )
    assert requests == []
    assert audit.await_args.kwargs["event_type"] == "llm.completion_failed"


@pytest.mark.asyncio
async def test_cancellation_preserves_terminal_anthropic_audit(direct_gateway):
    gateway, requests, replies, audit, _ = direct_gateway
    received = asyncio.Event()
    closed = asyncio.Event()

    async def wait_for_cancellation():
        received.set()
        try:
            await asyncio.Event().wait()
        finally:
            closed.set()

    replies.append(wait_for_cancellation)
    task = asyncio.create_task(gateway.generate_text(
        model="helmos-research", system_prompt="System", user_prompt="Research",
    ))
    await asyncio.wait_for(received.wait(), timeout=1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert closed.is_set()
    assert len(requests) == 1
    assert audit.await_args.kwargs["event_type"] == "llm.completion_cancelled"
    assert audit.await_args.kwargs["payload"]["error"] == "Anthropic request cancelled"


@pytest.mark.parametrize(
    "direct_gateway", [{"openai_model_bindings": {"helmos-research": "conflict"}}], indirect=True,
)
@pytest.mark.asyncio
async def test_conflicting_model_alias_denies_dispatch_and_audits_failure(direct_gateway):
    gateway, requests, _, audit, _ = direct_gateway
    with pytest.raises(RuntimeError, match="multiple direct provider bindings"):
        await gateway.generate_text(
            model="helmos-research", system_prompt="System", user_prompt="Research",
        )
    assert requests == []
    assert audit.await_args.kwargs["event_type"] == "llm.completion_failed"


@pytest.mark.parametrize("direct_gateway", [{"timeout_seconds": 0.02}], indirect=True)
@pytest.mark.asyncio
async def test_anthropic_request_deadline_closes_request_without_replay(direct_gateway):
    gateway, requests, replies, audit, _ = direct_gateway
    closed = asyncio.Event()

    async def stalled_request():
        try:
            await asyncio.Event().wait()
        finally:
            closed.set()

    replies.append(stalled_request)
    with pytest.raises(RuntimeError, match="Anthropic request exceeded its timeout"):
        await gateway.generate_text(
            model="helmos-research", system_prompt="System", user_prompt="Research",
        )
    assert closed.is_set()
    assert len(requests) == 1
    assert audit.await_args.kwargs["event_type"] == "llm.completion_failed"


@pytest.mark.parametrize("text", ["plain text", "[]", '{"count": NaN}', '{"x": 1, "x": 2}'])
@pytest.mark.asyncio
async def test_prompt_guided_json_rejects_invalid_objects_before_success(direct_gateway, text):
    gateway, _, replies, audit, _ = direct_gateway
    replies.append(response(content=[{"type": "text", "text": text}]))

    with pytest.raises(RuntimeError, match="Anthropic did not return a JSON object"):
        await gateway.generate_text(
            model="helmos-research", system_prompt="System", user_prompt="Research",
            json_object=True,
        )

    assert audit.await_args.kwargs["event_type"] == "llm.completion_failed"


@pytest.mark.asyncio
async def test_json_object_prompt_and_nullable_cache_counters(direct_gateway):
    gateway, requests, replies, audit, _ = direct_gateway
    replies.append(response(
        content=[{"type": "text", "text": '{"ok": true}'}],
        usage={
            "input_tokens": 10, "output_tokens": 2,
            "cache_read_input_tokens": None, "cache_creation_input_tokens": None,
        },
    ))
    assert await gateway.generate_text(
        model="helmos-research", system_prompt="System", user_prompt="Research", json_object=True,
    ) == '{"ok": true}'
    assert json.loads(requests[0].content)["system"] == "System\nReturn a JSON object."
    assert audit.await_args.kwargs["payload"]["usage"] == {
        "prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("text, succeeds", [
    ('{"ok": true}', True),
    ('[]', False),
    ('bad JSON', False),
    ('{"ok": NaN}', False),
    ('{"ok": Infinity}', False),
    ('{"ok": -Infinity}', False),
    ('{"ok": false, "ok": true}', False),
    ('{"nested": {"allow": false, "allow": true}}', False),
])
async def test_anthropic_strict_json_uses_native_schema_and_rejects_non_objects(
    direct_gateway, text, succeeds,
):
    gateway, requests, replies, audit, _ = direct_gateway
    replies.append(response(content=[{"type": "text", "text": text}]))
    schema = {
        "type": "object",
        "properties": {"ok": {"type": "boolean"}},
        "required": ["ok"],
        "additionalProperties": False,
    }
    call = gateway.generate_text(
        model="helmos-research", system_prompt="System", user_prompt="Research",
        json_object=True, output_schema=schema,
    )
    if succeeds:
        assert await call == text
    else:
        with pytest.raises(RuntimeError, match="Anthropic did not return a JSON object"):
            await call
        assert audit.await_args.kwargs["event_type"] == "llm.completion_failed"
    assert len(requests) == 1
    body = json.loads(requests[0].content)
    assert body["system"] == "System"
    assert body["output_config"] == {"format": {"type": "json_schema", "schema": schema}}


@pytest.mark.asyncio
async def test_anthropic_oversize_response_is_closed_before_reading_the_rest(
    direct_gateway, monkeypatch,
):
    gateway, requests, replies, audit, _ = direct_gateway
    monkeypatch.setattr(anthropic_messages, "MAX_RESPONSE_BYTES", 64, raising=False)

    class OversizeBody(httpx.AsyncByteStream):
        closed = False
        chunks = 0

        async def __aiter__(self):
            for chunk in (b"x" * 40, b"y" * 40, b"z" * 40):
                self.chunks += 1
                yield chunk

        async def aclose(self):
            self.closed = True

    body = OversizeBody()
    replies.append(httpx.Response(200, stream=body))

    with pytest.raises(RuntimeError, match="Anthropic response exceeded its size limit"):
        await gateway.generate_text(
            model="helmos-research", system_prompt="System", user_prompt="Research",
        )
    assert body.closed
    assert body.chunks == 2
    assert len(requests) == 1
    assert audit.await_args.kwargs["event_type"] == "llm.completion_failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [
    b'{"type":"message","stop_reason":"refusal","stop_reason":"end_turn"}',
    b'{"type":NaN}',
])
async def test_anthropic_invalid_envelope_is_a_typed_protocol_error(direct_gateway, body):
    gateway, requests, replies, audit, _ = direct_gateway
    replies.append(httpx.Response(200, content=body))

    with pytest.raises(RuntimeError, match="Anthropic returned invalid JSON"):
        await gateway.generate_text(model="helmos-research", system_prompt="System", user_prompt="Research")
    assert len(requests) == 1
    assert audit.await_args.kwargs["event_type"] == "llm.completion_failed"


def message_events():
    initial = response(content=[], stop_reason=None).json()
    initial["usage"]["output_tokens"] = 0
    return [
        {"type": "message_start", "message": initial},
        {"type": "ping"},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "héllo"}},
        {"type": "content_block_stop", "index": 0},
        {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 2}},
        {"type": "message_stop"},
    ]


def event_stream(events):
    body = "".join(
        f"event: {event['type']}\r\ndata: {json.dumps(event, ensure_ascii=False)}\r\n\r\n"
        for event in events
    ).encode()
    return httpx.Response(200, headers={"content-type": "text/event-stream; charset=utf-8"}, content=body)


@pytest.mark.parametrize("direct_gateway", [{"stream": True}], indirect=True)
@pytest.mark.asyncio
async def test_anthropic_stream_returns_terminal_text_and_usage(direct_gateway):
    gateway, requests, replies, audit, _ = direct_gateway
    replies.append(event_stream(message_events()))

    assert await gateway.generate_text(
        model="helmos-research", system_prompt="System", user_prompt="Research",
    ) == "héllo"
    assert json.loads(requests[0].content)["stream"] is True
    payload = audit.await_args.kwargs["payload"]
    assert payload["usage"] == {"prompt_tokens": 18, "completion_tokens": 2, "total_tokens": 20}
    assert payload["reported_provider_model"] == "claude-reported-model"


@pytest.mark.parametrize("direct_gateway", [{"stream": True}], indirect=True)
@pytest.mark.parametrize("failure", [
    "disconnect", "upstream_error", "open_block", "unsupported_delta",
    "error_after_stop", "second_stop", "incomplete_after_stop",
])
@pytest.mark.asyncio
async def test_anthropic_stream_failure_never_commits_partial_text(direct_gateway, failure):
    gateway, requests, replies, audit, _ = direct_gateway
    events = message_events()
    if failure == "disconnect":
        events.pop()
    elif failure == "upstream_error":
        events[-1] = {"type": "error", "error": {"message": "provider-only details"}}
    elif failure == "open_block":
        del events[4]
    elif failure == "unsupported_delta":
        events[3]["delta"]["type"] = "input_json_delta"
    elif failure == "error_after_stop":
        events.append({"type": "error", "error": {"message": "provider-only details"}})
    elif failure == "second_stop":
        events.append({"type": "message_stop"})
    response = event_stream(events)
    if failure == "incomplete_after_stop":
        response = httpx.Response(
            200, headers=response.headers, content=response.content + b"event: error\n",
        )
    replies.append(response)

    with pytest.raises(RuntimeError, match="Anthropic.*stream"):
        await gateway.generate_text(
            model="helmos-research", system_prompt="System", user_prompt="Research",
        )
    assert len(requests) == 1
    assert audit.await_args.kwargs["event_type"] == "llm.completion_failed"
    assert "provider-only details" not in repr(audit.await_args)

@pytest.mark.parametrize("direct_gateway", [{"stream": True}], indirect=True)
@pytest.mark.parametrize("usage_snapshots", [
    [{"output_tokens": 9}, {"output_tokens": 2}],
    [{"output_tokens": True}, {"output_tokens": 2}],
    [{"input_tokens": 0, "output_tokens": 2}],
    [{}],
])
@pytest.mark.asyncio
async def test_anthropic_stream_requires_valid_cumulative_completion_usage(
    direct_gateway, usage_snapshots,
):
    gateway, requests, replies, audit, _ = direct_gateway
    events = message_events()
    terminal = events[-2]
    terminal["usage"] = usage_snapshots[-1]
    for usage in usage_snapshots[:-1]:
        events.insert(-2, {"type": "message_delta", "delta": {}, "usage": usage})
    replies.append(event_stream(events))

    with pytest.raises(RuntimeError, match="Anthropic.*stream"):
        await gateway.generate_text(
            model="helmos-research", system_prompt="System", user_prompt="Research",
        )
    assert len(requests) == 1
    assert audit.await_args.kwargs["event_type"] == "llm.completion_failed"


@pytest.mark.parametrize("direct_gateway", [{"stream": True}], indirect=True)
@pytest.mark.asyncio
async def test_anthropic_stream_cannot_change_usage_after_terminal_delta(direct_gateway):
    gateway, requests, replies, audit, _ = direct_gateway
    events = message_events()
    events.insert(-1, {"type": "message_delta", "delta": {}, "usage": {"output_tokens": 99}})
    replies.append(event_stream(events))

    with pytest.raises(RuntimeError, match="Anthropic.*stream"):
        await gateway.generate_text(
            model="helmos-research", system_prompt="System", user_prompt="Research",
        )
    assert len(requests) == 1
    assert audit.await_args.kwargs["event_type"] == "llm.completion_failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ['{}', '{"answer": false}', '{"answer": "ok", "extra": 1}'])
async def test_anthropic_rejects_json_that_fails_the_requested_schema(direct_gateway, text):
    gateway, _, replies, audit, _ = direct_gateway
    replies.append(response(content=[{"type": "text", "text": text}]))

    schema = {
        "type": "object",
        "properties": {"answer": {"type": "string"}},
        "required": ["answer"],
        "additionalProperties": False,
    }

    with pytest.raises(RuntimeError, match="Anthropic response did not match the requested schema"):
        await gateway.generate_text(
            model="helmos-research", system_prompt="System", user_prompt="User",
            json_object=True, output_schema=schema, metadata={"run_id": "schema-mismatch"},
        )
    assert audit.await_args.kwargs["event_type"] == "llm.completion_failed"
    failure = audit.await_args.kwargs["payload"]
    assert text not in failure["error"]
    assert "response" not in failure
    assert "usage" not in failure


@pytest.mark.parametrize("direct_gateway", [{}, {"stream": True}], indirect=True)
@pytest.mark.asyncio
async def test_claude_registered_tool_round_trip(direct_gateway):
    from app.api.deps import build_tool_registry

    gateway, requests, replies, audit, _ = direct_gateway
    tool_use = {"type": "tool_use", "id": "tool_1", "name": "calculate_percentage",
                "input": {"part": 13, "whole": 40}}
    if gateway._anthropic_stream_messages:
        tool_events, text_events = message_events(), message_events()
        tool_events[2]["content_block"] = {**tool_use, "input": {}}
        tool_events[3]["delta"] = {"type": "input_json_delta", "partial_json": '{"part":13,'}
        tool_events.insert(4, {
            "type": "content_block_delta", "index": 0,
            "delta": {"type": "input_json_delta", "partial_json": '"whole":40}'},
        })
        tool_events[-2]["delta"]["stop_reason"] = "tool_use"
        text_events[3]["delta"]["text"] = "32.5%"
        replies.extend([event_stream(tool_events), event_stream(text_events)])
    else:
        replies.extend([response(stop_reason="tool_use", content=[tool_use]),
                        response(content=[{"type": "text", "text": "32.5%"}])])
    assert await gateway.generate_text(
        model="helmos-research", system_prompt="Use the available tool.", user_prompt="13 of 40",
        metadata={"run_id": "native-round-trip", "agent_key": "synthetic"},
        tool_registry=build_tool_registry(), allowed_tools=["calculate_percentage"],
    ) == "32.5%"
    first, follow_up = [json.loads(request.content) for request in requests]
    assert first["tools"][0]["name"] == "calculate_percentage"
    assert follow_up["tool_choice"] == {"type": "none"}
    assert follow_up["messages"][-2:] == [
        {"role": "assistant", "content": [tool_use]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "tool_1",
                                      "content": '{"percentage":32.5}'}]},
    ]
    assert audit.await_args.kwargs["payload"]["usage"]["total_tokens"] == 40
