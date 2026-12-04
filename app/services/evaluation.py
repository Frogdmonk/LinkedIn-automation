"""Generation evaluation (T7.10, plan.md §14 "Agent evaluation tests").

The dataset (`tests/evaluation/dataset.json`) holds hand-written briefs, source texts,
drafts labelled with what each check must conclude, and topic pairs labelled duplicate or
not. Two evaluations use it:

- `deterministic_report`: no LLM. Measures how often each deterministic check agrees with
  its label: grounding, writing rules, originality, citation correctness, duplicate
  topics, structured-output validity and image relevance (the fallback visual is built
  from the post and passes the quality gate). Run in CI by `tests/evaluation`.
- `live_report`: the real writer, judge and visual planner write and score a post for
  every brief, with one rewrite on failure as the workflow does. Its report is the
  stored baseline (`tests/evaluation/baseline.json`), and `regressions` compares a new
  report with it. The evaluation test fails when the prompt
  version changes without a new baseline, so every prompt change gets a comparison run.
"""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from app.core.exceptions import AppError
from app.database.repositories.generation import DiversityEntry
from app.graph.services import ImageFinder, OriginalityChecker, PostValidator, PostWriter
from app.images.finder import DeterministicVisualFallback
from app.images.quality import design_problems
from app.schemas.generation import (
    PostDraft,
    ResearchBrief,
    RunInfo,
    ScheduledSlot,
)
from app.services.diversity import repeated_topic
from app.services.post_validation import grounding_issues, style_issues

EVALUATION_HASHTAGS = ["AIEngineering", "LLM", "AgenticAI"]
RATE_TOLERANCE = 0.1  # a rate may drop by this much before it counts as a regression
SCORE_TOLERANCE = 5.0  # quality points
_DAY = date(2026, 1, 1)  # fixed run date: evaluation never depends on the calendar


@dataclass(frozen=True, slots=True)
class LabelledDraft:
    case_id: str
    brief_key: str
    draft: PostDraft
    expect: dict[str, bool]


@dataclass(frozen=True, slots=True)
class EvaluationSet:
    sources: dict[UUID, str]
    briefs: dict[str, tuple[ResearchBrief, ScheduledSlot]]
    drafts: list[LabelledDraft]
    topics: list[tuple[str, list[str], bool]]


class DatasetHistory:
    """The dataset as the only history: its source texts, and no past posts or briefs, so
    an evaluation never depends on the database."""

    def __init__(self, sources: dict[UUID, str]) -> None:
        self._sources = sources

    def diversity_entries(self, since: date) -> list[DiversityEntry]:
        del since
        return []

    def source_texts(self, ids: Sequence[UUID]) -> dict[UUID, str]:
        return {i: self._sources[i] for i in ids if i in self._sources}

    def recent_post_texts(self, since: datetime, *, limit: int = 0) -> list[str]:
        del since, limit
        return []


def load_dataset(path: Path) -> EvaluationSet:
    raw: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    briefs = {
        key: (
            ResearchBrief.model_validate({k: v for k, v in item.items() if k != "slot"}),
            ScheduledSlot(item["slot"]),
        )
        for key, item in raw["briefs"].items()
    }
    drafts = [
        LabelledDraft(
            case_id=item["id"],
            brief_key=item["brief"],
            draft=PostDraft(
                hook=item["hook"],
                body=item["body"],
                takeaway=item["takeaway"],
                cta=item["cta"],
                hashtags=EVALUATION_HASHTAGS,
                source_ids=item["source_ids"],
                content_format=briefs[item["brief"]][0].content_format,
            ),
            expect=item["expect"],
        )
        for item in raw["drafts"]
    ]
    return EvaluationSet(
        sources={UUID(k): v for k, v in raw["sources"].items()},
        briefs=briefs,
        drafts=drafts,
        topics=[(t["topic"], t["avoid"], t["duplicate"]) for t in raw["topics"]],
    )


def citations_valid(draft: PostDraft, brief: ResearchBrief) -> bool:
    """Every cited source is one of the brief's, and a factual post cites at least one."""
    cited = set(draft.source_ids)
    return cited <= set(brief.source_ids) and (bool(cited) or brief.opinion_only)


def image_relevant(draft: PostDraft, brief: ResearchBrief) -> bool:
    """The deterministic visual passes the quality gate and is built from the post."""
    image = DeterministicVisualFallback().make(draft, brief)
    svg = image.svg_markup or ""
    return not design_problems(svg) and draft.hook.split()[0] in svg


def _accuracy(results: Sequence[bool]) -> float:
    """Share of True results; no results earn no credit."""
    return round(sum(results) / len(results), 4) if results else 0.0


def deterministic_report(data: EvaluationSet, originality: OriginalityChecker) -> dict[str, Any]:
    checks: dict[str, Callable[[PostDraft, ResearchBrief], bool]] = {
        "grounded": lambda d, b: not grounding_issues(d, b),
        "style_clean": lambda d, b: not style_issues(d),
        "original": lambda d, b: originality.check(d, b).passed,
        "citations_valid": citations_valid,
    }
    metrics: dict[str, float] = {}
    mismatches: list[str] = []
    for name, check in checks.items():
        agreed = []
        for case in data.drafts:
            brief = data.briefs[case.brief_key][0]
            ok = check(case.draft, brief) is case.expect[name]
            agreed.append(ok)
            if not ok:
                mismatches.append(f"{case.case_id}: {name}")
        metrics[name] = _accuracy(agreed)
    topic_hits = [(repeated_topic(t, avoid) is not None) is dup for t, avoid, dup in data.topics]
    metrics["duplicate_topics"] = _accuracy(topic_hits)
    mismatches += [
        f"topic: {t}" for (t, _, _), ok in zip(data.topics, topic_hits, strict=True) if not ok
    ]
    metrics["image_relevance"] = _accuracy(
        [image_relevant(c.draft, data.briefs[c.brief_key][0]) for c in data.drafts]
    )
    return {"metrics": metrics, "mismatches": mismatches}


@dataclass(frozen=True, slots=True)
class LiveServices:
    writer: PostWriter
    validator: PostValidator
    originality: OriginalityChecker
    images: ImageFinder
    describe_model: str


def live_report(data: EvaluationSet, services: LiveServices, prompt_version: str) -> dict[str, Any]:
    """Write, judge and illustrate one post per brief with the live services."""
    cases: list[dict[str, Any]] = []
    for key, (brief, slot) in data.briefs.items():
        run = RunInfo(execution_id=uuid4(), generation_date=_DAY, slot=slot, brief_id=uuid4())
        try:
            draft = services.writer.write(brief, [], run, [])
            result = services.validator.validate(draft, brief)
            first_passed = result.passed
            if not result.passed:  # one rewrite with the feedback, as the workflow does
                feedback = result.factual_issues + result.quality_issues
                draft = services.writer.write(brief, [], run, feedback)
                result = services.validator.validate(draft, brief)
        except AppError as exc:
            cases.append({"brief": key, "valid_output": False, "error": str(exc)})
            continue
        cases.append(
            {
                "brief": key,
                "valid_output": True,
                "first_draft_passed": first_passed,
                "passed": result.passed,
                "quality_score": result.quality_score,
                "topic_relevance": result.quality_breakdown.get("topic_relevance", 0.0) / 10,
                "grounded": not result.factual_issues,
                "style_clean": not style_issues(draft),
                "citations_valid": citations_valid(draft, brief),
                "original": services.originality.check(draft, brief).passed,
                "planned_visual": services.images.find(draft, brief) is not None,
                "issues": result.factual_issues + result.quality_issues,
            }
        )
    scored = [c for c in cases if c["valid_output"]]

    def rate(key: str) -> float:
        return _accuracy([bool(c[key]) for c in scored])

    metrics = {
        "structured_output_validity": _accuracy([c["valid_output"] for c in cases]),
        "first_draft_pass_rate": rate("first_draft_passed"),
        "pass_rate": rate("passed"),
        "grounding": rate("grounded"),
        "writing_quality": rate("style_clean"),
        "citation_correctness": rate("citations_valid"),
        "originality": rate("original"),
        "image_relevance": rate("planned_visual"),
        "topic_relevance": round(sum(c["topic_relevance"] for c in scored) / len(scored), 4)
        if scored
        else 0.0,
        "mean_quality_score": round(sum(c["quality_score"] for c in scored) / len(scored), 2)
        if scored
        else 0.0,
    }
    return {
        "prompt_version": prompt_version,
        "model": services.describe_model,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "metrics": metrics,
        "cases": cases,
    }


def regressions(current: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """Metrics that fell further than the tolerance since the baseline."""
    found = []
    for name, before in baseline["metrics"].items():
        after = current["metrics"].get(name, 0.0)
        tolerance = SCORE_TOLERANCE if name == "mean_quality_score" else RATE_TOLERANCE
        if after < before - tolerance:
            found.append(f"{name}: {before} -> {after}")
    return found
