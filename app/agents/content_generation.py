"""Daily Content Generation Agent (plan.md §5 Agent 5; T7.2-T7.4).

Three LLM steps implement the workflow's TopicSelector, BriefBuilder and PostWriter
contracts. Each makes one structured, schema-validated call through the gateway; the
deterministic parts around it are plain Python.

- `TopicAgent`. Input: research context and run. Output: `TopicChoice`.
  The format comes from the diversity rotation. A topic that repeats today's other post
  or a recent one is rejected and re-asked once, then fails the run. A topic without
  valid evidence becomes an explicitly opinion-only post (plan.md §8).
- `BriefAgent`. Input: topic, context and feedback. Output: `ResearchBrief`.
  Facts keep only sources the topic cited. Opinion-only topics need no call.
- `WriterAgent`. Input: brief, patterns, run and feedback. Output: `PostDraft`.
  `source_ids` are derived from the facts the writer says it used, never generated.

Tools: none (gateway only). Permissions: read-only; persistence is the DraftStore's job.
Failure: gateway errors propagate to the workflow run boundary (dead letter, non-zero exit).
Budget: at most 2 topic calls, one brief call and one writer call per attempt; the graph
caps attempts (`GraphLimits`).
"""

import logging
from collections.abc import Sequence
from datetime import date
from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.exceptions import InvalidOutputError, TopicSelectionError
from app.llm.gateway import LLMGateway
from app.prompts.generation_prompts import (
    CITATION_MARKER,
    brief_messages,
    topic_messages,
    writer_messages,
)
from app.schemas.content import HookStyle, Structure
from app.schemas.generation import (
    MAX_HASHTAGS,
    MIN_HASHTAGS,
    BriefFact,
    ContentFormat,
    ContextSource,
    PatternHint,
    PostDraft,
    ResearchBrief,
    ResearchContext,
    RunInfo,
    ScheduledSlot,
    TopicChoice,
)

log = logging.getLogger(__name__)

MAX_TOPIC_ATTEMPTS = 2
MAX_STYLE_ATTEMPTS = 2
MAX_TOPIC_SOURCES = 4
# Visible output only; the gateway adds the reasoning allowance. The writer's JSON is
# ~900 tokens: 1,400 truncated on OpenRouter's fallback model (2026-12-04).
TOPIC_TOKENS, BRIEF_TOKENS, WRITER_TOKENS = 500, 1_200, 2_000


# ---------------------------------------------------------------- LLM output schemas
class TopicProposal(BaseModel):
    topic: str = Field(min_length=3)
    angle: str = Field(min_length=3)
    rationale: str = Field(min_length=3)
    source_indices: list[int]
    opinion_only: bool


class FactProposal(BaseModel):
    statement: str = Field(min_length=3)
    source_indices: list[int]


class BriefProposal(BaseModel):
    facts: list[FactProposal]
    inferences: list[str]
    opinions: list[str]


class DraftProposal(BaseModel):
    hook: str = Field(min_length=1)
    body: str = Field(min_length=1)
    takeaway: str = Field(min_length=1)
    cta: str = Field(min_length=1)
    hashtags: list[str] = Field(min_length=MIN_HASHTAGS, max_length=MAX_HASHTAGS)
    fact_indices: list[int]
    hook_type: HookStyle
    structure: Structure


class DiversityHistory(Protocol):
    """What the agents need from the diversity ledger (`app/services/diversity.py`)."""

    def next_format(self, slot: ScheduledSlot, today: date) -> ContentFormat: ...

    def recent_styles(self, today: date) -> list[str]: ...

    def repeated_topic(self, topic: str, others: Sequence[str]) -> str | None: ...


def strip_citation_markers(text: str) -> str:
    """Controlled repair (CLAUDE.md §10): drop fact labels such as "(F0)" that models leave
    in prose. Meaning is unchanged; the validator still rejects any that remain."""
    stripped = CITATION_MARKER.sub("", text)
    return "\n".join(" ".join(line.split()).replace(" .", ".") for line in stripped.split("\n"))


def _pick[T](items: Sequence[T], indices: Sequence[int]) -> list[T]:
    """Items at valid indices, in order, without duplicates: an index the model invented
    is dropped, never trusted."""
    seen = dict.fromkeys(i for i in indices if 0 <= i < len(items))
    return [items[i] for i in seen]


def _unique_ids(groups: Sequence[Sequence[UUID]]) -> list[UUID]:
    return list(dict.fromkeys(i for group in groups for i in group))


def normalise_hashtags(tags: Sequence[str]) -> list[str]:
    """Strip '#' and whitespace, drop empties and case-insensitive duplicates."""
    cleaned: dict[str, str] = {}
    for tag in tags:
        word = "".join(tag.split()).lstrip("#")
        if word:
            cleaned.setdefault(word.lower(), word)
    return list(cleaned.values())[:MAX_HASHTAGS]


class TopicAgent:
    def __init__(self, gateway: LLMGateway, ledger: DiversityHistory) -> None:
        self._gateway = gateway
        self._ledger = ledger

    def select(self, context: ResearchContext, run: RunInfo) -> TopicChoice:
        content_format = self._ledger.next_format(run.slot, run.generation_date)
        avoid = [t for t in (context.other_slot_topic, *context.recent_topics) if t]
        fixed = run.requested_topic
        feedback: list[str] = []
        for _ in range(MAX_TOPIC_ATTEMPTS):
            proposal = self._gateway.generate_structured(
                task_name="topic_selection",
                messages=topic_messages(
                    context.sources, run.slot, content_format, avoid, feedback, fixed
                ),
                schema=TopicProposal,
                max_output_tokens=TOPIC_TOKENS,
                temperature=0.4,
                reasoning_effort="low",
            )
            # A topic the author chose is kept as asked, even if it repeats a recent one.
            repeat = None if fixed else self._ledger.repeated_topic(proposal.topic, avoid)
            if repeat is None:
                sources = _pick(context.sources, proposal.source_indices)[:MAX_TOPIC_SOURCES]
                return TopicChoice(
                    topic=fixed or proposal.topic,
                    angle=proposal.angle,
                    content_format=content_format,
                    rationale=proposal.rationale,
                    source_ids=[] if proposal.opinion_only else [s.id for s in sources],
                    # No valid evidence: an explicitly opinion-based post (plan.md §8).
                    opinion_only=proposal.opinion_only or not sources,
                )
            feedback = [f"'{proposal.topic}' repeats '{repeat}'. Choose a different topic."]
        raise TopicSelectionError(f"Every proposed topic repeated a recent one: {feedback[0]}")


class BriefAgent:
    def __init__(self, gateway: LLMGateway) -> None:
        self._gateway = gateway

    def build(
        self, topic: TopicChoice, context: ResearchContext, feedback: list[str]
    ) -> ResearchBrief:
        brief = ResearchBrief(
            topic=topic.topic,
            angle=topic.angle,
            content_format=topic.content_format,
            facts=[],
            inferences=[],
            opinions=[topic.angle],
            source_ids=[],
            opinion_only=True,
        )
        if topic.opinion_only:
            return brief  # nothing to extract: the post argues its angle, without facts
        by_id = {s.id: s for s in context.sources}
        sources: list[ContextSource] = [by_id[i] for i in topic.source_ids if i in by_id]
        proposal = self._gateway.generate_structured(
            task_name="research_brief",
            messages=brief_messages(topic.topic, topic.angle, sources, feedback),
            schema=BriefProposal,
            max_output_tokens=BRIEF_TOKENS,
            temperature=0.1,
            reasoning_effort="low",
        )
        facts = [
            BriefFact(statement=f.statement, source_ids=[s.id for s in cited])
            for f in proposal.facts
            if (cited := _pick(sources, f.source_indices))
        ]
        return brief.model_copy(
            update={
                "facts": facts,
                "inferences": proposal.inferences,
                "opinions": proposal.opinions,
                "source_ids": _unique_ids([f.source_ids for f in facts]),
                "opinion_only": False,
            }
        )


class WriterAgent:
    def __init__(self, gateway: LLMGateway, ledger: DiversityHistory) -> None:
        self._gateway = gateway
        self._ledger = ledger

    def write(
        self, brief: ResearchBrief, patterns: list[PatternHint], run: RunInfo, feedback: list[str]
    ) -> PostDraft:
        """One call; one more only if the draft reuses a recent hook + structure (plan.md
        §10). A second repeat is accepted and logged rather than failing a good post."""
        recent = self._ledger.recent_styles(run.generation_date)
        hints = [f"{p.name}: {p.description}" for p in patterns]
        notes = list(feedback)
        for attempt in range(MAX_STYLE_ATTEMPTS):
            proposal = self._gateway.generate_structured(
                task_name="post_generation",
                messages=writer_messages(brief, run.slot, hints, recent, notes),
                schema=DraftProposal,
                max_output_tokens=WRITER_TOKENS,
                temperature=0.7,
                reasoning_effort="low",
            )
            style = f"{proposal.hook_type.value} + {proposal.structure.value}"
            if style not in recent:
                break
            if attempt + 1 < MAX_STYLE_ATTEMPTS:
                notes = [*feedback, f"'{style}' was used recently: use another hook or structure"]
            else:
                log.warning("Draft reuses a recent hook and structure", extra={"style": style})
        hashtags = normalise_hashtags(proposal.hashtags)
        if len(hashtags) < MIN_HASHTAGS:
            raise InvalidOutputError(f"Writer returned only {len(hashtags)} distinct hashtags")
        used = _pick(brief.facts, proposal.fact_indices)
        return PostDraft(
            hook=strip_citation_markers(proposal.hook).strip(),
            body=strip_citation_markers(proposal.body).strip(),
            takeaway=strip_citation_markers(proposal.takeaway).strip(),
            cta=strip_citation_markers(proposal.cta).strip(),
            hashtags=hashtags,
            # Cited facts' sources; the brief's sources when the writer cited none.
            source_ids=_unique_ids([f.source_ids for f in used]) or list(brief.source_ids),
            content_format=brief.content_format,
            hook_type=proposal.hook_type.value,
            structure=proposal.structure.value,
        )
