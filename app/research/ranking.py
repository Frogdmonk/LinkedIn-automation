"""Deterministic research ranking (plan.md §8). No LLM calls.

    ResearchScore = 100 * (0.30·TopicRelevance + 0.25·SourceReliability + 0.20·Recency
                           + 0.15·TechnicalDepth + 0.10·PracticalRelevance)

Every component is in [0, 1]:
- **TopicRelevance:** distinct GenAI/agentic lexicon terms found, saturating at 3. The
  group with the most hits also gives the topic label. Zero hits means "not relevant".
- **SourceReliability:** a prior by source kind. Official lab feeds score highest. GitHub
  and Hugging Face scale with community signal (log of stars or likes). arXiv preprints
  are not peer reviewed (0.6).
- **Recency:** exponential decay with a 3-day half-life, so old developments are never
  presented as new.
- **TechnicalDepth:** distinct technical terms, saturating at 4. Papers get a floor.
- **PracticalRelevance:** whether code or weights are available (repos, models), plus
  hands-on wording.
An LLM-based refinement of depth and practicality can replace the two heuristics later
without changing this interface.
"""

import math
import re
from collections.abc import Mapping
from datetime import datetime

from app.schemas.research import CollectionMethod, ResearchSourceIn, ResearchTopic

WEIGHTS: Mapping[str, float] = {
    "topic": 0.30,
    "reliability": 0.25,
    "recency": 0.20,
    "depth": 0.15,
    "practical": 0.10,
}
RECENCY_HALF_LIFE_DAYS = 3.0
TOPIC_SATURATION = 3
DEPTH_SATURATION = 4

TOPIC_TERMS: Mapping[ResearchTopic, tuple[str, ...]] = {
    ResearchTopic.AGENTIC_AI: (
        "agent",
        "agentic",
        "multi-agent",
        "tool use",
        "tool-use",
        "function calling",
        "mcp",
        "model context protocol",
        "langgraph",
        "autonomous",
        "orchestrat",
        "planner",
    ),
    ResearchTopic.RAG_VECTOR_DB: (
        "rag",
        "retrieval",
        "vector",
        "embedding",
        "rerank",
        "semantic search",
        "knowledge graph",
        "hybrid search",
    ),
    ResearchTopic.AI_ENGINEERING: (
        "inference",
        "serving",
        "deploy",
        "latency",
        "quantiz",
        "fine-tun",
        "finetun",
        "lora",
        "eval",
        "observability",
        "gpu",
        "kv cache",
        "distill",
        "guardrail",
    ),
    ResearchTopic.GENERATIVE_AI: (
        "llm",
        "language model",
        "generative",
        "gpt",
        "diffusion",
        "multimodal",
        "reasoning",
        "transformer",
        "chatbot",
        "prompt",
        "text-generation",
    ),
}
DEPTH_TERMS = (
    "benchmark",
    "architecture",
    "algorithm",
    "throughput",
    "parameter",
    "training",
    "dataset",
    "ablation",
    "attention",
    "token",
    "context window",
    "evaluation",
)
PRACTICAL_TERMS = (
    "open-source",
    "open source",
    "release",
    "tutorial",
    "guide",
    "how to",
    "implementation",
    "sdk",
    "api",
    "library",
    "framework",
)
_PRACTICAL_BASE: Mapping[CollectionMethod, float] = {
    CollectionMethod.GITHUB_API: 0.9,
    CollectionMethod.HUGGINGFACE_API: 0.8,
    CollectionMethod.RSS: 0.6,
    CollectionMethod.ARXIV_API: 0.4,
}
_PAPER_DEPTH_FLOOR = 0.6


def _pattern(term: str) -> re.Pattern[str]:
    # Leading word boundary only, so "agent" also matches "agents" and "agentic".
    return re.compile(rf"\b{re.escape(term)}", re.IGNORECASE)


_TOPIC_PATTERNS = {topic: [(_pattern(t), t) for t in terms] for topic, terms in TOPIC_TERMS.items()}
_DEPTH_PATTERNS = [_pattern(t) for t in DEPTH_TERMS]
_PRACTICAL_PATTERNS = [_pattern(t) for t in PRACTICAL_TERMS]


def _text(source: ResearchSourceIn) -> str:
    return f"{source.source_title or ''} {source.summary or ''}"


def topic_hits(text: str) -> dict[ResearchTopic, set[str]]:
    """Distinct lexicon terms found, per topic group."""
    return {
        topic: {term for pattern, term in patterns if pattern.search(text)}
        for topic, patterns in _TOPIC_PATTERNS.items()
    }


def has_depth_signal(text: str) -> bool:
    return any(pattern.search(text) for pattern in _DEPTH_PATTERNS)


def classify_topic(text: str) -> tuple[ResearchTopic | None, float]:
    """Return (topic label, relevance in [0, 1]) from lexicon hits."""
    hits_by_topic = topic_hits(text)
    distinct = set().union(*hits_by_topic.values())
    if not distinct:
        return None, 0.0
    best = max(hits_by_topic, key=lambda topic: len(hits_by_topic[topic]))
    return best, min(len(distinct) / TOPIC_SATURATION, 1.0)


def _reliability(source: ResearchSourceIn) -> float:
    method = source.collection_method
    if method is CollectionMethod.RSS:
        return 0.9
    if method is CollectionMethod.ARXIV_API:
        return 0.6
    signal_key, saturation = {
        CollectionMethod.GITHUB_API: ("stars", 4.0),  # ~10k stars saturates
        CollectionMethod.HUGGINGFACE_API: ("likes", 3.0),  # ~1k likes saturates
    }.get(method, ("", 1.0))
    raw = source.metadata.get(signal_key)
    count = raw if isinstance(raw, int | float) and raw > 0 else 0
    return 0.4 + 0.5 * min(math.log10(count + 1) / saturation, 1.0)


def _recency(source: ResearchSourceIn, now: datetime) -> float:
    if source.publication_date is None:
        return 0.0
    age_days = max((now - source.publication_date).total_seconds() / 86_400, 0.0)
    return math.pow(0.5, age_days / RECENCY_HALF_LIFE_DAYS)


def _depth(source: ResearchSourceIn, text: str) -> float:
    hits = sum(1 for pattern in _DEPTH_PATTERNS if pattern.search(text))
    depth = min(hits / DEPTH_SATURATION, 1.0)
    if source.collection_method is CollectionMethod.ARXIV_API:
        depth = max(depth, _PAPER_DEPTH_FLOOR)
    return depth


def _practical(source: ResearchSourceIn, text: str) -> float:
    base = _PRACTICAL_BASE.get(source.collection_method, 0.5)
    bonus = 0.1 if any(pattern.search(text) for pattern in _PRACTICAL_PATTERNS) else 0.0
    return min(base + bonus, 1.0)


def rank_source(source: ResearchSourceIn, now: datetime) -> ResearchSourceIn:
    """Return a copy with `topic`, `reliability_score` and `research_score` set (0-100)."""
    text = _text(source)
    topic, relevance = classify_topic(text)
    components = {
        "topic": relevance,
        "reliability": _reliability(source),
        "recency": _recency(source, now),
        "depth": _depth(source, text),
        "practical": _practical(source, text),
    }
    score = 100 * sum(WEIGHTS[name] * value for name, value in components.items())
    return source.model_copy(
        update={
            "topic": topic,
            "reliability_score": round(100 * components["reliability"], 2),
            "research_score": round(score, 2),
        }
    )
