"""Tests for the Claude Agent SDK guardrails plugin."""

import logging

import pytest

import switch_trust
from switch_trust.guardrails import SwitchTrustGuardrailsError
from switch_trust.plugins.claude_agent_sdk import ClaudeAgentSdkGuardrailsPlugin


def _headers_dict(custom_headers: str) -> dict[str, str]:
    headers: dict[str, str] = {}
    for line in custom_headers.split("\n"):
        if not line:
            continue
        name, _, value = line.partition(": ")
        headers[name] = value
    return headers


# ---------------------------------------------------------------------------
# Constructor / validation
# ---------------------------------------------------------------------------


def test_partial_params_raises():
    with pytest.raises(ValueError, match="gateway_url and api_key are both required"):
        ClaudeAgentSdkGuardrailsPlugin(gateway_url="https://gw.example.com")


def test_dangerously_disable_conflict_raises():
    with pytest.raises(ValueError, match="Conflicting options"):
        ClaudeAgentSdkGuardrailsPlugin(
            dangerously_disable_guardrails=True, require_guardrails=True
        )


def test_dangerously_disable_resolves_to_false():
    plugin = ClaudeAgentSdkGuardrailsPlugin(
        gateway_url="https://api.switchagents.ai",
        api_key="grl_sk_test",
        dangerously_disable_guardrails=True,
    )
    assert plugin._require_guardrails is False


# ---------------------------------------------------------------------------
# for_query(): env building
# ---------------------------------------------------------------------------


def test_for_query_builds_base_url_and_headers():
    plugin = ClaudeAgentSdkGuardrailsPlugin(
        gateway_url="https://api.switchagents.ai",
        api_key="grl_sk_test",
        policy_id="pol-1",
    )
    call = plugin.for_query(session_id="sess-1")

    assert call.env["ANTHROPIC_BASE_URL"] == "https://api.switchagents.ai/anthropic"
    headers = _headers_dict(call.env["ANTHROPIC_CUSTOM_HEADERS"])
    assert headers["X-FlintAI-API-Key"] == "grl_sk_test"
    assert headers["X-Guardrails-Policy-Id"] == "pol-1"
    assert headers["X-Agent-Session-Id"] == "sess-1"
    assert headers["X-Agent-Turn-Id"] == call.turn_id
    assert call.session_id == "sess-1"


def test_for_query_agent_identity_from_env_vars(monkeypatch):
    # Unlike TS, the Python plugins (ADK included) don't take agent_id/agent_name
    # constructor params — identity is read from AGENT_ID/AGENT_NAME env vars by
    # build_guardrails_config itself.
    monkeypatch.setenv("AGENT_ID", "agn_123")
    monkeypatch.setenv("AGENT_NAME", "my-agent")
    plugin = ClaudeAgentSdkGuardrailsPlugin(
        gateway_url="https://api.switchagents.ai",
        api_key="grl_sk_test",
    )
    call = plugin.for_query()
    headers = _headers_dict(call.env["ANTHROPIC_CUSTOM_HEADERS"])
    assert headers["X-Agent-Id"] == "agn_123"
    assert headers["X-Agent-Name"] == "my-agent"


def test_for_query_normalizes_trailing_slash():
    plugin = ClaudeAgentSdkGuardrailsPlugin(
        gateway_url="https://api.switchagents.ai/",
        api_key="grl_sk_test",
    )
    call = plugin.for_query()
    assert call.env["ANTHROPIC_BASE_URL"] == "https://api.switchagents.ai/anthropic"


def test_for_query_mints_fresh_turn_id_every_call():
    plugin = ClaudeAgentSdkGuardrailsPlugin(
        gateway_url="https://api.switchagents.ai",
        api_key="grl_sk_test",
    )
    call_a = plugin.for_query()
    call_b = plugin.for_query()
    assert call_a.turn_id != call_b.turn_id


def test_for_query_generates_session_id_when_omitted():
    plugin = ClaudeAgentSdkGuardrailsPlugin(
        gateway_url="https://api.switchagents.ai",
        api_key="grl_sk_test",
    )
    call_a = plugin.for_query()
    call_b = plugin.for_query()
    assert call_a.session_id
    assert call_a.session_id != call_b.session_id


def test_for_query_rejects_session_id_with_crlf():
    plugin = ClaudeAgentSdkGuardrailsPlugin(
        gateway_url="https://api.switchagents.ai",
        api_key="grl_sk_test",
    )
    with pytest.raises(ValueError, match="CR or LF"):
        plugin.for_query(session_id="legit\nX-FlintAI-API-Key: attacker-key")


def test_call_repr_does_not_leak_api_key():
    plugin = ClaudeAgentSdkGuardrailsPlugin(
        gateway_url="https://api.switchagents.ai",
        api_key="grl_sk_test",
    )
    call = plugin.for_query(session_id="sess-1")
    assert "grl_sk_test" not in repr(call)
    assert "sess-1" in repr(call)


def test_for_query_never_touches_real_credential():
    plugin = ClaudeAgentSdkGuardrailsPlugin(
        gateway_url="https://api.switchagents.ai",
        api_key="grl_sk_test",
    )
    call = plugin.for_query()
    assert "ANTHROPIC_API_KEY" not in call.env
    assert "ANTHROPIC_AUTH_TOKEN" not in call.env


def test_for_query_neutralizes_provider_routing_env_vars():
    plugin = ClaudeAgentSdkGuardrailsPlugin(
        gateway_url="https://api.switchagents.ai",
        api_key="grl_sk_test",
    )
    call = plugin.for_query()
    for name in (
        "CLAUDE_CODE_USE_VERTEX",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_FOUNDRY",
        "CLAUDE_CODE_USE_GATEWAY",
        "CLAUDE_CODE_USE_MANTLE",
        "CLAUDE_CODE_USE_ANTHROPIC_AWS",
        "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD",
        "CLAUDE_CODE_OAUTH_TOKEN",
    ):
        assert call.env[name] == ""


def test_for_query_no_config_and_not_required_returns_passthrough_env(caplog):
    switch_trust.init(provider="anthropic", require_guardrails=False)
    plugin = ClaudeAgentSdkGuardrailsPlugin()
    switch_trust.register_plugin(
        plugin
    )  # inherits require_guardrails=False from the client
    with caplog.at_level(logging.WARNING):
        call = plugin.for_query()
    assert call.env == {}
    assert "not routed through the guardrails proxy" in caplog.text


def test_for_query_no_config_and_required_raises():
    # Standalone usage (never registered): require_guardrails=True is explicit,
    # so for_query() itself raises rather than relying on on_init.
    plugin = ClaudeAgentSdkGuardrailsPlugin(require_guardrails=True)
    with pytest.raises(
        SwitchTrustGuardrailsError, match="Guardrails configuration is required"
    ):
        plugin.for_query()


# ---------------------------------------------------------------------------
# on_init / lifecycle
# ---------------------------------------------------------------------------


def test_on_init_with_constructor_config_attaches_and_logs(caplog):
    plugin = ClaudeAgentSdkGuardrailsPlugin(
        gateway_url="https://api.switchagents.ai",
        api_key="grl_sk_test",
    )
    client = switch_trust.init(provider="anthropic", require_guardrails=False)
    with caplog.at_level(logging.INFO):
        switch_trust.register_plugin(plugin)
    assert client.guardrails_config is plugin._config
    assert "will route through" in caplog.text


def test_on_init_rebuilds_from_client_config():
    switch_trust.init(
        provider="anthropic",
        gateway_url="https://api.switchagents.ai",
        api_key="grl_sk_test",
    )
    plugin = ClaudeAgentSdkGuardrailsPlugin()
    assert plugin._config is None

    switch_trust.register_plugin(plugin)

    call = plugin.for_query()
    assert call.env["ANTHROPIC_BASE_URL"] == "https://api.switchagents.ai/anthropic"


def test_no_config_raises_when_required_on_init():
    switch_trust.init(provider="anthropic", require_guardrails=False)
    plugin = ClaudeAgentSdkGuardrailsPlugin(require_guardrails=True)
    with pytest.raises(SwitchTrustGuardrailsError, match="No guardrails config found"):
        switch_trust.register_plugin(plugin)


def test_inherits_require_guardrails_from_client():
    client = switch_trust.init(provider="anthropic", require_guardrails=False)
    client.require_guardrails = True
    plugin = ClaudeAgentSdkGuardrailsPlugin()
    with pytest.raises(SwitchTrustGuardrailsError, match="No guardrails config found"):
        switch_trust.register_plugin(plugin)


def test_explicit_override_honored_over_client(caplog):
    client = switch_trust.init(provider="anthropic", require_guardrails=False)
    client.require_guardrails = True
    plugin = ClaudeAgentSdkGuardrailsPlugin(require_guardrails=False)
    switch_trust.register_plugin(plugin)
    assert "No guardrails config found" in caplog.text


_OPT_OUT_MARKER = "SECURITY CONTROL DISABLED"


def _opt_out_records(caplog):
    return [r for r in caplog.records if _OPT_OUT_MARKER in r.getMessage()]


def test_opt_out_emits_audit_warning_once(caplog):
    switch_trust.init(
        provider="anthropic",
        gateway_url="https://api.switchagents.ai",
        api_key="grl_sk_test",
    )
    plugin = ClaudeAgentSdkGuardrailsPlugin(dangerously_disable_guardrails=True)
    with caplog.at_level(logging.WARNING, logger="switch_trust.guardrails"):
        switch_trust.register_plugin(plugin)
    assert len(_opt_out_records(caplog)) == 1


# ---------------------------------------------------------------------------
# Environment variable configuration
# ---------------------------------------------------------------------------


def test_from_env_vars(monkeypatch):
    monkeypatch.setenv("SWITCH_TRUST_GATEWAY_URL", "https://guardrails.env.com")
    monkeypatch.setenv("SWITCH_TRUST_API_KEY", "env-api-key")
    plugin = ClaudeAgentSdkGuardrailsPlugin()
    call = plugin.for_query()
    assert call.env["ANTHROPIC_BASE_URL"] == "https://guardrails.env.com/anthropic"
    headers = _headers_dict(call.env["ANTHROPIC_CUSTOM_HEADERS"])
    assert headers["X-FlintAI-API-Key"] == "env-api-key"


# ---------------------------------------------------------------------------
# plaintext HTTP / loopback gateway validation (shared helper, sanity-checked here)
# ---------------------------------------------------------------------------


def test_rejects_http_non_loopback():
    with pytest.raises(ValueError, match="must use https://"):
        ClaudeAgentSdkGuardrailsPlugin(
            gateway_url="http://gw.example.com", api_key="key"
        )


def test_http_loopback_requires_allow_insecure_gateway():
    with pytest.raises(ValueError, match="allow_insecure_gateway"):
        ClaudeAgentSdkGuardrailsPlugin(
            gateway_url="http://localhost:8080", api_key="key"
        )


def test_http_loopback_accepted_with_allow_insecure_gateway():
    plugin = ClaudeAgentSdkGuardrailsPlugin(
        gateway_url="http://localhost:8080",
        api_key="key",
        allow_insecure_gateway=True,
    )
    assert plugin._config is not None
    assert plugin._config.gateway_url == "http://localhost:8080"


# ---------------------------------------------------------------------------
# detect_block
# ---------------------------------------------------------------------------

_BLOCK_BODY = (
    '{"code":"GUARDRAIL_BLOCKED","error":"Blocked by SandboxAQ Guardrail Service '
    '[test-policy]\\n\\nFindings:\\n- [Medium] Secret (AWS Access Key) detected\\n",'
    '"findings":[{"category":"secret","severity":"medium",'
    '"message":"Secret (AWS Access Key) detected"}],'
    '"policy_id":"pol-123","policy_name":"test-policy"}'
)
_BLOCK_RESULT_TEXT = f"API Error: 400 {_BLOCK_BODY}"


class _FakeResultMessage:
    def __init__(self, result, is_error=True):
        self.result = result
        self.is_error = is_error


class _FakeResultError(Exception):
    def __init__(self, result):
        super().__init__(
            f"Claude Code returned an error result: {result} (exit code: 1)"
        )
        self.result = result


@pytest.mark.parametrize(
    "source",
    [
        _FakeResultMessage(_BLOCK_RESULT_TEXT),
        _FakeResultError(_BLOCK_RESULT_TEXT),
        _BLOCK_RESULT_TEXT,
        Exception(f"Claude Code returned an error result: {_BLOCK_RESULT_TEXT}"),
    ],
    ids=["result_message", "result_error", "text", "plain_exception"],
)
def test_detect_block_parses_gateway_body(source):
    block = ClaudeAgentSdkGuardrailsPlugin.detect_block(source)
    assert block is not None
    assert block.policy_id == "pol-123"
    assert block.policy_name == "test-policy"
    assert block.findings == [
        {
            "category": "secret",
            "severity": "medium",
            "message": "Secret (AWS Access Key) detected",
        }
    ]
    assert block.message.startswith("Blocked by SandboxAQ Guardrail Service")


@pytest.mark.parametrize(
    "source",
    [
        _FakeResultMessage(_BLOCK_RESULT_TEXT, is_error=False),
        _FakeResultMessage("API Error: 529 Overloaded"),
        _FakeResultError(
            'API Error: 400 {"type":"error","error":{"type":"invalid_request_error"}}'
        ),
        _FakeResultMessage("The gateway may answer GUARDRAIL_BLOCKED when it blocks."),
        _FakeResultMessage(None),
        "API Error: 400 GUARDRAIL_BLOCKED {not json",
    ],
    ids=[
        "not_an_error",
        "other_api_error",
        "anthropic_400",
        "mentions_code_only",
        "no_result",
        "unparseable_body",
    ],
)
def test_detect_block_returns_none_for_non_blocks(source):
    assert ClaudeAgentSdkGuardrailsPlugin.detect_block(source) is None


def test_detect_block_tolerates_missing_findings():
    block = ClaudeAgentSdkGuardrailsPlugin.detect_block(
        'API Error: 400 {"code":"GUARDRAIL_BLOCKED","error":"Blocked"}'
    )
    assert block is not None
    assert block.findings == []
    assert block.policy_id is None
    assert block.message == "Blocked"


class _FakeTextBlock:
    def __init__(self, text):
        self.text = text


class _FakeToolUseBlock:
    name = "add_expense"


class _FakeAssistantMessage:
    def __init__(self, *blocks):
        self.content = list(blocks)


def test_detect_block_reads_assistant_message_text():
    block = ClaudeAgentSdkGuardrailsPlugin.detect_block(
        _FakeAssistantMessage(_FakeTextBlock(_BLOCK_RESULT_TEXT))
    )
    assert block is not None
    assert block.policy_name == "test-policy"


@pytest.mark.parametrize(
    "message",
    [
        _FakeAssistantMessage(_FakeTextBlock("Here are your expenses.")),
        _FakeAssistantMessage(_FakeToolUseBlock()),
        _FakeAssistantMessage(),
    ],
    ids=["normal_reply", "tool_use_only", "empty"],
)
def test_detect_block_ignores_normal_assistant_messages(message):
    assert ClaudeAgentSdkGuardrailsPlugin.detect_block(message) is None
