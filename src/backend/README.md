# HelmOS Backend

This package contains the first production-oriented implementation of the HelmOS agentic layer.

## What is included

- FastAPI gateway API for run lifecycle management
- admin runtime snapshot route for registry-aware control-plane UIs
- SQLAlchemy persistence models and repositories
- LangGraph-oriented orchestration scaffolding with approval checkpoints
- generic database-backed specialist agent runtime driven by Agent Admin registrations
- deterministic service layer for normalisation, templating, scoring, and export
- LiteLLM-backed LLM gateway abstraction so the backend talks to one proxy instead of provider SDKs
- controlled tool registry with placeholder adapters
- AgentOps foundations for auditability, tracing, and future release controls

## Structure

```text
src/backend/
  app/
    api/              FastAPI routes and dependencies
    agents/           specialist agents and registry
    config/           settings and logging setup
    memory/           run, session, domain, and retrieval access
    models/           ORM entities and shared database types
    ops/              tracing, audit, telemetry helpers
    orchestration/    workflow graph and runtime orchestration
    repositories/     persistence access layer
    schemas/          Pydantic contracts
    services/         deterministic services
    tools/            registry and external service adapters
    workers/          async/background execution helpers
  scripts/            local backend utilities
  tests/              backend tests
```

## Local setup

1. Create a virtualenv and install dependencies:

   ```bash
   cd src/backend
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -e ".[dev]"
   ```

2. Copy the example environment:

   ```bash
   cp .env.example .env
   ```

3. Start the API:

   ```bash
   uvicorn app.main:app --reload
   ```

   The gateway is intended to serve `http://127.0.0.1:8000` in local development.
   The Angular webapp dev server proxies `/api/v1` traffic to this process.
   In local development the FastAPI runtime still uses
   `HELMOS_DATABASE_URL` for orchestration persistence tables such as sessions,
   runs, checkpoints, and audit history.
   The specialist agent registry is resolved separately and prefers the repo-root
   Prisma `DATABASE_URL` when it is present, so the FastAPI runtime and Node
   control plane share agent definitions and prompt configs without forcing both
   services onto the same run-storage schema.
   When you start the gateway via
   [scripts/start_agent_gateway.sh](/Users/ralfe/Dev/HelmOS/scripts/start_agent_gateway.sh),
   that shared root env is still loaded explicitly.

4. Create agents through the Agent Admin screen or Node control-plane API.

   The FastAPI gateway now treats `agent_definitions` plus active
   `prompt_configs` as the source of truth for runnable agents.

5. Start the LiteLLM proxy container if you want live model calls:

   ```bash
   cp .env.litellm.example .env.litellm
   docker compose -f docker-compose.litellm.yml up -d
   ```

## Isolated direct provider transports

The existing default is `HELMOS_LLM_GATEWAY_PROVIDER=litellm_proxy`. An
isolated candidate can select `openai_direct`, provide a scoped
`HELMOS_OPENAI_API_KEY` through protected configuration, and set
`HELMOS_OPENAI_MODEL_BINDINGS` to a JSON object mapping HelmOS aliases to
explicit OpenAI model IDs. With an OpenAI-only configuration, readiness checks
the key and bindings for the default and supervisor models and each active
registry agent’s effective specialist selection. An active research agent with
no explicit model requires the `helmos-research` binding. It reads the configured
registry database and makes no provider request. Per-run overrides still require
a binding at dispatch.

Unset `OPENAI_CUSTOM_HEADERS`, `OPENAI_ORG_ID`, and `OPENAI_PROJECT_ID` in the
gateway process when selecting direct mode. The OpenAI client can inherit these
settings from its environment. Direct readiness and completion reject them before
provider contact so credentials and billing stay scoped to the HelmOS key.

The direct transport sends text to the official Responses endpoint,
disables API response storage and SDK retries, and uses the independent
`HELMOS_OPENAI_TIMEOUT_SECONDS` setting. It omits Chat Completions sampling
parameters. Unbound models, provider errors, and responses without
completed text fail the direct execution visibly. The text transport also
rejects refusals and unsupported output items, including function calls,
even if the response contains text. A response marked completed still fails if
one of its messages is explicitly incomplete or in progress. This applies to
streamed and non-streamed responses. Existing run logs still
record the HelmOS alias, actual provider request, raw response, and
normalized token counts. Successful direct calls also record
`requested_provider_model` and `reported_provider_model` alongside usage so
a returned model revision stays distinct from the configured binding. A
missing provider field remains null and carries no inferred model identity.

Registered agents expecting an object request Responses JSON object mode on the
initial call and the existing correction call. Direct Responses validates the
JSON object before recording completion and usage. Duplicate keys, nonfinite
values and non-object output fail the request. HelmOS checks the returned object
against each registered prompt contract. These stored examples allow extra
keys and can contain open-ended arrays, so the candidate preserves their validation
rules. Direct native functions are available for registered, approved local tools.
Live provider verification remains open.

A registered structured agent can opt in to provider-enforced JSON Schema via
`openaiStrictOutputSchema` in its runtime configuration. Keep its JSON output
example and existing application validation. Supply an OpenAI-supported object
schema, including all required properties and `additionalProperties: false`
on each object. Both the initial request and the existing correction use the
same strict schema. Agents without the opt-in still use JSON object mode.

Set `HELMOS_OPENAI_STREAM_RESPONSES=true`
to consume Responses server-sent events in direct mode. The gateway returns the
terminal completed response through the existing text and usage contract after
the bounded stream ends. One creation event must precede streamed output and
identify the same response as completion. Output before creation, invalid
response identity and events after completion fail the run before usage or
success is recorded. Stream errors and disconnects before completion also fail
visibly. For either response mode, malformed provider payloads fail with
a fixed audit message before text or usage is recorded. Caller cancellation
closes the in-flight request and keeps cancellation visible as a terminal audit
event. The option defaults to false.

`HELMOS_OPENAI_TIMEOUT_SECONDS` bounds each direct request from connection
through the terminal response, including streaming requests that continue to
receive partial data. Expiry closes the request and records a failed
completion without replay. Direct mode requires explicit model IDs. Restore the proxy selection for rollback. The mode
changes no database schema, persisted selections, or production topology.
Set `HELMOS_OPENAI_MODEL_OPTIONS` to an optional JSON object keyed by bound
HelmOS alias, for example
`{"helmos-supervisor":{"reasoning_effort":"high","max_output_tokens":2048}}`.
Choose the effort supported by that alias's exact model. For models that
support sampling, set `temperature` explicitly on the alias, for example
`{"helmos-default":{"temperature":0.2}}`. Values from 0 to 2 are accepted.
An explicit reasoning effort other than `none` is incompatible with temperature.
When reasoning effort is omitted, confirm the bound model's default supports
sampling. The agent's per-call temperature continues to apply to the proxy.
The output cap
includes visible text and reasoning tokens for each request. An exhausted
response fails under the existing incomplete-response handling. Unconfigured
aliases use provider defaults. Both initial generation and any structured
correction use the same alias options. The LiteLLM proxy retains its own
settings.
The runtime log, persisted audit and run trace record the temperature actually
sent with the request. An omitted temperature appears as null in the audit.

See the [OpenAI Responses migration guide](https://developers.openai.com/api/docs/guides/migrate-to-responses).

### Anthropic Messages research route

The direct candidate can keep the existing research alias on Claude while default
and supervisor calls use OpenAI. With `HELMOS_LLM_GATEWAY_PROVIDER=openai_direct`,
set `HELMOS_ANTHROPIC_MODEL_BINDINGS` to a separate JSON mapping, for example
`{"helmos-research":"claude-sonnet-4-5-20250929"}`. Keep that alias out of the
OpenAI map and supply a HelmOS-scoped `HELMOS_ANTHROPIC_API_KEY` through protected
configuration. Mixed readiness reports `direct_provider_configuration` and
checks alias coverage, conflicting bindings, and provider credentials before
marking the process ready. It contacts only the configured databases.

The gateway sends the selected alias to the native Claude Messages API. It uses
the agent's temperature and the independently configured
`HELMOS_ANTHROPIC_MAX_OUTPUT_TOKENS` and `HELMOS_ANTHROPIC_TIMEOUT_SECONDS`.
The timeout bounds the complete response. The gateway requests an uncompressed
response and stops reading if the body exceeds 4 MiB. Requests use the fixed HTTPS endpoint
without ambient proxy settings, redirects, automatic retries or provider
fallback. End-of-turn text and usage enter the existing audit and run trace.
Normalized prompt usage includes cache hits and cache writes. The raw response
retains separate billing counters and records the provider's model attribution.
Auth failures, timeouts, truncated or refused responses, tool output and
cancellation remain visible as terminal outcomes.

Messages use a single JSON response by default. Set
`HELMOS_ANTHROPIC_STREAM_MESSAGES=true` to use Anthropic server-sent events.
The direct gateway validates event order and supported text blocks, requires a
stop reason and a final `message_stop`, and applies the same whole-request
timeout and 4 MiB limit. It records only the reconstructed terminal response
and its cumulative usage. The terminal delta must carry an output-token count.
Invalid or decreasing token counters fail the stream before audit success.
Incomplete streams or frames, upstream error events,
unsupported content and events after the terminal stop fail the run without
persisting partial text.

Registered JSON object output remains prompt-guided and checked by the existing
application validator. An Anthropic alias sends an explicit JSON schema through
Messages [`output_config.format`](https://platform.claude.com/docs/en/build-with-claude/structured-outputs).
The bound model must support structured outputs. For either response mode, the
gateway requires a completed text response containing a valid JSON object before
reporting success. It rejects non-JSON numeric literals such as `NaN` and
`Infinity`. Bedrock requires separate qualification.
Rollback selects `litellm_proxy` in the previous versioned gateway
configuration, restoring the prior route for every alias without changing
saved model choices or historical audit rows.

Both direct transports validate JSON objects against the requested schema before
recording a successful completion. Internal schema references are resolved locally.
An invalid schema, unavailable reference or mismatched response records a sanitized
failure and contributes no completion output or usage payload to that run's audit.

### Native tool execution

Direct OpenAI Responses and Anthropic Messages advertise only tools that have an
explicit native input schema and appear in the database-registered agent's
`allowed_tools`. The current capability is `calculate_percentage`, a bounded
local calculation with no network or data access. Existing external and
placeholder adapters remain on their previous dispatch paths. The advertised
schema and the adapter both validate arguments. Model output cannot select the
actor or expand the allowlist.

The gateway accepts one function execution and sends its result in one follow-up
provider request, under the same total deadline and output token limits. The
follow-up cannot invoke another function. OpenAI continuations retain
`store=false` and replay provider reasoning and call items locally. Messages
continuations pass the tool result in the next user message. The same rules
apply to streaming and non-streaming requests. The existing completion audit
records the selected native tool, provider-request count and combined validated
usage if both replies report it.

The bounded acceptance campaign must use a dedicated development provider
credential, an approved model and spend limit, and synthetic records on the
verified split-store mapping. Keep the original scheduler inactive and unset any
live credentials or routes for the isolated process. Configure a plain-output
agent for this campaign to avoid a structured repair call, and require a hard
cap of two provider requests for the entire scheduled occurrence. Keep genuine
provider and persisted scheduler verification as separate evidence from HTTP
contract tests.

### Persisted model selections and rollback

The direct-mode migration switches the runtime bindings for the existing
HelmOS aliases. Reuse `helmos-default`, `helmos-supervisor`, and
`helmos-research` in persisted model selections. Create a versioned gateway
configuration that maps each configured alias to one provider and an explicit
model ID. Before activation, compare the effective aliases of active agents
and scheduled callers with the proposed bindings. A raw provider model ID in a
persisted override requires an explicit matching alias binding or a separately
reviewed data update.

Rehearse the switch on an isolated restore of the active `helmos` schema.
Compare restored table counts to the source receipt and capture a data and
sequence digest before testing. Start the prior proxy selection, start the
candidate direct selection, reapply it, and restore the prior selection.
Check the readiness response and selected dependency after each start. Remove
one required alias in a separate negative run and expect readiness HTTP 503.
Check the original data and sequence digest after rollback. This qualifies
configuration selection and database preservation. Real provider completions
and a scheduled run with a disposable owner require separate evidence.

The provider envelope and schema-bound response reject duplicate object keys and
non-JSON numeric constants before a completion can be recorded.
When OpenAI reports usage, the input, output and total counts must be
nonnegative integers and the total must equal input plus output. A malformed
usage record fails the completion before success or billing counts are recorded.

See the [Claude Messages API](https://platform.claude.com/docs/en/api/messages/create)
and [Claude stop reasons](https://platform.claude.com/docs/en/build-with-claude/handling-stop-reasons).

## Frontend integration

During local product development, the Angular app uses
[src/webapp/proxy.conf.json](/Users/ralfe/Dev/HelmOS/src/webapp/proxy.conf.json)
to forward:

- `/api` to the Node control-plane backend on `127.0.0.1:3001`
- `/api/v1` to the FastAPI Agent Gateway on `127.0.0.1:8000`

That proxy path is now the preferred local route for ideation agent runs.
The frontend still keeps a direct `localhost:8000` fallback for resilience,
but a healthy local stack should go through the Angular proxy first.

## Notes

- PostgreSQL is the intended system of record.
- `pgvector` is supported for retrieval, but structured business truth remains relational.
- The orchestration layer is wired for LangGraph and human approval checkpoints.
- The agentic layer talks to an OpenAI-compatible LiteLLM proxy via `HELMOS_LITELLM_PROXY_URL`; upstream provider keys should stay in the proxy container env, not in backend application code.
- Runtime agents are loaded dynamically from `agent_definitions` and active `prompt_configs`; adding a new agent should not require new Python classes.
- Agent Admin prompt fields are composed into a rich runtime system prompt. The active runtime uses either `config_json.system_prompt` directly or a synthesized prompt built from purpose, scope notes, prompt sections, execution settings, and tool permissions.
- The product control plane can inspect runtime agent registration through `GET /api/v1/admin/agents`.
- Prospecting Configuration runs now perform a gateway-registry preflight check before starting a review, so local registry drift is surfaced as a clear operator error instead of silently falling back to deterministic routing.
- The Node control plane now starts a prospecting runtime that polls every minute and runs due prospecting configurations on an enforced hourly schedule, with each cycle executing Prospecting Agent review followed immediately by Prospecting Execution.
- Prospecting review persistence now writes the enforced hourly cadence back into the saved UI snapshot, and Prospecting Execution retries zero-result quoted boolean queries once with a simplified query before storing an empty result set.
- Proto-Idea Extraction now persists claimed source-processing rows in `proto_idea_sources` plus extracted `proto_ideas`, using the source records produced by Prospecting Execution as upstream inputs.
- Proto-Idea Extraction now also persists an administrator-managed `proto_idea_extraction_policies` record, exposes admin API endpoints for loading/saving that policy, and injects the saved policy into each Proto-Idea Agent run as structured runtime guidance.
- Run one extraction pass locally with `npm run proto-ideas:run`. Set `PROTO_IDEA_BATCH_SIZE=<n>` to process a small batch and `PROTO_IDEA_RETRY_FAILED=true` to retry previously failed source rows.
- Idea Refinement now persists administrator-managed `idea_refinement_policies`, tracks per-proto-idea refinement lifecycle state directly on `proto_ideas`, and stores refined `idea_candidates` linked back to their proto-idea plus the applied conceptual tools and policy snapshot ids.
- Run one refinement pass locally with `npm run idea-refinement:run`. Set `IDEA_REFINEMENT_BATCH_SIZE=<n>` to process a small batch, `IDEA_REFINEMENT_RETRY_FAILED=true` to retry failed proto-ideas, and `IDEA_REFINEMENT_PROTO_IDEA_ID=<uuid>` to target one proto-idea directly.
- Background prospecting runtime tick failures are now emitted to stderr instead of being swallowed, so database or infrastructure outages remain observable between automation runs.
- The gateway uses separate runtime and registry database connections in local development: runtime writes stay on `HELMOS_DATABASE_URL`, while registry reads can point at the shared Prisma `DATABASE_URL`.
- Alembic is declared as a dependency and the model layout is migration-friendly, but migrations are not generated in this first pass.
