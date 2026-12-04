"""Content Intelligence Agent (plan.md §5 Agent 4): classify how top posts are written.

Typed input: post texts. Typed output: `ContentFeatures` per post index.
Tools: none (LLM gateway only). Permissions: read-only; persistence is done by the service.
Failure: gateway errors propagate to the service, which degrades to cached features.
Retry limits: the gateway's bounded policy.
"""

from collections.abc import Sequence

from pydantic import BaseModel, Field

from app.llm.gateway import LLMGateway
from app.prompts.research_prompts import features_messages
from app.research.patterns import DESCRIPTIONS
from app.schemas.content import ContentFeatures

DEFAULT_BATCH_SIZE = 6  # ~6 x 375 tokens of post text fits Groq's per-request ceiling
MAX_OUTPUT_TOKENS = 900


class FeatureItem(BaseModel):
    index: int = Field(ge=0)
    features: ContentFeatures


class FeatureBatch(BaseModel):
    items: list[FeatureItem]


class ContentFeatureExtractor:
    def __init__(self, gateway: LLMGateway, *, batch_size: int = DEFAULT_BATCH_SIZE) -> None:
        self._gateway = gateway
        self._batch_size = batch_size

    def extract(self, texts: Sequence[str]) -> dict[int, ContentFeatures]:
        """Features keyed by input index. Posts the model omits are simply absent."""
        features: dict[int, ContentFeatures] = {}
        for start in range(0, len(texts), self._batch_size):
            batch = texts[start : start + self._batch_size]
            result = self._gateway.generate_structured(
                task_name="content_features",
                messages=features_messages(batch, DESCRIPTIONS),
                schema=FeatureBatch,
                max_output_tokens=MAX_OUTPUT_TOKENS,
                temperature=0.0,
                essential=False,
                reasoning_effort="low",
            )
            for item in result.items:
                if item.index < len(batch):
                    features[start + item.index] = item.features
        return features
