"""Live LLM provider checks. Never run in CI: `uv run pytest -m live tests/live`.

Each test makes one or two real (free) model calls through the gateway.
"""

import secrets
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import BaseModel, Field

from app.core.config import Feature, load_settings
from app.core.http import create_http_client
from app.database.client import create_supabase_client
from app.database.repositories.usage import UsageRepository
from app.llm.base import ChatMessage
from app.llm.gateway import LLMGateway
from app.llm.providers import OpenAICompatibleProvider, build_providers
from app.llm.usage_tracker import UsageTracker
from app.schemas.llm import LLMProvider, LLMUsageRecord, RequestStatus, UsageTotals

pytestmark = pytest.mark.live

_settings = load_settings()
MESSAGES = (
    ChatMessage("system", "You are a concise assistant for an AI-engineering LinkedIn author."),
    ChatMessage("user", "Suggest one post topic about evaluating RAG systems."),
)


class TopicIdea(BaseModel):
    topic: str = Field(description="one-line post topic")
    angle: str = Field(description="what makes the angle distinctive")
    hashtags: list[str] = Field(min_length=3, max_length=5)
    caveat: str | None = Field(description="optional limitation worth mentioning")


class MemoryLedger:
    def __init__(self) -> None:
        self.records: list[LLMUsageRecord] = []

    def record(self, usage: LLMUsageRecord) -> None:
        self.records.append(usage)

    def totals_since(self, since: datetime) -> list[UsageTotals]:
        return []


@pytest.fixture(scope="module")
def http() -> httpx.Client:
    return create_http_client(_settings.llm_timeout_seconds)


def single(http: httpx.Client, name: LLMProvider) -> OpenAICompatibleProvider:
    matches = [p for p in build_providers(_settings, http) if p.name is name]
    if not matches:
        pytest.skip(f"{name} not configured")
    return matches[0]


@pytest.mark.parametrize("name", [LLMProvider.GROQ, LLMProvider.OPENROUTER])
def test_strict_structured_output_per_provider(http: httpx.Client, name: LLMProvider) -> None:
    provider = single(http, name)
    ledger = MemoryLedger()
    gateway = LLMGateway([provider], UsageTracker(ledger, {name: 5}))
    idea = gateway.generate_structured(
        task_name="live-test", messages=MESSAGES, schema=TopicIdea, max_output_tokens=400
    )
    assert idea.topic.strip()
    assert 3 <= len(idea.hashtags) <= 5
    assert ledger.records[-1].request_status is RequestStatus.SUCCESS
    assert ledger.records[-1].input_tokens > 0


@pytest.mark.parametrize("name", [LLMProvider.GROQ, LLMProvider.OPENROUTER])
def test_configured_model_is_healthy(http: httpx.Client, name: LLMProvider) -> None:
    health = single(http, name).check_model()
    assert health.available, health.detail


def test_usage_is_persisted_to_supabase(http: httpx.Client) -> None:
    if not _settings.features[Feature.DATABASE]:
        pytest.skip("database not configured")
    client = create_supabase_client(_settings)
    repo = UsageRepository(client)
    task = f"live-test-{secrets.token_hex(4)}"
    provider = build_providers(_settings, http)[0]
    gateway = LLMGateway([provider], UsageTracker(repo, {provider.name: 5}))
    try:
        text = gateway.generate_text(
            task_name=task,
            messages=(ChatMessage("user", "Reply with exactly: ok"),),
            max_output_tokens=20,
        )
        assert text
        totals = repo.totals_since(datetime.now(UTC) - timedelta(minutes=5))
        assert any(t.provider is provider.name and t.requests >= 1 for t in totals)
    finally:
        client.table("llm_usage").delete().eq("task_name", task).execute()
