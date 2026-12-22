"""Claude (Anthropic) provider.

- Official SDK, streaming, adaptive thinking (Claude Opus 5.5 default), effort from settings.
- Server-side refusal fallback enabled by default (``fallbacks="default"``).
- Prompt caching: automatic breakpoint on the last cacheable block; the system prompt is
  stable per organization (no timestamps or ids), so repeated turns reuse the cache.
- The model gets NO tools: it can only produce text. Instructions hidden in documents cannot
  trigger actions, queries or messages.
- Nothing about prompts or answers is logged here.
"""

from __future__ import annotations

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


class Provider(Protocol):
    name: str
    model: str

    def stream(self, system: str, messages: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
        """Yields {"type": "delta", "text"}, {"type": "reset"} and finally {"type": "final", "result"}."""
        ...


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
            raise ProviderError(503, "ai_not_configured",
                                "El proveedor de IA no está configurado en el servidor.") from None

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


_override: Provider | None = None


def get_provider() -> Provider:
    """Tests install a stand-in through ``set_provider``; production always uses Claude."""
    return _override if _override is not None else ClaudeProvider()


def set_provider(provider: Provider | None) -> None:
    global _override
    _override = provider
