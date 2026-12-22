"""Claude (Anthropic) provider.

- Official SDK, streaming, adaptive thinking (Claude Opus 5.5 default), effort from settings.
- Server-side refusal fallback enabled by default (``fallbacks="default"``).
- Prompt caching: automatic breakpoint on the last cacheable block; the system prompt is
  stable per organization (no timestamps or ids), so repeated turns reuse the cache.
- In chat the model gets NO tools: it can only produce text. Agents (phase 5) get tool
  definitions, but the model only *proposes* calls: the agent runtime validates the arguments,
  re-checks permissions and asks a person before any write (app/agents).
- Nothing about prompts or answers is logged here.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Protocol

import anthropic

from app.core.config import get_settings
from app.core.errors import AppError

FALLBACK_BETA = "server-side-fallback-2026-07-01"


@dataclass
class TurnResult:
    content: list[dict[str, Any]]   # exact assistant content blocks, for replay
    model: str
    stop_reason: str | None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    events: list[str] = field(default_factory=list)


class ProviderError(AppError):
    pass


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass
class ToolCall:
    id: str
    name: str
    input: Any            # untrusted: validated by the tool registry before anything runs


@dataclass
class ToolOutcome:
    call_id: str
    content: str
    is_error: bool = False


@dataclass
class AgentTurn:
    message: dict[str, Any]          # provider-native assistant message, replayed unchanged
    text: str
    tool_calls: list[ToolCall]
    model: str
    stop_reason: str | None          # "end", "tool_use", "max_tokens", "refusal" or provider-specific
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class StructuredResult:
    data: Any                        # parsed JSON; still untrusted: validated by the caller
    model: str
    stop_reason: str | None
    input_tokens: int = 0
    output_tokens: int = 0


class Provider(Protocol):
    """Provider-neutral contract. The agent runtime only sees these types, so replacing the
    provider means writing one adapter, not touching agents, tools or approvals."""

    name: str
    model: str

    def stream(self, system: str, messages: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
        """Yields {"type": "delta", "text"}, {"type": "reset"} and finally {"type": "final", "result"}."""
        ...

    def user_message(self, text: str) -> dict[str, Any]: ...

    def tool_results_message(self, outcomes: list[ToolOutcome]) -> dict[str, Any]: ...

    def agent_turn(self, system: str, messages: list[dict[str, Any]], tools: list[ToolSpec],
                   max_tokens: int) -> AgentTurn: ...

    def structured(self, system: str, messages: list[dict[str, Any]], schema: dict[str, Any],
                   max_tokens: int) -> StructuredResult:
        """One answer constrained to a JSON schema (meeting analysis). No tools."""
        ...


NOT_CONFIGURED = "El proveedor de IA no está configurado en el servidor."


def _not_configured(exc: TypeError) -> ProviderError:
    """Without any credential the SDK raises TypeError while building the request (nothing is sent)."""
    if "authentication" in str(exc).lower():
        return ProviderError(503, "ai_not_configured", NOT_CONFIGURED)
    raise exc


def _map_error(exc: Exception) -> ProviderError:
    if isinstance(exc, anthropic.AuthenticationError | anthropic.PermissionDeniedError):
        return ProviderError(503, "ai_auth", "La credencial del proveedor de IA no es válida o no tiene acceso.")
    if isinstance(exc, anthropic.RateLimitError):
        return ProviderError(429, "ai_rate_limited", "El proveedor de IA está limitando las solicitudes. "
                                                     "Intente en unos minutos.")
    if isinstance(exc, anthropic.APITimeoutError | anthropic.APIConnectionError):
        return ProviderError(503, "ai_unreachable", "No se pudo conectar con el proveedor de IA.")
    if isinstance(exc, anthropic.BadRequestError):
        return ProviderError(502, "ai_bad_request", "El proveedor de IA rechazó la solicitud.")
    if isinstance(exc, anthropic.APIStatusError):
        return ProviderError(502, "ai_provider_error", "El proveedor de IA devolvió un error. Intente de nuevo.")
    return ProviderError(502, "ai_provider_error", "Error inesperado con el proveedor de IA.")


class ClaudeProvider:
    name = "anthropic"

    def __init__(self) -> None:
        s = get_settings()
        self.model = s.ai_model
        self.effort = s.ai_effort
        self.max_tokens = s.ai_max_tokens
        key = (s.anthropic_api_key.get_secret_value().strip() if s.anthropic_api_key else "") or None
        try:
            # With no key, the SDK falls back to an `ant auth login` profile if one exists.
            self.client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
        except anthropic.AnthropicError:
            raise ProviderError(503, "ai_not_configured", NOT_CONFIGURED) from None

    def stream(self, system: str, messages: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
        try:
            with self.client.beta.messages.stream(
                model=self.model,
                max_tokens=self.max_tokens,
                system=[{"type": "text", "text": system}],
                messages=messages,
                output_config={"effort": self.effort},
                cache_control={"type": "ephemeral"},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            ) as stream:
                for event in stream:
                    if event.type == "content_block_start" and getattr(event.content_block, "type", "") == "fallback":
                        # The first model declined mid-answer: what was shown so far is discarded.
                        yield {"type": "reset"}
                    elif event.type == "text":
                        yield {"type": "delta", "text": event.text}
                final = stream.get_final_message()
        except anthropic.AnthropicError as exc:
            raise _map_error(exc) from None
        except TypeError as exc:
            raise _not_configured(exc) from None

        u = final.usage
        yield {"type": "final", "result": TurnResult(
            content=[b.model_dump(mode="json", exclude_none=True) for b in final.content],
            model=final.model,
            stop_reason=final.stop_reason,
            input_tokens=u.input_tokens or 0,
            output_tokens=u.output_tokens or 0,
            cache_read_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
            cache_write_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
        )}

    # ------------------------------------------------------------ agents (tool use)

    def user_message(self, text: str) -> dict[str, Any]:
        return {"role": "user", "content": [{"type": "text", "text": text}]}

    def tool_results_message(self, outcomes: list[ToolOutcome]) -> dict[str, Any]:
        return {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": o.call_id, "content": o.content, "is_error": o.is_error}
            for o in outcomes]}

    def agent_turn(self, system: str, messages: list[dict[str, Any]], tools: list[ToolSpec],
                   max_tokens: int) -> AgentTurn:
        try:
            with self.client.beta.messages.stream(
                model=self.model,
                max_tokens=max_tokens,
                system=[{"type": "text", "text": system}],
                messages=messages,
                tools=[{"name": t.name, "description": t.description, "input_schema": t.input_schema,
                        "eager_input_streaming": True} for t in tools],
                output_config={"effort": self.effort},
                cache_control={"type": "ephemeral"},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            ) as stream:
                final = stream.get_final_message()
        except anthropic.AnthropicError as exc:
            raise _map_error(exc) from None
        except TypeError as exc:
            raise _not_configured(exc) from None
        content = [b.model_dump(mode="json", exclude_none=True) for b in final.content]
        last_fallback = max((i for i, b in enumerate(content) if b.get("type") == "fallback"), default=-1)
        visible = content[last_fallback + 1:]
        stop = {"end_turn": "end", "tool_use": "tool_use"}.get(final.stop_reason or "", final.stop_reason)
        return AgentTurn(
            message={"role": "assistant", "content": content},
            text="".join(b.get("text", "") for b in visible if b.get("type") == "text").strip(),
            tool_calls=[ToolCall(id=b["id"], name=b.get("name", ""), input=b.get("input"))
                        for b in visible if b.get("type") == "tool_use"],
            model=final.model, stop_reason=stop,
            input_tokens=final.usage.input_tokens or 0, output_tokens=final.usage.output_tokens or 0)

    # ------------------------------------------------------------ structured output (meetings)

    def structured(self, system: str, messages: list[dict[str, Any]], schema: dict[str, Any],
                   max_tokens: int) -> StructuredResult:
        try:
            with self.client.beta.messages.stream(
                model=self.model,
                max_tokens=max_tokens,
                system=[{"type": "text", "text": system}],
                messages=messages,
                output_config={"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
                cache_control={"type": "ephemeral"},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            ) as stream:
                final = stream.get_final_message()
        except anthropic.AnthropicError as exc:
            raise _map_error(exc) from None
        except TypeError as exc:
            raise _not_configured(exc) from None
        content = [b.model_dump(mode="json", exclude_none=True) for b in final.content]
        last_fallback = max((i for i, b in enumerate(content) if b.get("type") == "fallback"), default=-1)
        text = "".join(b.get("text", "") for b in content[last_fallback + 1:] if b.get("type") == "text")
        data = None
        if final.stop_reason not in ("refusal", "max_tokens"):
            try:
                data = json.loads(text)
            except ValueError:
                data = None
        return StructuredResult(data=data, model=final.model, stop_reason=final.stop_reason,
                                input_tokens=final.usage.input_tokens or 0,
                                output_tokens=final.usage.output_tokens or 0)


_override: Provider | None = None


def get_provider() -> Provider:
    """Tests install a stand-in through ``set_provider``; production always uses Claude."""
    return _override if _override is not None else ClaudeProvider()


def set_provider(provider: Provider | None) -> None:
    global _override
    _override = provider
