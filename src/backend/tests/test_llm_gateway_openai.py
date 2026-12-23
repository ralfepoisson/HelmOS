"""Contract coverage for the opt-in OpenAI Responses transport."""

import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from pydantic import ValidationError

from app.api.deps import build_llm_gateway
from app.config.settings import Settings
from app.services import llm_gateway as gateway_module


def completed_stream(response: dict) -> str:
    events = [
        {"type": "response.created", "response": {"id": "resp_test"}},
        {"type": "response.completed", "response": {"id": "resp_test", **response}},
    ]
    return "".join(f"data: {json.dumps(event)}\n\n" for event in events)


@pytest.fixture
def direct_gateway(monkeypatch, request):
    options = getattr(request, "param", False)
    if isinstance(options, dict):
        monkeypatch.setenv("HELMOS_OPENAI_MODEL_OPTIONS", json.dumps(options))
    elif options:
        monkeypatch.setenv("HELMOS_OPENAI_STREAM_RESPONSES", "true")
    requests = []
    replies = []
    runtime_log = AsyncMock()
    audit_log = AsyncMock()

    def respond(request):
        requests.append(request)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def build_client(**kwargs):
        return httpx.AsyncClient(**kwargs, transport=httpx.MockTransport(respond))

    monkeypatch.setattr(gateway_module, "DefaultAsyncHttpxClient", build_client)
    monkeypatch.setattr(gateway_module, "persist_runtime_log", runtime_log)
    monkeypatch.setattr(gateway_module, "persist_run_audit_log", audit_log)
    settings = Settings(
        _env_file=None,
        HELMOS_LLM_GATEWAY_PROVIDER="openai_direct",
        HELMOS_OPENAI_API_KEY="test-key",
        HELMOS_OPENAI_MODEL_BINDINGS={
            "helmos-default": "configured-default",
            "helmos-supervisor": "configured-supervisor",
        },
    )
    return build_llm_gateway(settings), requests, replies, audit_log


@pytest.mark.asyncio
async def test_dispatches_configured_model_to_responses_and_keeps_usage_audit(direct_gateway):
    gateway, requests, replies, audit_log = direct_gateway
    replies.append(
        httpx.Response(
            200,
            json={
                "status": "completed",
                "model": "configured-supervisor-version",
                "output": [
                    {"type": "reasoning"},
                    {"type": "message", "content": [
                        {"type": "output_text", "text": "Hel"},
                        {"type": "output_text", "text": "l"},
                    ]},
                    {"type": "message", "content": [{"type": "output_text", "text": "o"}]},
                ],
                "usage": {"input_tokens": 10, "output_tokens": 4, "total_tokens": 14},
            },
        )
    )

    assert gateway.is_enabled
    assert (
        await gateway.generate_text(
            model="helmos-supervisor",
            system_prompt="System input",
            user_prompt="User input",
            temperature=0.3,
            metadata={"run_id": "test-run", "session_id": "test-session"},
        )
        == "Hello"
    )

    assert len(requests) == 1
    request = requests[0]
    assert str(request.url) == "https://api.openai.com/v1/responses"
    assert request.headers["Authorization"] == "Bearer test-key"
    assert json.loads(request.content) == {
        "model": "configured-supervisor",
        "instructions": "System input",
        "input": "User input",
        "store": False,
    }
    traces = gateway.consume_run_traces("test-run")
    assert [trace["event_type"] for trace in traces] == [
        "llm.completion_requested",
        "llm.completion_succeeded",
    ]
    assert traces[1]["payload"]["model"] == "helmos-supervisor"
    for payload in (traces[1]["payload"], audit_log.await_args.kwargs["payload"]):
        assert payload["requested_provider_model"] == "configured-supervisor"
        assert payload["reported_provider_model"] == "configured-supervisor-version"
    assert traces[1]["payload"]["usage"] == {
        "prompt_tokens": 10,
        "completion_tokens": 4,
        "total_tokens": 14,
    }
    assert audit_log.await_args.kwargs["session_id"] == "test-session"


@pytest.mark.asyncio
async def test_unbound_selection_is_denied_before_any_provider_request(direct_gateway):
    gateway, requests, _, audit_log = direct_gateway
    with pytest.raises(RuntimeError, match="OpenAI model binding is missing"):
        await gateway.generate_text(
            model="helmos-research",
            system_prompt="System input",
            user_prompt="User input",
        )

    assert requests == []
    assert audit_log.await_args.kwargs["event_type"] == "llm.completion_failed"


@pytest.mark.parametrize(
    "usage",
    [
        "PROVIDER_PAYLOAD",
        {"input_tokens": -1, "output_tokens": 2, "total_tokens": 1},
        {"input_tokens": True, "output_tokens": 2, "total_tokens": 3},
        {"input_tokens": 1, "output_tokens": 2},
        {"input_tokens": 1, "output_tokens": 2, "total_tokens": 4},
    ],
)
@pytest.mark.asyncio
async def test_invalid_provider_usage_fails_before_success_audit(direct_gateway, usage):
    gateway, _, replies, audit_log = direct_gateway
    replies.append(httpx.Response(200, json={
        "status": "completed",
        "output": [{"type": "message", "content": [{"type": "output_text", "text": "Hello"}]}],
        "usage": usage,
    }))

    with pytest.raises(RuntimeError, match="OpenAI returned invalid usage"):
        await gateway.generate_text(
            model="helmos-default", system_prompt="System input", user_prompt="User input",
            metadata={"run_id": "invalid-usage"},
        )

    assert audit_log.await_args.kwargs["event_type"] == "llm.completion_failed"
    assert [trace["event_type"] for trace in gateway.consume_run_traces("invalid-usage")] == [
        "llm.completion_requested",
        "llm.completion_failed",
    ]


@pytest.mark.asyncio
async def test_provider_failure_has_no_response_body_or_automatic_retry(direct_gateway):
    gateway, requests, replies, audit_log = direct_gateway
    replies.append(httpx.Response(503, json={"error": {"message": "provider body sentinel"}}))

    with pytest.raises(
        RuntimeError, match=r"OpenAI request failed \(InternalServerError, HTTP 503\)"
    ) as caught:
        await gateway.generate_text(
            model="helmos-default",
            system_prompt="System input",
            user_prompt="User input",
        )

    assert len(requests) == 1
    assert "provider body sentinel" not in str(caught.value)
    assert "provider body sentinel" not in str(audit_log.await_args)


@pytest.mark.asyncio
async def test_whitespace_only_completion_fails_before_success_audit(direct_gateway):
    gateway, _, replies, audit_log = direct_gateway
    replies.append(httpx.Response(200, json={
        "status": "completed",
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": " \n\t"}]}
        ],
        "usage": {"input_tokens": 1, "output_tokens": 2, "total_tokens": 3},
    }))

    with pytest.raises(RuntimeError, match="OpenAI did not return completed text"):
        await gateway.generate_text(
            model="helmos-default", system_prompt="System input", user_prompt="User input",
            metadata={"run_id": "blank-completion"},
        )

    assert audit_log.await_args.kwargs["event_type"] == "llm.completion_failed"
    assert [trace["event_type"] for trace in gateway.consume_run_traces("blank-completion")] == [
        "llm.completion_requested",
        "llm.completion_failed",
    ]


@pytest.mark.asyncio
async def test_incomplete_response_is_recorded_as_failure(direct_gateway):
    gateway, _, replies, audit_log = direct_gateway
    replies.append(
        httpx.Response(
            200,
            json={
                "status": "incomplete",
                "output": [
                    {"type": "message", "content": [{"type": "output_text", "text": "partial"}]}
                ],
            },
        )
    )

    with pytest.raises(RuntimeError, match="OpenAI did not return completed text"):
        await gateway.generate_text(
            model="helmos-default",
            system_prompt="System input",
            user_prompt="User input",
        )

    assert audit_log.await_args.kwargs["event_type"] == "llm.completion_failed"


@pytest.mark.parametrize("direct_gateway", [False, True], indirect=True)
@pytest.mark.asyncio
async def test_completed_response_with_incomplete_message_fails_closed(direct_gateway, request):
    gateway, requests, replies, audit_log = direct_gateway
    response = {
        "status": "completed",
        "output": [{
            "type": "message",
            "status": "incomplete",
            "content": [{"type": "output_text", "text": "Partial"}],
        }],
    }
    if request.node.callspec.params["direct_gateway"]:
        replies.append(httpx.Response(
            200,
            headers={"Content-Type": "text/event-stream"},
            text=completed_stream(response),
        ))
    else:
        replies.append(httpx.Response(200, json=response))

    with pytest.raises(RuntimeError, match="OpenAI did not return completed text"):
        await gateway.generate_text(
            model="helmos-default", system_prompt="System input", user_prompt="User input",
        )
    assert len(requests) == 1
    assert audit_log.await_args.kwargs["event_type"] == "llm.completion_failed"


@pytest.mark.asyncio
async def test_specialist_does_not_turn_direct_transport_failure_into_fallback(direct_gateway):
    from app.agents.generic import GenericSpecialistAgent
    from app.schemas.agent import AgentDescriptor, AgentExecutionInput
    from app.services.template_renderer import TemplateRenderer
    from app.tools.registry import ToolRegistry

    gateway, requests, _, _ = direct_gateway
    agent = GenericSpecialistAgent(
        descriptor=AgentDescriptor(
            key="research",
            name="Research agent",
            version="1.0",
            purpose="Research",
            default_model="helmos-research",
            allowed_tools=[],
        ),
        instruction_template="",
        config_json={},
        tool_registry=ToolRegistry(adapters=[]),
        template_renderer=TemplateRenderer(),
        llm_gateway=gateway,
    )
    with pytest.raises(RuntimeError, match="OpenAI model binding is missing"):
        await agent.execute(
            AgentExecutionInput(
                session_id="test-session",
                run_id="test-run",
                prompt="Research request",
                constraints={"model": "helmos-research"},
            )
        )

    assert requests == []


@pytest.mark.asyncio
async def test_ambiguous_provider_read_timeout_is_not_replayed(direct_gateway):
    gateway, requests, replies, audit_log = direct_gateway
    replies.append(httpx.ReadTimeout("HTTP transport detail sentinel"))

    with pytest.raises(RuntimeError, match=r"OpenAI request failed \(APITimeoutError\)"):
        await gateway.generate_text(
            model="helmos-default",
            system_prompt="System input",
            user_prompt="User input",
        )

    assert len(requests) == 1
    assert "HTTP transport detail sentinel" not in str(audit_log.await_args)


@pytest.mark.parametrize("strict_output", [False, True])
@pytest.mark.asyncio
async def test_registered_structured_agent_requests_json_on_initial_and_correction(
    direct_gateway, strict_output
):
    from app.agents.generic import GenericSpecialistAgent
    from app.schemas.agent import AgentDescriptor, AgentExecutionInput
    from app.services.template_renderer import TemplateRenderer
    from app.tools.registry import ToolRegistry

    gateway, requests, replies, _ = direct_gateway
    initial = '{"answer": null}' if strict_output else '{}'
    for text in [initial, '{"answer":"verified"}']:
        replies.append(
            httpx.Response(200, json={
                "status": "completed",
                "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}],
            })
        )

    output_schema = {
        "type": "object",
        "properties": {"answer": {"type": ["string", "null"]}},
        "required": ["answer"],
        "additionalProperties": False,
    }
    config = {"promptSections": {"outputFormat": '{"answer": ""}'}}
    if strict_output:
        config["openaiStrictOutputSchema"] = output_schema

    agent = GenericSpecialistAgent(
        descriptor=AgentDescriptor(
            key="research", name="Research", version="1", purpose="Research",
            default_model="helmos-default", allowed_tools=[],
        ),
        instruction_template="",
        config_json=config,
        tool_registry=ToolRegistry(adapters=[]),
        template_renderer=TemplateRenderer(),
        llm_gateway=gateway,
    )
    result = await agent.execute(AgentExecutionInput(
        session_id="test-session", run_id="test-run", prompt="Research",
        constraints={"model": "helmos-default"},
    ))

    assert result.structured_output == {"answer": "verified"}
    bodies = [json.loads(request.content) for request in requests]
    assert len(bodies) == 2
    expected_format = {"type": "json_object"}
    if strict_output:
        expected_format = {
            "type": "json_schema",
            "name": "agent_output",
            "strict": True,
            "schema": output_schema,
        }
    for request in bodies:
        assert request["text"] == {"format": expected_format}
        assert "JSON" in request["instructions"]
        assert request["store"] is False


@pytest.mark.parametrize("direct_gateway", [True], indirect=True)
@pytest.mark.parametrize(("status", "response_status"), [
    ("completed", "completed"),
    ("incomplete", "incomplete"),
    ("failed", "failed"),
    ("incomplete", "completed"),
    ("failed", "completed"),
    ("disconnected", None),
])
@pytest.mark.asyncio
async def test_stream_requires_terminal_response_and_keeps_usage(
    direct_gateway, status, response_status,
):
    gateway, requests, replies, audit_log = direct_gateway
    events = [
        {"type": "response.created", "response": {"id": "resp_test"}},
        {"type": "response.output_text.delta", "delta": "partial"},
    ]
    if status != "disconnected":
        events.append({
            "type": f"response.{status}",
            "response": {
                "id": "resp_test",
                "status": response_status,
                "output": [
                    {"type": "message", "content": [{"type": "output_text", "text": "Final"}]}
                ],
                "usage": {"input_tokens": 10, "output_tokens": 4, "total_tokens": 14},
            },
        })
    replies.append(httpx.Response(
        200,
        headers={"Content-Type": "text/event-stream"},
        text="".join(f"data: {json.dumps(event)}\n\n" for event in events),
    ))
    call = gateway.generate_text(
        model="helmos-default",
        system_prompt="System input",
        user_prompt="User input",
        metadata={"run_id": "stream-test"},
    )

    if status == "completed":
        assert await call == "Final"
        result = gateway.consume_run_traces("stream-test")[-1]["payload"]
        assert result["usage"]["total_tokens"] == 14
    else:
        with pytest.raises(RuntimeError, match="OpenAI (did not return completed text|stream ended)"):
            await call
        assert audit_log.await_args.kwargs["event_type"] == "llm.completion_failed"

    assert len(requests) == 1
    assert json.loads(requests[0].content)["stream"] is True


@pytest.mark.parametrize("direct_gateway", [True], indirect=True)
@pytest.mark.parametrize(
    ("opened_ids", "completed_id"),
    [
        ([], "resp_1"),
        (["resp_1"], "resp_2"),
        (["resp_1", "resp_1"], "resp_1"),
        (["resp_1"], None),
    ],
)
@pytest.mark.asyncio
async def test_stream_requires_one_consistent_response_id(
    direct_gateway, opened_ids, completed_id,
):
    gateway, _, replies, audit_log = direct_gateway
    events = [
        {"type": "response.created", "response": {"id": response_id}}
        for response_id in opened_ids
    ]
    completed = {
        "id": completed_id,
        "status": "completed",
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": "Final"}]}
        ],
        "usage": {"input_tokens": 10, "output_tokens": 4, "total_tokens": 14},
    }
    events.append({"type": "response.completed", "response": completed})
    replies.append(httpx.Response(
        200, headers={"Content-Type": "text/event-stream"},
        text="".join(f"data: {json.dumps(event)}\n\n" for event in events),
    ))

    with pytest.raises(gateway_module.OpenAIDirectError, match="OpenAI stream response identity"):
        await gateway.generate_text(
            model="helmos-default", system_prompt="System input", user_prompt="User input",
            metadata={"run_id": "stream-identity"},
        )

    assert audit_log.await_args.kwargs["event_type"] == "llm.completion_failed"
    assert gateway.consume_run_traces("stream-identity")[-1]["event_type"] == (
        "llm.completion_failed"
    )


@pytest.mark.parametrize("direct_gateway", [True], indirect=True)
@pytest.mark.asyncio
async def test_stream_refuses_output_before_response_creation(direct_gateway):
    gateway, requests, replies, audit_log = direct_gateway
    premature = {"type": "response.output_text.delta", "delta": "Unexpected"}
    completion = {
        "status": "completed",
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": "Final"}]}
        ],
    }
    replies.append(httpx.Response(
        200, headers={"Content-Type": "text/event-stream"},
        text=f"data: {json.dumps(premature)}\n\n" + completed_stream(completion),
    ))

    with pytest.raises(gateway_module.OpenAIDirectError, match="OpenAI stream began before response creation"):
        await gateway.generate_text(
            model="helmos-default", system_prompt="System input", user_prompt="User input",
            metadata={"run_id": "stream-premature-output"},
        )

    assert len(requests) == 1
    assert audit_log.await_args.kwargs["event_type"] == "llm.completion_failed"


@pytest.mark.parametrize("direct_gateway", [True], indirect=True)
@pytest.mark.parametrize("trailing_type", ["error", "response.failed", "response.completed"])
@pytest.mark.asyncio
async def test_stream_refuses_events_after_completion(direct_gateway, trailing_type):
    gateway, requests, replies, audit_log = direct_gateway
    completed = {
        "type": "response.completed",
        "response": {
            "status": "completed",
            "output": [
                {"type": "message", "content": [{"type": "output_text", "text": "Final"}]}
            ],
            "usage": {"input_tokens": 10, "output_tokens": 4, "total_tokens": 14},
        },
    }
    trailing = {**completed, "type": trailing_type}
    replies.append(httpx.Response(
        200, headers={"Content-Type": "text/event-stream"},
        text=completed_stream(completed["response"]) + f"data: {json.dumps(trailing)}\n\n",
    ))

    with pytest.raises(RuntimeError, match="OpenAI stream received an event after completion"):
        await gateway.generate_text(
            model="helmos-default", system_prompt="System input", user_prompt="User input",
            metadata={"run_id": "stream-invalid-tail"},
        )

    assert len(requests) == 1
    assert audit_log.await_args.kwargs["event_type"] == "llm.completion_failed"
    assert gateway.consume_run_traces("stream-invalid-tail")[-1]["event_type"] == (
        "llm.completion_failed"
    )


@pytest.mark.parametrize("direct_gateway", [True], indirect=True)
@pytest.mark.asyncio
async def test_stream_cancellation_closes_connection(direct_gateway):
    gateway, requests, replies, audit_log = direct_gateway
    consuming = asyncio.Event()
    closed = asyncio.Event()

    class PendingStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"type":"response.created","response":{"id":"resp_test"}}\n\n'
            consuming.set()
            yield b'data: {"type":"response.output_text.delta","delta":"partial"}\n\n'
            await asyncio.Future()

        async def aclose(self):
            closed.set()

    replies.append(httpx.Response(
        200, headers={"Content-Type": "text/event-stream"}, stream=PendingStream(),
    ))
    task = asyncio.create_task(gateway.generate_text(
        model="helmos-default", system_prompt="System input", user_prompt="User input",
        metadata={"run_id": "cancelled-run", "session_id": "cancelled-session"},
    ))
    try:
        await asyncio.wait_for(consuming.wait(), timeout=2)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert closed.is_set()
    assert len(requests) == 1
    assert [call.kwargs["event_type"] for call in audit_log.await_args_list] == [
        "llm.completion_requested", "llm.completion_cancelled",
    ]
    terminal_audit = audit_log.await_args.kwargs
    assert terminal_audit["session_id"] == "cancelled-session"
    assert terminal_audit["payload"]["error"] == "OpenAI request cancelled"
    assert gateway.consume_run_traces("cancelled-run")[-1]["event_type"] == "llm.completion_cancelled"


@pytest.mark.parametrize(
    "direct_gateway",
    [{"helmos-supervisor": {"reasoning_effort": "none", "max_output_tokens": 2048, "temperature": 0.0}}],
    indirect=True,
)
@pytest.mark.asyncio
async def test_response_options_are_selected_per_alias(direct_gateway):
    gateway, requests, replies, audit_log = direct_gateway
    for alias in ("helmos-supervisor", "helmos-default"):
        replies.append(httpx.Response(200, json={
            "status": "completed",
            "output": [{"type": "message", "content": [{"type": "output_text", "text": "OK"}]}],
        }))
        assert await gateway.generate_text(
            model=alias,
            system_prompt="System",
            user_prompt="User",
            temperature=0.3,
            metadata={"run_id": alias},
        ) == "OK"

    first, second = (json.loads(request.content) for request in requests)
    assert first["reasoning"] == {"effort": "none"}
    assert first["temperature"] == 0.0
    assert first["max_output_tokens"] == 2048
    assert "reasoning" not in second
    assert "max_output_tokens" not in second
    assert "temperature" not in second
    assert [call.kwargs["payload"]["temperature"] for call in audit_log.await_args_list] == [
        0.0, 0.0, None, None
    ]
    for alias, expected in (("helmos-supervisor", 0.0), ("helmos-default", None)):
        assert [
            trace["payload"]["temperature"] for trace in gateway.consume_run_traces(alias)
        ] == [expected, expected]


@pytest.mark.parametrize("options", [
    {"helmos-supervisor": {"max_output_tokens": 0}},
    {"helmos-supervisor": {"max_output_tokens": True}},
    {"helmos-supervisor": {"reasoning_effort": "unknown"}},
    {"helmos-supervisor": {"temperature": -0.1}},
    {"helmos-supervisor": {"temperature": 2.1}},
    {"helmos-supervisor": {"temperature": True}},
    {"helmos-supervisor": {"temperature": "0.3"}},
    {"helmos-supervisor": {"temperature": 0.3, "reasoning_effort": "high"}},
    {"misspelled-supervisor": {"max_output_tokens": 2048}},
])
def test_invalid_or_unbound_response_options_are_rejected(options):
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            HELMOS_LLM_GATEWAY_PROVIDER="openai_direct",
            HELMOS_OPENAI_MODEL_BINDINGS={"helmos-supervisor": "configured-supervisor"},
            HELMOS_OPENAI_MODEL_OPTIONS=options,
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("direct_gateway", [False, True], indirect=True)
@pytest.mark.parametrize(
    ("extra_output", "error"),
    [
        (
            {"type": "function_call", "name": "lookup", "call_id": "call_1", "arguments": "{}"},
            "OpenAI returned an unsupported output item",
        ),
        (
            {"type": "message", "content": [{"type": "refusal", "refusal": "provider detail"}]},
            "OpenAI refused the request",
        ),
    ],
)
async def test_mixed_output_does_not_log_success(direct_gateway, extra_output, error):
    gateway, requests, replies, audit_log = direct_gateway
    response = {
        "status": "completed",
        "output": [
            {"type": "message", "content": [{"type": "output_text", "text": "partial"}]},
            extra_output,
        ],
    }
    if gateway._stream_responses:
        replies.append(httpx.Response(
            200, headers={"Content-Type": "text/event-stream"}, text=completed_stream(response),
        ))
    else:
        replies.append(httpx.Response(200, json=response))

    with pytest.raises(gateway_module.OpenAIDirectError, match=error):
        await gateway.generate_text(
            model="helmos-default",
            system_prompt="System input",
            user_prompt="User input",
            metadata={"run_id": "mixed-output-run"},
        )

    assert len(requests) == 1
    assert audit_log.await_args.kwargs["event_type"] == "llm.completion_failed"
    assert "provider detail" not in str(audit_log.await_args)


@pytest.mark.parametrize("direct_gateway", [True], indirect=True)
@pytest.mark.asyncio
async def test_direct_stream_has_total_deadline_even_while_receiving_data(direct_gateway):
    gateway, requests, replies, audit_log = direct_gateway
    gateway.timeout_seconds = 0.05

    class Stream(httpx.AsyncByteStream):
        closed = False

        async def __aiter__(self):
            yield b'data: {"type":"response.created","response":{"id":"resp_test"}}\n\n'
            for _ in range(20):
                yield b'data: {"type":"response.output_text.delta","delta":"partial"}\n\n'
                await asyncio.sleep(0.01)

        async def aclose(self):
            self.closed = True

    stream = Stream()
    replies.append(httpx.Response(200, stream=stream))

    with pytest.raises(RuntimeError, match="OpenAI request exceeded its total timeout"):
        await gateway.generate_text(
            model="helmos-default",
            system_prompt="System input",
            user_prompt="User input",
        )

    assert stream.closed
    assert len(requests) == 1
    assert audit_log.await_args.kwargs["event_type"] == "llm.completion_failed"


@pytest.mark.parametrize("variable", ["OPENAI_CUSTOM_HEADERS", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID"])
@pytest.mark.asyncio
async def test_direct_refuses_ambient_openai_request_settings(direct_gateway, monkeypatch, variable):
    gateway, requests, replies, audit_log = direct_gateway
    monkeypatch.setenv(variable, "X-Unapproved: sensitive-value")
    replies.append(httpx.Response(200, json={
        "status": "completed",
        "output": [{"type": "message", "content": [{"type": "output_text", "text": "Hi"}]}],
    }))

    with pytest.raises(gateway_module.OpenAIDirectError, match="ambient OpenAI request settings"):
        await gateway.generate_text(
            model="helmos-default", system_prompt="System input", user_prompt="User input"
        )

    assert not requests
    assert audit_log.await_args.kwargs["event_type"] == "llm.completion_failed"
    assert "sensitive-value" not in str(audit_log.await_args)

@pytest.mark.asyncio
@pytest.mark.parametrize("text", ["plain text", "[]", '{"answer": NaN}', '{"answer": 1, "answer": 2}'])
async def test_invalid_structured_output_is_audited_as_failed(direct_gateway, text):
    gateway, requests, replies, audit_log = direct_gateway
    replies.append(httpx.Response(200, json={
        "status": "completed",
        "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}],
    }))

    with pytest.raises(RuntimeError, match="OpenAI did not return a JSON object"):
        await gateway.generate_text(
            model="helmos-default", system_prompt="System input", user_prompt="User input",
            json_object=True,
        )
    assert len(requests) == 1
    assert audit_log.await_args.kwargs["event_type"] == "llm.completion_failed"

@pytest.mark.parametrize(
    ("direct_gateway", "body", "content_type"),
    [
        (False, "PROVIDER_PAYLOAD", "application/json"),
        (False, '{"status":"completed","output":"PROVIDER_PAYLOAD"}', "application/json"),
        (
            False, '{"status":"completed","output":[{"type":"message","content":null}]}',
            "application/json",
        ),
        (
            False,
            '{"status":"completed","output":[{"type":"message","status":{},"content":[]}]}',
            "application/json",
        ),
        (
            False,
            (
                '{"status":"completed","output":[{"type":"message",'
                '"content":[{"type":"output_text","text":1}]}]}'
            ),
            "application/json",
        ),
        (True, "data: PROVIDER_PAYLOAD\n\n", "text/event-stream"),
        (True, 'data: {"type":"response.created","response":null}\n\n', "text/event-stream"),
        (
            True,
            (
                'data: {"type":"response.created","response":{"id":"resp_test"}}\n\n'
                'data: {"type":"response.completed","response":null}\n\n'
            ),
            "text/event-stream",
        ),
    ],
    indirect=["direct_gateway"],
)
@pytest.mark.asyncio
async def test_malformed_provider_responses_have_a_sanitized_terminal_failure(
    direct_gateway, body, content_type,
):
    gateway, requests, replies, audit_log = direct_gateway
    replies.append(httpx.Response(200, headers={"Content-Type": content_type}, text=body))

    with pytest.raises(
        gateway_module.OpenAIDirectError, match="OpenAI returned malformed response data"
    ):
        await gateway.generate_text(
            model="helmos-default", system_prompt="System input", user_prompt="User input",
            metadata={"run_id": "malformed-response"},
        )

    assert len(requests) == 1
    terminal_events = (
        audit_log.await_args.kwargs,
        gateway.consume_run_traces("malformed-response")[-1],
    )
    for event in terminal_events:
        assert event["event_type"] == "llm.completion_failed"
        assert event["payload"]["error"] == "OpenAI returned malformed response data"
        assert "usage" not in event["payload"]
        assert "PROVIDER_PAYLOAD" not in str(event)


@pytest.mark.asyncio
@pytest.mark.parametrize("text", ['{}', '{"answer": false}', '{"answer": "ok", "extra": 1}'])
async def test_openai_rejects_json_that_fails_the_requested_schema(direct_gateway, text):
    gateway, _, replies, audit = direct_gateway
    replies.append(httpx.Response(200, json={
        "status": "completed",
        "output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}],
    }))

    schema = {
        "type": "object",
        "properties": {"answer": {"type": "string"}},
        "required": ["answer"],
        "additionalProperties": False,
    }

    with pytest.raises(RuntimeError, match="OpenAI response did not match the requested schema"):
        await gateway.generate_text(
            model="helmos-default", system_prompt="System", user_prompt="User",
            json_object=True, output_schema=schema, metadata={"run_id": "schema-mismatch"},
        )
    assert audit.await_args.kwargs["event_type"] == "llm.completion_failed"
    failure = audit.await_args.kwargs["payload"]
    assert text not in failure["error"]
    assert "response" not in failure
    assert "usage" not in failure


@pytest.mark.asyncio
@pytest.mark.parametrize("direct_gateway", [True], indirect=True)
async def test_stream_cannot_discard_a_native_tool_call_before_final_text(direct_gateway):
    gateway, requests, replies, audit_log = direct_gateway
    events = [
        {"type": "response.created", "response": {"id": "resp_test"}},
        {"type": "response.output_item.added", "output_index": 0, "item": {
            "id": "fc_1", "type": "function_call", "name": "lookup", "call_id": "call_1", "arguments": "",
        }},
        {"type": "response.completed", "response": {
            "id": "resp_test", "status": "completed", "output": [
                {"type": "message", "content": [{"type": "output_text", "text": "Final"}]},
            ],
        }},
    ]
    replies.append(httpx.Response(
        200, headers={"Content-Type": "text/event-stream"},
        text="".join(f"data: {json.dumps(event)}\n\n" for event in events),
    ))

    with pytest.raises(gateway_module.OpenAIDirectError, match="unsupported stream output item"):
        await gateway.generate_text(
            model="helmos-default", system_prompt="System input", user_prompt="User input",
            metadata={"run_id": "tool-event-stream"},
        )

    assert len(requests) == 1
    assert audit_log.await_args.kwargs["event_type"] == "llm.completion_failed"


@pytest.mark.asyncio
@pytest.mark.parametrize("direct_gateway", [True], indirect=True)
@pytest.mark.parametrize(("phase", "field"), [("delta", "delta"), ("done", "refusal")])
async def test_stream_cannot_discard_a_refusal_before_final_text(direct_gateway, phase, field):
    gateway, requests, replies, audit_log = direct_gateway
    events = [
        {"type": "response.created", "response": {"id": "resp_test"}},
        {
            "type": f"response.refusal.{phase}",
            "item_id": "msg_refused",
            "output_index": 0,
            "content_index": 0,
            "sequence_number": 1,
            field: "provider refusal detail",
        },
        {"type": "response.completed", "response": {
            "id": "resp_test", "status": "completed", "output": [
                {"type": "message", "content": [{"type": "output_text", "text": "Final"}]},
            ],
        }},
    ]
    replies.append(httpx.Response(
        200, headers={"Content-Type": "text/event-stream"},
        text="".join(f"data: {json.dumps(event)}\n\n" for event in events),
    ))

    with pytest.raises(gateway_module.OpenAIDirectError, match="OpenAI refused the request"):
        await gateway.generate_text(
            model="helmos-default", system_prompt="System input", user_prompt="User input",
            metadata={"run_id": "refusal-event-stream"},
        )

    assert len(requests) == 1
    assert audit_log.await_args.kwargs["event_type"] == "llm.completion_failed"
    failure = audit_log.await_args.kwargs["payload"]
    assert "provider refusal detail" not in failure["error"]
    assert "response" not in failure
    assert "usage" not in failure


@pytest.mark.parametrize("direct_gateway", [False, True], indirect=True)
@pytest.mark.asyncio
async def test_registered_tool_round_trip(direct_gateway):
    from app.api.deps import build_tool_registry

    gateway, requests, replies, audit = direct_gateway
    output = [
        {"type": "function_call", "name": "calculate_percentage", "id": "fc_1",
         "call_id": "call_1", "status": "completed",
         "arguments": '{"part":13,"whole":40}'},
    ]
    final = [{"type": "message", "content": [{"type": "output_text", "text": "32.5%"}]}]
    for items in (output, final):
        payload = {
            "status": "completed", "model": "configured-default", "output": items,
            "usage": {"input_tokens": 9, "output_tokens": 1, "total_tokens": 10},
        }
        if gateway._stream_responses:
            stream = completed_stream(payload)
            if items is output:
                created, terminal = stream.split("\n\n", maxsplit=1)
                added = json.dumps({"type": "response.output_item.added", "item": items[0]})
                arguments = json.dumps({"type": "response.function_call_arguments.delta", "delta": "{}"})
                stream = f"{created}\n\ndata: {added}\n\ndata: {arguments}\n\n{terminal}"
            replies.append(httpx.Response(200, headers={"content-type": "text/event-stream"}, text=stream))
        else:
            replies.append(httpx.Response(200, json=payload))
    assert await gateway.generate_text(
        model="helmos-default", system_prompt="Use the available tool.", user_prompt="13 of 40",
        metadata={"run_id": "native-round-trip", "agent_key": "synthetic"},
        tool_registry=build_tool_registry(), allowed_tools=["calculate_percentage"],
    ) == "32.5%"
    first, follow_up = [json.loads(request.content) for request in requests]
    assert first["tools"][0]["name"] == "calculate_percentage"
    assert first["parallel_tool_calls"] is False
    assert follow_up["store"] is False
    assert "tools" not in follow_up
    assert follow_up["input"][-1] == {
        "type": "function_call_output", "call_id": "call_1", "output": '{"percentage":32.5}',
    }
    assert audit.await_args.kwargs["payload"]["usage"]["total_tokens"] == 20


@pytest.mark.asyncio
async def test_registered_agent_rejects_an_unadvertised_tool(direct_gateway):
    from app.agents.generic import GenericSpecialistAgent
    from app.api.deps import build_tool_registry
    from app.schemas.agent import AgentDescriptor, AgentExecutionInput
    from app.services.template_renderer import TemplateRenderer

    gateway, requests, replies, audit = direct_gateway
    replies.append(httpx.Response(200, json={
        "status": "completed", "model": "configured-default", "output": [{
            "type": "function_call", "name": "communications", "id": "fc_1",
            "call_id": "call_1", "status": "completed", "arguments": '{}',
        }],
    }))
    agent = GenericSpecialistAgent(
        descriptor=AgentDescriptor(
            key="synthetic", name="Synthetic review", version="1", purpose="Verify local arithmetic",
            allowed_tools=["calculate_percentage", "communications"],
        ),
        instruction_template="Use the available tool.",
        config_json={},
        tool_registry=build_tool_registry(),
        template_renderer=TemplateRenderer(),
        llm_gateway=gateway,
    )
    with pytest.raises(RuntimeError, match="invalid or unauthorized tool call"):
        await agent.execute(AgentExecutionInput(
            session_id="native-session", run_id="native-run", prompt="13 of 40",
            constraints={"model": "helmos-default", "allowed_tools": ["communications"]},
        ))
    assert len(requests) == 1
    assert [tool["name"] for tool in json.loads(requests[0].content)["tools"]] == ["calculate_percentage"]
    assert audit.await_args.kwargs["event_type"] == "llm.completion_failed"
    assert audit.await_args.kwargs["payload"]["provider_request_count"] == 1
