"""OpenAI-compatible chat providers: Groq (primary) and OpenRouter (fallback). See D-008.

Both providers speak the same protocol, so one class is configured twice instead of
maintaining two near-identical modules (CLAUDE.md §5; recorded as D-016).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx
from pydantic import SecretStr

from app.core.config import Settings
from app.core.exceptions import ProviderError, RateLimitedError
from app.core.http import parse_duration_seconds
from app.llm.base import CompletionRequest, CompletionResult, ModelHealth, RateLimitSnapshot
from app.schemas.llm import LLMProvider

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
# Both default models spend hidden reasoning tokens before answering (observed live:
# ~300 for a tiny reply), so this is added on top of the caller's visible-output budget.
DEFAULT_REASONING_ALLOWANCE_TOKENS = 1_024
_RETRYABLE_STATUS = frozenset({408, 409, 500, 502, 503, 504})
# Groq returns 400 `json_validate_failed` when a sampled output misses the strict schema.
# That is a property of one generation, not of the request, so retrying can succeed.
_RETRYABLE_ERROR_CODES = frozenset({"json_validate_failed"})
_MAX_ERROR_TEXT = 200


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    name: LLMProvider
    base_url: str
    api_key: SecretStr
    model: str
    max_request_tokens: int
    reasoning_allowance_tokens: int = DEFAULT_REASONING_ALLOWANCE_TOKENS
    extra_body: Mapping[str, Any] = field(default_factory=dict)
    extra_headers: Mapping[str, str] = field(default_factory=dict)
    # How this provider spells reasoning effort: Groq takes a top-level `reasoning_effort`,
    # OpenRouter takes `reasoning: {effort}` (both verified live 2026-12-04).
    reasoning_style: Literal["groq", "openrouter"] = "groq"


def _int_header(headers: httpx.Headers, name: str) -> int | None:
    value = headers.get(name)
    return int(value) if value is not None and value.isdigit() else None


class OpenAICompatibleProvider:
    def __init__(self, config: ProviderConfig, http: httpx.Client) -> None:
        self._config = config
        self._http = http

    @property
    def name(self) -> LLMProvider:
        return self._config.name

    @property
    def model(self) -> str:
        return self._config.model

    @property
    def max_request_tokens(self) -> int:
        return self._config.max_request_tokens

    @property
    def reasoning_allowance_tokens(self) -> int:
        return self._config.reasoning_allowance_tokens

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._config.api_key.get_secret_value()}",
            **self._config.extra_headers,
        }

    def complete(self, request: CompletionRequest) -> CompletionResult:
        body: dict[str, Any] = {
            "model": self._config.model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "max_tokens": request.max_output_tokens + self._config.reasoning_allowance_tokens,
            "temperature": request.temperature,
            "stream": False,  # Groq structured outputs do not support streaming
            **self._config.extra_body,
        }
        if request.reasoning_effort is not None:
            if self._config.reasoning_style == "groq":
                body["reasoning_effort"] = request.reasoning_effort
            else:
                body["reasoning"] = {"effort": request.reasoning_effort}
        if request.json_schema is not None:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": request.schema_name,
                    "strict": True,
                    "schema": request.json_schema,
                },
            }
        try:
            response = self._http.post(
                f"{self._config.base_url}/chat/completions", json=body, headers=self._headers()
            )
        except httpx.TimeoutException:
            raise ProviderError(f"{self.name} request timed out", retryable=True) from None
        except httpx.TransportError as exc:
            raise ProviderError(
                f"{self.name} transport error: {type(exc).__name__}", retryable=True
            ) from None
        return self._parse(response)

    def _parse(self, response: httpx.Response) -> CompletionResult:
        try:
            payload: Any = response.json()
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        error = payload.get("error")
        # OpenRouter can return HTTP 200 with an error object (D-008).
        status = response.status_code
        if status < 400 and isinstance(error, dict):
            code = error.get("code")
            status = code if isinstance(code, int) and code >= 400 else 502
        if status == 429:
            raise RateLimitedError(
                f"{self.name} rate limited",
                retry_after=parse_duration_seconds(response.headers.get("retry-after")),
            )
        if status >= 400:
            message = str(error.get("message", "")) if isinstance(error, dict) else ""
            raise ProviderError(
                f"{self.name} HTTP {status}: {message[:_MAX_ERROR_TEXT]}",
                retryable=status in _RETRYABLE_STATUS
                or (isinstance(error, dict) and error.get("code") in _RETRYABLE_ERROR_CODES),
                status_code=status,
            )
        try:
            choice = payload["choices"][0]
            content = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError, AttributeError):
            raise ProviderError(
                f"{self.name} returned an unexpected response shape", retryable=True
            ) from None
        usage = payload.get("usage") or {}
        return CompletionResult(
            content=content,
            model=str(payload.get("model") or self._config.model),
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            cost_usd=float(usage.get("cost") or 0.0),
            finish_reason=choice.get("finish_reason"),
            rate_limit=RateLimitSnapshot(
                remaining_tokens=_int_header(response.headers, "x-ratelimit-remaining-tokens"),
                reset_tokens_seconds=parse_duration_seconds(
                    response.headers.get("x-ratelimit-reset-tokens")
                ),
            ),
        )

    def check_model(self) -> ModelHealth:
        """Verify the configured model exists (and, for OpenRouter, is free and supports
        structured outputs) before production runs (plan.md §6)."""
        try:
            response = self._http.get(f"{self._config.base_url}/models", headers=self._headers())
            response.raise_for_status()
            models = response.json().get("data", [])
        except (httpx.HTTPError, ValueError) as exc:
            return self._health(
                available=False, detail=f"models endpoint failed: {type(exc).__name__}"
            )
        entry = next((m for m in models if m.get("id") == self.model), None)
        if entry is None:
            return self._health(available=False, detail="model not listed by provider")
        problem = self._model_problem(entry)
        return self._health(available=problem is None, detail=problem or "ok")

    def _model_problem(self, entry: Mapping[str, Any]) -> str | None:
        if self.name is LLMProvider.GROQ:
            return None if entry.get("active", True) else "model is not active"
        pricing = entry.get("pricing") or {}
        if not self.model.endswith(":free") or any(
            str(pricing.get(k, "0")) not in {"0", "0.0"} for k in ("prompt", "completion")
        ):
            return "model is not free"
        if "structured_outputs" not in (entry.get("supported_parameters") or []):
            return "model does not support structured outputs"
        return None

    def _health(self, *, available: bool, detail: str) -> ModelHealth:
        return ModelHealth(provider=self.name, model=self.model, available=available, detail=detail)


def build_providers(settings: Settings, http: httpx.Client) -> list[OpenAICompatibleProvider]:
    """Configured providers in priority order: Groq first, then the OpenRouter fallback."""
    providers: list[OpenAICompatibleProvider] = []
    if settings.groq_api_key is not None:
        providers.append(
            OpenAICompatibleProvider(
                ProviderConfig(
                    name=LLMProvider.GROQ,
                    base_url=GROQ_BASE_URL,
                    api_key=settings.groq_api_key,
                    model=settings.groq_model,
                    max_request_tokens=settings.groq_max_request_tokens,
                ),
                http,
            )
        )
    if settings.openrouter_api_key is not None and settings.openrouter_model is not None:
        providers.append(
            OpenAICompatibleProvider(
                ProviderConfig(
                    name=LLMProvider.OPENROUTER,
                    base_url=OPENROUTER_BASE_URL,
                    api_key=settings.openrouter_api_key,
                    model=settings.openrouter_model,
                    max_request_tokens=settings.openrouter_max_request_tokens,
                    # Route only to endpoints that honour response_format (D-008).
                    extra_body={"provider": {"require_parameters": True}},
                    extra_headers={"X-OpenRouter-Title": "linkedin-content-agent"},
                    reasoning_style="openrouter",
                ),
                http,
            )
        )
    return providers
