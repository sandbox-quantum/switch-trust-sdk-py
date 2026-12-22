# Switch Trust SDK

Lightweight SDK for routing LLM traffic through a guardrails proxy. Wraps OpenAI, Anthropic, Google GenAI, and LangChain LLM clients, with agent framework plugins for Google ADK and the Claude Agent SDK.

## Features

- **LLM SDK wrapping** — route LLM traffic through the Switch Trust guardrails proxy with a single `switch_trust.wrap()` call. Supports OpenAI, Anthropic, Google GenAI, and LangChain chat models.
- **Agent framework plugins** — deeper integration with agent lifecycle hooks for metadata extraction and guardrails routing. Supports Google ADK, LangChain agents, and the Claude Agent SDK (one-shot `query()`).
- **Plugin system** for extensibility

## Supported Integrations

| Integration | Category | Guardrails Routing |
|---|---|---|
| OpenAI SDK | LLM SDK | `switch_trust.wrap()` |
| Anthropic SDK | LLM SDK | `switch_trust.wrap()` |
| Google GenAI SDK | LLM SDK | `switch_trust.wrap()` |
| LangChain (`ChatOpenAI`, `ChatAnthropic`, `ChatGoogleGenerativeAI`) | LLM SDK | `switch_trust.wrap()` |
| Google ADK | Agent Framework | `ADKGuardrailsPlugin` |
| Claude Agent SDK (one-shot `query()`) | Agent Framework | `ClaudeAgentSdkGuardrailsPlugin` |

## Install

```bash
pip install switch-trust-sdk-py

# With optional extras for your LLM provider
pip install "switch-trust-sdk-py[openai]"     # OpenAI SDK
pip install "switch-trust-sdk-py[anthropic]"  # Anthropic SDK
pip install "switch-trust-sdk-py[genai]"      # Google GenAI SDK
pip install "switch-trust-sdk-py[adk]"        # Google ADK (includes GenAI; Python 3.11+ for the patched OpenTelemetry)
pip install "switch-trust-sdk-py[langchain]"  # LangChain
pip install "switch-trust-sdk-py[claude-agent-sdk]"  # Claude Agent SDK
pip install "switch-trust-sdk-py[all]"        # Everything
```

## Guardrails

Route all LLM traffic through the Switch Trust guardrails proxy. Create your sync client as usual, then call `switch_trust.wrap()` — it auto-detects the provider and applies guardrails routing. Async clients (`AsyncOpenAI`, `AsyncAnthropic`) are not supported.

### OpenAI

```python
import openai
import switch_trust

client = openai.OpenAI(api_key="your-openai-api-key")
client = switch_trust.wrap(
    client,
    gateway_url="https://api.switchagents.ai",
    api_key="your-guardrails-api-key",
    policy_id="your-policy-id",  # optional
)

response = client.chat.completions.create(
    model="gpt-4",
    messages=[{"role": "user", "content": "Hello"}],
)
```

> **Optional parameters:** besides the client object, every parameter passed to `wrap()` here — `gateway_url`, `api_key`, `policy_id` — is optional. Each falls back to its `SWITCH_TRUST_*` environment variable if omitted (see [Environment Variables](#environment-variables)).

### Anthropic

```python
import anthropic
import switch_trust

client = anthropic.Anthropic(api_key="your-anthropic-api-key")
client = switch_trust.wrap(
    client,
    gateway_url="https://api.switchagents.ai",
    api_key="your-guardrails-api-key",
)

message = client.messages.create(
    model="claude-sonnet-4-20250514",
    max_tokens=1024,
    messages=[{"role": "user", "content": "Hello"}],
)
```

> **Optional parameters:** as with OpenAI above, `gateway_url` and `api_key` are optional — they fall back to `SWITCH_TRUST_GATEWAY_URL`/`SWITCH_TRUST_API_KEY` if omitted (see [Environment Variables](#environment-variables)). The client object is the only argument `wrap()` strictly requires.

### Google GenAI

Google GenAI clients don't expose `api_key` as an attribute, so `llm_api_key` cannot be auto-extracted. Pass it explicitly so the SDK forwards your key to the gateway — see [Environment Variables](#environment-variables) to set it via `SWITCH_TRUST_LLM_API_KEY` instead:

```python
import google.genai
import switch_trust

client = google.genai.Client(api_key="your-gemini-api-key")
client = switch_trust.wrap(
    client,
    gateway_url="https://api.switchagents.ai",
    api_key="your-guardrails-api-key",
    llm_api_key="your-gemini-api-key",  # required — your upstream provider API key
)

response = client.models.generate_content(
    model="gemini-2.5-flash",
    contents="Hello",
)
```

> **Optional parameters:** `gateway_url` and `api_key` are optional here too, falling back to `SWITCH_TRUST_GATEWAY_URL`/`SWITCH_TRUST_API_KEY` if omitted (see [Environment Variables](#environment-variables)). `llm_api_key` is the exception for Google GenAI — it stays required, as noted above, since it can't be auto-extracted from the client.

### LangChain

Use `LangChainGuardrailsMiddleware` from `switch_trust.plugins.langchain` in `middleware=[...]` to route a LangChain agent's LLM traffic through the guardrails proxy:

> **Anthropic version caveat:** `pip install "switch-trust-sdk-py[langchain]"` alone does not pin the underlying `anthropic` SDK — `langchain-anthropic` pulls in its own, looser `anthropic` range, which can resolve to an untested major version. Guardrails routing for Anthropic depends on the pinned range in [Known Limitations](#known-limitations); on a newer major version, requests fail with `TypeError: Invalid type for url. Expected str or httpx2.URL, ...`, because that release moved to an internal `httpx2` client the base-URL rewrite doesn't account for. Install `pip install "switch-trust-sdk-py[langchain,anthropic]"` (or pin the `anthropic` version explicitly) to stay in the tested range.

```python
from switch_trust.plugins.langchain import LangChainGuardrailsMiddleware
from langchain.agents import create_agent

middleware = LangChainGuardrailsMiddleware()

agent = create_agent(
    model="openai:gpt-4o",
    middleware=[middleware],
)

result = agent.invoke(
    {"messages": [{"role": "user", "content": "Hello!"}]},
    config={"configurable": {"thread_id": "session-123"}},
)
```

> **Credentials:** `LangChainGuardrailsMiddleware()` with no arguments resolves `gateway_url`/`api_key`/`llm_api_key` from `SWITCH_TRUST_*` environment variables (see [Environment Variables](#environment-variables)). These must be exported in the process environment the agent runs in — a `.env` file is not loaded unless you pass `load_dotenv=True`; loading it is left to the agent developer.
>
> The chat model itself still needs its own provider credential to construct — e.g. `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `GOOGLE_API_KEY` — set the same way you normally would for that LangChain integration. This is separate from the `SWITCH_TRUST_*` keys above: the middleware only rewrites the model's base URL and headers for guardrails routing *after* it's constructed, so a missing provider key fails before guardrails ever get involved.

On every model call it attaches `X-Agent-Id` / `X-Agent-Name` (from `AGENT_ID` / `AGENT_NAME`), `X-Agent-Session-Id` (the invocation's `thread_id`) and `X-Agent-Turn-Id` (a new id per `agent.invoke`, shared by every model call of it, tool loop included) so the platform can show each turn as one interaction. The session and turn headers are set on the individual request, not the shared model client, so concurrent invocations of one agent never mix them up.

**Choosing a provider:** `model=` accepts either a `"provider:model"` string — `"openai:gpt-4o"`, `"anthropic:claude-sonnet-4-5"`, `"google_genai:gemini-2.5-flash"` — or an already-constructed chat model instance (`ChatAnthropic(...)`, `ChatGoogleGenerativeAI(...)`, etc.) when you need to pass provider-specific kwargs. Works with any LangChain chat model supported by `create_agent`.

### Google ADK

ADK agents lazily create their GenAI client at runtime and take per-request settings through `before_model_callback`, so `switch_trust.wrap()` cannot be used. Use the ADK plugin instead:

```python
from switch_trust.plugins.adk import ADKGuardrailsPlugin
from google.adk import Agent

plugin = ADKGuardrailsPlugin()

agent = Agent(
    model="gemini-3.6-flash",
    generate_content_config=plugin.content_config,
    before_model_callback=plugin.before_model_callback,
    on_model_error_callback=plugin.on_model_error,
)
```

> **Credentials:** `ADKGuardrailsPlugin()` with no arguments resolves `gateway_url`/`api_key`/`llm_api_key` from `SWITCH_TRUST_*` environment variables (see [Environment Variables](#environment-variables)). These must be exported in the process environment the agent runs in — a `.env` file is not loaded unless you pass `load_dotenv=True`; loading it is left to the agent developer.

> **Passing your own `content_config`:** if you supply `content_config=...` to the plugin, wire `plugin.content_config` (not your original object) into the `Agent`. The plugin returns a clone of your settings and leaves your object untouched. It carries no gateway `base_url` or guardrails headers: `before_model_callback` sets both on each request, because google-adk 2.6+ rejects a `base_url` on an agent's `generate_content_config`. **Always wire `before_model_callback`; without it traffic goes straight to the model with no guardrails.**

`before_model_callback` automatically extracts agent identity and session metadata on each LLM call; it reads the agent name from `AGENT_NAME`, or from the ADK callback context if that is unset, and attaches `X-Agent-Id`, `X-Agent-Name`, `X-Agent-Session-Id`, and `X-Agent-Turn-Id` headers to the guardrails request. `X-Agent-Turn-Id`, the ADK's invocation ID, allows the platform to show each turn as one interaction. `before_model_callback` also points the request at the guardrails gateway; if it cannot (the request has no `config`, or the plugin has no gateway configuration), a `SwitchTrustGuardrailsError` is raised unless `require_guardrails=False` is passed. `on_model_error_callback` converts guardrails blocks (detected via the `GUARDRAIL_BLOCKED` error code) into an `LlmResponse` so the agent can handle them gracefully.

> The platform derives this agent's id from `AGENT_NAME`; only set `AGENT_ID` if you're pinning the exact id shown on the agent's page — an incorrect value disconnects this agent's traffic from its evals.

### Claude Agent SDK

**Supports one-shot `query()` only** (a plain string prompt). `ClaudeSDKClient` is
not yet supported — see "Known Limitations" below.

The Claude Agent SDK spawns the `claude` CLI as a subprocess and exposes no
header/transport override — the only lever is the subprocess environment. Use
`ClaudeAgentSdkGuardrailsPlugin` to build the `ANTHROPIC_BASE_URL` and
`ANTHROPIC_CUSTOM_HEADERS` env vars for one `query()` call:

```python
from claude_agent_sdk import query, ClaudeAgentOptions
from switch_trust.plugins.claude_agent_sdk import ClaudeAgentSdkGuardrailsPlugin

plugin = ClaudeAgentSdkGuardrailsPlugin(
    gateway_url="https://api.switchagents.ai",
    api_key="your-guardrails-api-key",
)

call = plugin.for_query(session_id=user_session_id)
options = ClaudeAgentOptions(env=call.env)  # Python merges options.env onto os.environ
async for message in query(prompt=user_message, options=options):
    ...
```

`for_query()` mints a fresh `X-Agent-Turn-Id` every call and resolves
`X-Agent-Session-Id` from `session_id` (or generates one) — one `query()` call is
one turn by construction, so no further tracking is needed. Call `for_query()`
once per user message (don't reuse a `call` across messages, or every message
lands in the same turn), and pass the same `session_id` for every message in a
conversation — e.g. one `str(uuid.uuid4())` per conversation, never a hardcoded
constant, which would merge every conversation into one session. The returned
`env` also clears `CLAUDE_CODE_USE_VERTEX`/`_BEDROCK` (and the other
provider-routing variables) and `CLAUDE_CODE_OAUTH_TOKEN`, so a Vertex- or
Bedrock-configured host can't silently route around the gateway. The plugin never
reads, sets, or forwards `ANTHROPIC_API_KEY`/`ANTHROPIC_AUTH_TOKEN` — your
existing credential setup is untouched. Unlike the other Python plugins, this one
has no `agent_id`/`agent_name` constructor parameters either — identity comes
from `AGENT_ID`/`AGENT_NAME` environment variables, same as `ADKGuardrailsPlugin`.

#### Multi-turn conversations

Each `query()` call starts a fresh Claude session with no memory of earlier
messages, even when you reuse the same guardrails `session_id`. That id only
groups turns in the guardrails UI. To carry conversation memory across calls,
pass Claude's own session id back in with `resume`:

```python
import uuid
from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

session_id = str(uuid.uuid4())  # guardrails session: groups turns in the UI
claude_session_id = None        # Claude session: carries conversation memory

while True:
    user_message = input("You: ")
    call = plugin.for_query(session_id=session_id)  # still once per message
    options = ClaudeAgentOptions(env=call.env, resume=claude_session_id)
    async for message in query(prompt=user_message, options=options):
        if isinstance(message, ResultMessage):
            claude_session_id = message.session_id
```

Each call is still its own subprocess and its own turn, so the plugin works
unchanged. With `resume`, the CLI rebuilds the history from its local transcript
and resends the full history on every request, and guardrails scans and redacts
that history on each request.

#### Handling blocked prompts

When guardrails blocks a prompt, the CLI yields an `AssistantMessage` whose text
is `"API Error: 400 {...}"`, then a `ResultMessage` (`is_error=True`,
`api_error_status=400`), and `query()` then raises `ResultError`. All three
carry the gateway's block response as text. Two things to handle:

- Skip the `AssistantMessage`, or your agent shows the raw error JSON to its user.
- Catch the `ResultError`, which otherwise ends your agent.

`detect_block()` recognises all three:

```python
from claude_agent_sdk import AssistantMessage, ResultError

try:
    async for message in query(prompt=user_message, options=options):
        if ClaudeAgentSdkGuardrailsPlugin.detect_block(message):
            continue  # the block's error text, not a reply
        if isinstance(message, AssistantMessage):
            ...
except ResultError as e:
    block = ClaudeAgentSdkGuardrailsPlugin.detect_block(e)
    if block is None:
        raise  # not a guardrails block
    print(f"Blocked by policy {block.policy_name}")
    for finding in block.findings:
        print(f"- [{finding['severity']}] {finding['message']}")
```

`detect_block()` returns a `GuardrailBlock` (`policy_id`, `policy_name`,
`findings`, `message`), or `None` for anything that isn't a guardrails block,
including normal replies and other API errors. It also accepts the raw text.

With `resume`, the CLI saves the blocked prompt to its session transcript like
any other message, so continuing the same session resends it in the history on
later requests.

### Configuration Reference

`switch_trust.wrap()` and `switch_trust.init()` accept these guardrails parameters:

| Parameter | Type | Description |
|-----------|------|-------------|
| `gateway_url` | `str` | Guardrails proxy URL |
| `api_key` | `str` | Your guardrails API key |
| `llm_api_key` | `str \| None` | Your upstream LLM provider API key, forwarded to the gateway. Required to reach the provider — pass it directly, via `forward_llm_key=True` (`wrap()` only, auto-extracts from `client.api_key`), or via the `SWITCH_TRUST_LLM_API_KEY` environment variable (see [Environment Variables](#environment-variables)). |
| `forward_llm_key` | `bool` | `wrap()` only. When `True`, auto-extract the provider key from the client (`client.api_key`) and forward it (default `False`) |
| `policy_id` | `str \| None` | Guardrails policy ID to apply (optional) |
| `require_guardrails` | `bool \| None` | When unset/`True` (default), raises `SwitchTrustGuardrailsError` if guardrails config cannot be resolved. `False` allows operation without guardrails. |
| `dangerously_disable_guardrails` | `bool` | Explicit, self-documenting opt-out equivalent to `require_guardrails=False`. Prefer this so unguarded deployments are greppable. Cannot be combined with `require_guardrails=True`. Either opt-out emits a once-per-process `SECURITY CONTROL DISABLED` log warning so it stays auditable. |

### Security posture

The opt-out is not silent: `init()`, `wrap()`, the ADK plugin, and the LangChain
middleware emit a `SECURITY CONTROL DISABLED` `logging.warning` (via the
`switch_trust.guardrails` logger, at most once per process) whenever guardrails are
disabled, so unguarded deployments are detectable in logs.

Call `switch_trust.status()` (or `client.guardrails_status()`) at runtime to inspect
the effective posture — a `GuardrailsStatus` with
`active, require_guardrails, provider, agent_id, agent_name`, where `active` is
`True` only when traffic is actually routed through the gateway. Returns `None`
before `init()`.

### Environment Variables

Instead of passing credentials in code, you can set them as environment variables:

| Environment Variable  | Parameter     | Description                                      |
|-----------------------|---------------|--------------------------------------------------|
| `SWITCH_TRUST_GATEWAY_URL` | `gateway_url` | Guardrails proxy URL                             |
| `SWITCH_TRUST_API_KEY`     | `api_key`     | Your guardrails API key                          |
| `SWITCH_TRUST_LLM_API_KEY` | `llm_api_key` | Your upstream LLM provider API key               |
| `SWITCH_TRUST_POLICY_ID`   | `policy_id`   | Guardrails policy ID (optional)                  |
| `AGENT_ID`            | —             | Overrides the id the platform derives from `AGENT_NAME`. Only set this to the exact id shown on the agent's page — a mismatched value breaks eval lookups for this agent. Leave unset in most cases. `wrap()`, the ADK plugin and the LangChain middleware send it as `X-Agent-Id`.|
| `AGENT_NAME`          | —             | Agent name attached to guardrails requests. `wrap()`, the ADK plugin and the LangChain middleware send it as `X-Agent-Name`.|
| `SWITCH_TRUST_ALLOWED_GATEWAY_HOSTS` | — | Comma-separated allowed gateway hostnames. Default: `api.switchagents.ai`. The `*` wildcard requires `allow_insecure_gateway=True` (see below). |

Environment variables are read automatically. A `.env` file is **not** read by
default — pass `load_dotenv=True` to load `<cwd>/.env`, or `load_dotenv="/path/to/.env"`
to load a specific trusted file (requires `pip install "switch-trust-sdk-py[dotenv]"`):

```bash
# .env
SWITCH_TRUST_GATEWAY_URL=https://api.switchagents.ai
SWITCH_TRUST_API_KEY=your-guardrails-api-key
SWITCH_TRUST_LLM_API_KEY=your-llm-api-key
```

Then use the Switch Trust SDK without passing credentials:

```python
import openai
import switch_trust

client = openai.OpenAI()
client = switch_trust.wrap(client, load_dotenv=True)  # reads env vars + <cwd>/.env
```

**Precedence:** Explicit parameters > environment variables > auto-extract from `client.api_key` (only in `wrap()`, and only when `forward_llm_key=True`).

**Gateway trust boundary:** The gateway receives the Switch Trust API key, provider
credentials, and all prompt/response traffic. By default only `api.switchagents.ai`
is allowed; override with `SWITCH_TRUST_ALLOWED_GATEWAY_HOSTS` (comma-separated
hostnames). A loopback `gateway_url` and the `SWITCH_TRUST_ALLOWED_GATEWAY_HOSTS='*'`
wildcard cannot be enabled from the environment or a `.env` file — pass
`allow_insecure_gateway=True` to `init()`/`wrap()` (local development only).
Requesting loopback or `*` without it raises at config time.

**Multiple provider keys:** If multiple provider API keys are set in the environment (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`), auto-detection will fail. Pass `provider` explicitly to `switch_trust.init()` to disambiguate.

### How It Works

1. `switch_trust.wrap(client, gateway_url=..., ...)` auto-detects the provider from the client type, computes the provider-specific path prefix (`/openai`, `/anthropic`, `/gemini`), rewrites the client's base URL, and injects custom headers (`X-FlintAI-API-Key`, and `X-LLM-API-Key` when an LLM key is available, `X-Guardrails-Policy-Id` when a policy is set, `X-Agent-Id` and `X-Agent-Name` when `AGENT_ID` and `AGENT_NAME` are set)
2. The guardrails proxy intercepts the request, applies policy checks (detectors), and strips the custom headers
3. The proxy injects the appropriate upstream auth credentials and forwards the request to the LLM provider

**Global state:** Each `switch_trust.wrap()` call updates the global Switch Trust SDK client's guardrails config. If you wrap multiple clients with different parameters, each client retains its own headers and base URL, but only the last `wrap()` call's config is stored globally. For most applications (single provider, shared credentials), this is transparent.

### Known Limitations

**Private attribute mutation:** `switch_trust.wrap()` modifies internal attributes of LLM SDK clients (`_base_url`, `_custom_headers`, `_api_client._http_options`) to redirect traffic through the guardrails proxy. These are not part of the public API of the respective SDKs and may change without notice. Pin your SDK versions to the tested ranges:

- `openai>=2.40.0,<3`
- `anthropic>=0.105.2,<1`
- `google-genai>=2.7,<3`

**Google GenAI `api_key`:** Google GenAI clients do not expose `api_key` as an attribute, so `llm_api_key` cannot be auto-extracted via `forward_llm_key`. Pass `llm_api_key=` explicitly, or set `SWITCH_TRUST_LLM_API_KEY` in the environment (see [Environment Variables](#environment-variables)).

**Google GenAI URL normalization:** The Google GenAI SDK requires a trailing slash on the base URL. The Switch Trust SDK normalizes this automatically — do not add a trailing slash to `gateway_url`.

**Async clients:** Async clients (`AsyncOpenAI`, `AsyncAnthropic`) are not supported. Use sync clients only.

**Thread safety:** `switch_trust.init()`, `switch_trust.wrap()`, and `switch_trust.shutdown()` are not thread-safe. Call them from the main thread during application startup. Once initialized, wrapped clients can be used from any thread — the underlying SDK clients handle their own thread safety.

**Claude Agent SDK — block detail comes from error text:** `query()` exposes no HTTP response, so `detect_block()` reads the gateway's JSON block response from the CLI's `"API Error: 400 {...}"` result text. If a future CLI version changes that text, `detect_block()` returns `None` and your handler re-raises the original error rather than misreporting it.

**Claude Agent SDK — one-shot `query()` only:** `ANTHROPIC_CUSTOM_HEADERS` is read once when the CLI subprocess starts and stays fixed for that subprocess's lifetime. That's exactly right for one-shot `query()` (one subprocess is one turn), but it cannot track a changing turn id across a long-lived, multi-turn subprocess — so `ClaudeSDKClient` is not supported by this plugin yet.

### `switch_trust.init()` Parameters

| Parameter | Type | Default | Description |
|-----------|------|---------|-------------|
| `provider` | `str \| None` | `None` | LLM provider (`"openai"`, `"anthropic"`, `"google"`) |
| `gateway_url` | `str \| None` | `None` | Guardrails proxy URL |
| `api_key` | `str \| None` | `None` | Your guardrails API key |
| `llm_api_key` | `str \| None` | `None` | Your upstream LLM provider API key |
| `policy_id` | `str \| None` | `None` | Guardrails policy ID (optional) |

## Plugins

Plugins handle events from the Switch Trust SDK lifecycle. Subclass `SwitchTrustPlugin` and override the methods you care about:

```python
from switch_trust.plugins import SwitchTrustPlugin

class MyPlugin(SwitchTrustPlugin):
    name = "my-plugin"

    def on_init(self, client):
        print(f"Plugin initialized with {client}")

    def on_shutdown(self):
        print("Shutting down")

# Register after init
switch_trust.init()
switch_trust.register_plugin(MyPlugin())
```

### Plugin Methods

| Method | Called when |
|--------|-----------|
| `on_init(client)` | Plugin is registered |
| `on_shutdown()` | `switch_trust.shutdown()` is called |

## Architecture

```
switch_trust.wrap(client, gateway_url=..., api_key=...)
    │
    ├── Auto-initializes SwitchTrustClient (singleton) if needed
    ├── Auto-extracts llm_api_key from client.api_key (OpenAI, Anthropic)
    ├── Configures guardrails (base_url, headers) from provided params
    ├── Detects client type (OpenAI, Anthropic, Google GenAI, or LangChain)
    ├── For LangChain: unwraps to underlying SDK client
    └── Applies guardrails config to client (rewrites base_url, injects headers)

switch_trust.shutdown()
    │
    └── Notifies plugins via on_shutdown()
```

## Development

```bash
# Install with dev dependencies
pip install -e ".[dev]"

# Run tests
pytest

# Lint
ruff check .

# Type check
mypy src
```

## Contributing

See [CONTRIBUTING.md](https://github.com/sandbox-quantum/switch-trust-sdk-py/blob/main/CONTRIBUTING.md).

## License

Apache 2.0, as limited by a modified Commons Clause license condition. See [LICENSE](https://github.com/sandbox-quantum/switch-trust-sdk-py/blob/main/LICENSE) for the full terms.
