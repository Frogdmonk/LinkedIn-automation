"""LLM relevance check for creator posts (T4.7: rules first, LLM for the judgement call).

The deterministic pre-filter (`selection.post_topic`) catches obvious misses cheaply. The
LLM then separates practitioner content from commentary that merely mentions AI. Calls
are batched and marked non-essential, so they stop first when the daily budget runs low.
"""

from collections.abc import Sequence
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from app.llm.gateway import LLMGateway
from app.prompts.research_prompts import relevance_messages
from app.research.creators.base import PlatformPost

DEFAULT_BATCH_SIZE = 15
# Generous: about 25 tokens per item plus JSON framing. Reasoning effort is "low" because
# this is simple classification; on medium, a 25-post batch exhausted the token budget
# (observed live 2026-12-04).
MAX_OUTPUT_TOKENS = 1_200


class PostRelevance(BaseModel):
    index: int = Field(ge=0)
    relevant: bool
    kind: Literal["technical", "educational", "opinion", "off_topic"]


class RelevanceBatch(BaseModel):
    items: list[PostRelevance]


class RelevanceClassifier(Protocol):
    def relevant_post_ids(self, posts: Sequence[PlatformPost]) -> set[str]: ...


class LLMRelevanceClassifier:
    def __init__(self, gateway: LLMGateway, *, batch_size: int = DEFAULT_BATCH_SIZE) -> None:
        self._gateway = gateway
        self._batch_size = batch_size

    def relevant_post_ids(self, posts: Sequence[PlatformPost]) -> set[str]:
        """IDs of posts judged relevant. A post the model omits counts as not relevant."""
        relevant: set[str] = set()
        for start in range(0, len(posts), self._batch_size):
            batch = posts[start : start + self._batch_size]
            result = self._gateway.generate_structured(
                task_name="creator_post_relevance",
                messages=relevance_messages([p.text for p in batch]),
                schema=RelevanceBatch,
                max_output_tokens=MAX_OUTPUT_TOKENS,
                temperature=0.0,
                essential=False,
                reasoning_effort="low",
            )
            relevant.update(
                batch[item.index].post_id
                for item in result.items
                if item.relevant and item.index < len(batch)
            )
        return relevant
