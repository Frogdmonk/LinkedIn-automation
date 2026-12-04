import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.exceptions import ProviderError, RateLimitedError
from app.core.http import parse_duration_seconds
from app.llm.base import ChatMessage, CompletionRequest
from app.llm.providers import (
    DEFAULT_REASONING_ALLOWANCE_TOKENS,
    OpenAICompatibleProvider,
    ProviderConfig,
    build_providers,
)
from app.schemas.llm import LLMProvider

pytestmark = pytest.mark.unit

API_KEY = "gsk_" + "k" * 30
REQUEST = CompletionRequest(
    task_name="t",
    messages=(ChatMessage("system", "be brief"), ChatMessage("user", "hi")),
    max_output_tokens=100,
    temperature=0.3,
)


def provider(
    handler: Callable[[httpx.Request], httpx.Response],
    name: LLMProvider = LLMProvider.GROQ,
    model: str = "openai/gpt-oss-120b",
    **config: Any,
) -> OpenAICompatibleProvider:
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenAICompatibleProvider(
        ProviderConfig(
            name=name,
            base_url="https://llm.test/v1",
            api_key=SecretStr(API_KEY),
            model=model,
            max_request_tokens=6000,
            **config,
        ),
        http,
    )


def ok_body(content: str = "hello", **extra: Any) -> dict[str, Any]:
    return {
        "model": "openai/gpt-oss-120b",
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 7, **extra},
    }


class TestComplete:
    def test_success_parses_content_usage_and_rate_limit_headers(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json=ok_body(cost=0.0001),
                headers={
                    "x-ratelimit-remaining-tokens": "7902",
                    "x-ratelimit-reset-tokens": "735ms",
                },
            )

        result = provider(handler).complete(REQUEST)
        assert (result.content, result.input_tokens, result.output_tokens) == ("hello", 12, 7)
        assert result.cost_usd == pytest.approx(0.0001)
        assert result.finish_reason == "stop"
        assert result.rate_limit.remaining_tokens == 7902
        assert result.rate_limit.reset_tokens_seconds == pytest.approx(0.735)

    def test_request_body_and_headers(self) -> None:
        seen: dict[str, Any] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["url"] = str(request.url)
            seen["auth"] = request.headers["authorization"]
            seen["title"] = request.headers.get("x-openrouter-title")
            seen["body"] = json.loads(request.content)
            return httpx.Response(200, json=ok_body())

        schema_request = CompletionRequest(
            task_name="t",
            messages=REQUEST.messages,
            max_output_tokens=100,
            temperature=0.3,
            json_schema={"type": "object"},
            schema_name="Draft",
        )
        provider(
            handler,
            extra_body={"provider": {"require_parameters": True}},
            extra_headers={"X-OpenRouter-Title": "app"},
        ).complete(schema_request)
        body = seen["body"]
        assert seen["url"] == "https://llm.test/v1/chat/completions"
        assert seen["auth"] == f"Bearer {API_KEY}"
        assert seen["title"] == "app"
        assert body["max_tokens"] == 100 + DEFAULT_REASONING_ALLOWANCE_TOKENS
        assert body["stream"] is False
        assert body["messages"][1] == {"role": "user", "content": "hi"}
        assert body["response_format"]["json_schema"] == {
            "name": "Draft",
            "strict": True,
            "schema": {"type": "object"},
        }
        assert body["provider"] == {"require_parameters": True}

    def test_plain_text_request_has_no_response_format(self) -> None:
        bodies: list[dict[str, Any]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content))
            return httpx.Response(200, json=ok_body())

        provider(handler).complete(REQUEST)
        assert "response_format" not in bodies[0]

    def test_rate_limit_with_retry_after(self) -> None:
        handler = lambda r: httpx.Response(429, headers={"retry-after": "7"}, json={})  # noqa: E731
        with pytest.raises(RateLimitedError) as excinfo:
            provider(handler).complete(REQUEST)
        assert excinfo.value.retry_after == 7
        assert excinfo.value.retryable

    @pytest.mark.parametrize(
        ("status", "retryable"),
        [(503, True), (500, True), (400, False), (401, False), (402, False)],
    )
    def test_http_errors_map_retryability(self, status: int, retryable: bool) -> None:
        handler = lambda r: httpx.Response(status, json={"error": {"message": "nope"}})  # noqa: E731
        with pytest.raises(ProviderError, match=f"HTTP {status}: nope") as excinfo:
            provider(handler).complete(REQUEST)
        assert excinfo.value.retryable is retryable
        assert excinfo.value.status_code == status

    def test_groq_schema_validation_failure_is_retryable(self) -> None:
        body = {"error": {"code": "json_validate_failed", "message": "bad sample"}}
        handler = lambda r: httpx.Response(400, json=body)  # noqa: E731
        with pytest.raises(ProviderError, match="HTTP 400") as excinfo:
            provider(handler).complete(REQUEST)
        assert excinfo.value.retryable

    def test_openrouter_200_with_rate_limit_error_body(self) -> None:
        handler = lambda r: httpx.Response(200, json={"error": {"code": 429, "message": "slow"}})  # noqa: E731
        with pytest.raises(RateLimitedError):
            provider(handler, name=LLMProvider.OPENROUTER).complete(REQUEST)

    def test_openrouter_200_with_generic_error_body_is_retryable_502(self) -> None:
        handler = lambda r: httpx.Response(200, json={"error": {"message": "upstream died"}})  # noqa: E731
        with pytest.raises(ProviderError, match="HTTP 502") as excinfo:
            provider(handler, name=LLMProvider.OPENROUTER).complete(REQUEST)
        assert excinfo.value.retryable

    @pytest.mark.parametrize("body", [b"not json", b'{"choices": []}', b"[1, 2]"])
    def test_unexpected_shapes_are_retryable(self, body: bytes) -> None:
        handler = lambda r: httpx.Response(200, content=body)  # noqa: E731
        with pytest.raises(ProviderError, match="unexpected response shape") as excinfo:
            provider(handler).complete(REQUEST)
        assert excinfo.value.retryable

    @pytest.mark.parametrize(
        ("exc", "match"),
        [(httpx.ReadTimeout("slow"), "timed out"), (httpx.ConnectError("down"), "ConnectError")],
    )
    def test_transport_failures_are_retryable(self, exc: Exception, match: str) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise exc

        with pytest.raises(ProviderError, match=match) as excinfo:
            provider(handler).complete(REQUEST)
        assert excinfo.value.retryable

    def test_api_key_never_in_error_messages(self) -> None:
        handler = lambda r: httpx.Response(401, json={"error": {"message": "invalid key"}})  # noqa: E731
        with pytest.raises(ProviderError) as excinfo:
            provider(handler).complete(REQUEST)
        assert API_KEY not in str(excinfo.value)


@pytest.mark.parametrize(
    ("raw", "seconds"),
    [
        ("2", 2.0),
        ("0.5", 0.5),
        ("735ms", 0.735),
        ("1m26.4s", 86.4),
        ("2h", 7200.0),
        (None, None),
        ("", None),
        ("soon", None),
        ("1m-3s", None),
    ],
)
def test_parse_duration(raw: str | None, seconds: float | None) -> None:
    assert parse_duration_seconds(raw) == (pytest.approx(seconds) if seconds is not None else None)


def models_handler(
    models: list[dict[str, Any]], status: int = 200
) -> Callable[[httpx.Request], httpx.Response]:
    return lambda request: httpx.Response(status, json={"data": models})


FREE_ROUTER_MODEL = "nvidia/nemotron-3.5-super-vl:free"


class TestCheckModel:
    def test_groq_active_model(self) -> None:
        health = provider(
            models_handler([{"id": "openai/gpt-oss-120b", "active": True}])
        ).check_model()
        assert health.available
        assert health.detail == "ok"

    def test_groq_inactive_model(self) -> None:
        health = provider(
            models_handler([{"id": "openai/gpt-oss-120b", "active": False}])
        ).check_model()
        assert not health.available
        assert "not active" in health.detail

    def test_missing_model(self) -> None:
        health = provider(models_handler([{"id": "other"}])).check_model()
        assert health.detail == "model not listed by provider"

    def test_models_endpoint_failure(self) -> None:
        health = provider(models_handler([], status=500)).check_model()
        assert not health.available
        assert "models endpoint failed" in health.detail

    @pytest.mark.parametrize(
        ("entry", "expected"),
        [
            (
                {
                    "pricing": {"prompt": "0", "completion": "0"},
                    "supported_parameters": ["structured_outputs"],
                },
                "ok",
            ),
            (
                {
                    "pricing": {"prompt": "0.000001", "completion": "0"},
                    "supported_parameters": ["structured_outputs"],
                },
                "model is not free",
            ),
            (
                {"pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": ["tools"]},
                "model does not support structured outputs",
            ),
        ],
    )
    def test_openrouter_free_and_structured_requirements(
        self, entry: dict[str, Any], expected: str
    ) -> None:
        handler = models_handler([{"id": FREE_ROUTER_MODEL, **entry}])
        health = provider(
            handler, name=LLMProvider.OPENROUTER, model=FREE_ROUTER_MODEL
        ).check_model()
        assert health.detail == expected
        assert health.available is (expected == "ok")

    def test_openrouter_paid_model_id_is_rejected(self) -> None:
        handler = models_handler(
            [{"id": "vendor/paid", "pricing": {}, "supported_parameters": ["structured_outputs"]}]
        )
        health = provider(handler, name=LLMProvider.OPENROUTER, model="vendor/paid").check_model()
        assert health.detail == "model is not free"


class TestBuildProviders:
    def test_priority_order_and_settings(self) -> None:
        settings = Settings(
            _env_file=None,
            groq_api_key=SecretStr("gsk_x"),
            openrouter_api_key=SecretStr("sk-or-x"),
            openrouter_model=FREE_ROUTER_MODEL,
        )
        with httpx.Client() as http:
            built = build_providers(settings, http)
        assert [p.name for p in built] == [LLMProvider.GROQ, LLMProvider.OPENROUTER]
        assert built[0].max_request_tokens == settings.groq_max_request_tokens
        assert built[1].model == FREE_ROUTER_MODEL

    def test_unconfigured_providers_are_omitted(self) -> None:
        settings = Settings(_env_file=None, openrouter_api_key=SecretStr("sk-or-x"))
        with httpx.Client() as http:
            assert build_providers(settings, http) == []


def test_reasoning_allowance_is_configurable() -> None:
    handler = models_handler([])
    assert provider(handler, reasoning_allowance_tokens=0).reasoning_allowance_tokens == 0


def test_shared_http_client_configuration() -> None:
    from app.core.http import USER_AGENT, create_http_client

    with create_http_client(42.0) as http:
        assert http.timeout.read == 42.0
        assert http.timeout.connect == 10.0
        assert http.follow_redirects is False
        assert http.headers["user-agent"] == USER_AGENT


@pytest.mark.parametrize(
    ("style", "expected"),
    [("groq", {"reasoning_effort": "low"}), ("openrouter", {"reasoning": {"effort": "low"}})],
)
def test_reasoning_effort_uses_each_providers_parameter(
    style: str, expected: dict[str, Any]
) -> None:
    bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=ok_body())

    low = CompletionRequest(
        task_name="t",
        messages=REQUEST.messages,
        max_output_tokens=10,
        temperature=0,
        reasoning_effort="low",
    )
    provider(handler, reasoning_style=style).complete(low)
    assert {k: bodies[0][k] for k in expected} == expected


def test_build_gateway_requires_a_provider() -> None:
    from app.llm.gateway import LLMGateway, build_gateway

    class Ledger:
        def record(self, usage: object) -> None: ...

        def totals_since(self, since: object) -> list[Any]:
            return []

    with httpx.Client() as http:
        assert build_gateway(Settings(_env_file=None), http, Ledger()) is None
        configured = Settings(_env_file=None, groq_api_key=SecretStr("gsk_x"))
        assert isinstance(build_gateway(configured, http, Ledger()), LLMGateway)
