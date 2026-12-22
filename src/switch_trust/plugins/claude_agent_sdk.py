"""Claude Agent SDK guardrails plugin — routes LLM traffic through the Switch Trust guardrails proxy."""

from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from switch_trust.guardrails import SwitchTrustGuardrailsError, warn_guardrails_disabled
from switch_trust.plugins import SwitchTrustPlugin
from switch_trust.plugins._provider_base import (
    _resolve_on_init,
    _validate_and_build_config,
    effective_require_guardrails,
)

if TYPE_CHECKING:
    from switch_trust.core import SwitchTrustClient

logger = logging.getLogger(__name__)

# ANTHROPIC_CUSTOM_HEADERS is a hand-built "Name: value\n"-joined blob, not
# parsed by an HTTP client that would reject bad header values — so a
# session_id containing CR/LF could inject arbitrary header lines.
_INVALID_SESSION_ID_CHARS = re.compile(r"[\r\n]")

_GUARDRAIL_BLOCKED_CODE = "GUARDRAIL_BLOCKED"


@dataclass(frozen=True)
class GuardrailBlock:
    """The guardrails gateway's block response, recovered from a failed ``query()``."""

    policy_id: str | None
    policy_name: str | None
    findings: list[dict[str, Any]]
    message: str


def _first_json_object(text: str) -> dict[str, Any] | None:
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            obj, _ = decoder.raw_decode(text, start)
        except ValueError:
            pass
        else:
            if isinstance(obj, dict):
                return obj
        start = text.find("{", start + 1)
    return None


@dataclass(frozen=True)
class ClaudeAgentSdkCall:
    """Env overrides and resolved ids for one `query()` call."""

    # ANTHROPIC_CUSTOM_HEADERS carries the guardrails API key in plaintext.
    env: dict[str, str] = field(repr=False)
    turn_id: str
    session_id: str


class ClaudeAgentSdkGuardrailsPlugin(SwitchTrustPlugin):
    """Routes a Claude Agent SDK one-shot `query()` call through the Switch Trust
    guardrails proxy, tagging it with the agent's identity and a fresh turn/session
    id, via the ``ANTHROPIC_BASE_URL`` and ``ANTHROPIC_CUSTOM_HEADERS`` env vars.

    The Claude Agent SDK spawns the ``claude`` CLI as a subprocess and exposes no
    header/transport override — ``ANTHROPIC_CUSTOM_HEADERS`` (read once, at
    subprocess startup) is the only lever available. That's exactly right for
    ``query()``: one call spawns one subprocess for exactly one turn, so a header
    set fixed for that subprocess's lifetime needs no further tracking. It does
    NOT support a long-lived, multi-turn subprocess (``ClaudeSDKClient``) — a
    future plugin version will cover that case.

    Usage:
        from switch_trust.plugins.claude_agent_sdk import ClaudeAgentSdkGuardrailsPlugin
        from claude_agent_sdk import query, ClaudeAgentOptions

        plugin = ClaudeAgentSdkGuardrailsPlugin(
            gateway_url="https://api.switchagents.ai",
            api_key="your-guardrails-api-key",
        )

        # Once per user message; reuse the same session_id for the whole conversation.
        call = plugin.for_query(session_id=conversation_id)
        options = ClaudeAgentOptions(env=call.env)
        async for message in query(prompt=user_message, options=options):
            ...

    The returned ``env`` also clears ``CLAUDE_CODE_USE_VERTEX``/``_BEDROCK``/
    ``_FOUNDRY``/``_GATEWAY``/``_MANTLE``/``_ANTHROPIC_AWS``/
    ``_ANTHROPIC_GOOGLE_CLOUD`` and ``CLAUDE_CODE_OAUTH_TOKEN``. If any of these
    is inherited from the host process, the CLI routes to that provider and
    ignores ``ANTHROPIC_BASE_URL``, silently skipping guardrails.

    A blocked prompt fails the ``query()`` call: the CLI yields an
    ``AssistantMessage`` whose text is ``"API Error: 400 {...}"`` with the
    gateway's JSON block response, then a ``ResultMessage`` (``is_error=True``)
    with the same text, then ``query()`` raises ``ResultError``. Pass any of them
    to ``detect_block()`` to get the policy and findings:

        try:
            async for message in query(prompt=user_message, options=options):
                if ClaudeAgentSdkGuardrailsPlugin.detect_block(message):
                    continue  # don't show the raw error text to the user
                ...
        except ResultError as e:
            block = ClaudeAgentSdkGuardrailsPlugin.detect_block(e)
            if block is None:
                raise
            ...  # block.policy_name, block.findings
    """

    name = "claude-agent-sdk-guardrails"
    _PROVIDER = "anthropic"

    # Cleared to "" in the returned env: if inherited from the host process, any of
    # these makes the CLI ignore ANTHROPIC_BASE_URL and bypass the gateway.
    _PROVIDER_ROUTING_ENV_VARS = (
        "CLAUDE_CODE_USE_VERTEX",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_FOUNDRY",
        "CLAUDE_CODE_USE_GATEWAY",
        "CLAUDE_CODE_USE_MANTLE",
        "CLAUDE_CODE_USE_ANTHROPIC_AWS",
        "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD",
        "CLAUDE_CODE_OAUTH_TOKEN",
    )

    def __init__(
        self,
        *,
        gateway_url: str | None = None,
        api_key: str | None = None,
        policy_id: str | None = None,
        require_guardrails: bool | None = None,
        dangerously_disable_guardrails: bool = False,
        allow_insecure_gateway: bool = False,
        load_dotenv: bool | str = False,
    ) -> None:
        if dangerously_disable_guardrails:
            if require_guardrails is True:
                raise ValueError(
                    "Conflicting options: dangerously_disable_guardrails=True "
                    "cannot be combined with require_guardrails=True."
                )
            self._require_guardrails: bool | None = False
        else:
            self._require_guardrails = require_guardrails
        self._config, self._config_from_constructor = _validate_and_build_config(
            gateway_url=gateway_url,
            api_key=api_key,
            llm_api_key=None,
            provider=self._PROVIDER,
            policy_id=policy_id,
            allow_insecure_gateway=allow_insecure_gateway,
            load_dotenv=load_dotenv,
        )

    def on_init(self, client: SwitchTrustClient) -> None:
        if self._require_guardrails is None:
            self._require_guardrails = client.require_guardrails
        self._config = _resolve_on_init(
            client,
            self._config,
            self._config_from_constructor,
            self._require_guardrails,
        )
        if not effective_require_guardrails(self._require_guardrails):
            warn_guardrails_disabled("ClaudeAgentSdkGuardrailsPlugin", self._config)

    def for_query(self, *, session_id: str | None = None) -> ClaudeAgentSdkCall:
        """Build the env overrides for one `query()` call. One call = one turn."""
        require = effective_require_guardrails(self._require_guardrails)
        turn_id = str(uuid.uuid4())
        resolved_session_id = session_id or str(uuid.uuid4())
        if _INVALID_SESSION_ID_CHARS.search(resolved_session_id):
            raise ValueError("session_id must not contain CR or LF characters.")

        if self._config is None:
            if require:
                raise SwitchTrustGuardrailsError(
                    "Guardrails configuration is required but no config was found. "
                    "Pass gateway_url and api_key to the plugin constructor or to "
                    "switch_trust.init()."
                )
            logger.warning(
                "No guardrails config found; Claude Agent SDK traffic is not "
                "routed through the guardrails proxy."
            )
            return ClaudeAgentSdkCall(
                env={}, turn_id=turn_id, session_id=resolved_session_id
            )

        headers = {
            **self._config.headers,
            "X-Agent-Session-Id": resolved_session_id,
            "X-Agent-Turn-Id": turn_id,
        }
        custom_headers = "\n".join(
            f"{name}: {value}" for name, value in headers.items()
        )

        env = {
            "ANTHROPIC_BASE_URL": self._config.base_url,
            "ANTHROPIC_CUSTOM_HEADERS": custom_headers,
        }
        for name in self._PROVIDER_ROUTING_ENV_VARS:
            env[name] = ""

        return ClaudeAgentSdkCall(
            env=env,
            turn_id=turn_id,
            session_id=resolved_session_id,
        )

    @staticmethod
    def detect_block(source: object) -> GuardrailBlock | None:
        """Return the guardrails block behind a failed ``query()``, or None.

        ``source`` is the ``AssistantMessage`` carrying the CLI's ``"API Error: ..."``
        text, the ``ResultMessage`` (``is_error=True``), the ``ResultError`` that
        ``query()`` raises, or their text. Only the gateway's own JSON body
        (``"code": "GUARDRAIL_BLOCKED"``) counts, so other failures — or a reply
        that merely mentions the code — return None.
        """
        if getattr(source, "is_error", True) is False:
            return None
        content = getattr(source, "content", None)
        if isinstance(source, str):
            text = source
        elif isinstance(content, list):
            text = "\n".join(
                block.text
                for block in content
                if isinstance(getattr(block, "text", None), str)
            )
        else:
            result = getattr(source, "result", None)
            text = result if isinstance(result, str) else str(source)
        if _GUARDRAIL_BLOCKED_CODE not in text:
            return None
        body = _first_json_object(text)
        if body is None or body.get("code") != _GUARDRAIL_BLOCKED_CODE:
            return None
        findings = body.get("findings")
        return GuardrailBlock(
            policy_id=body.get("policy_id"),
            policy_name=body.get("policy_name"),
            findings=findings if isinstance(findings, list) else [],
            message=body.get("error") or text,
        )
