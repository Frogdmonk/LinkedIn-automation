"""Generation evaluation (T7.10): deterministic checks against the labelled dataset, the
stored live baseline, and the regression comparison."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from app.core.exceptions import LLMUnavailableError
from app.prompts.generation_prompts import GENERATION_PROMPT_VERSION
from app.schemas.generation import (
    ImageChoice,
    OriginalityResult,
    PatternHint,
    PostDraft,
    ResearchBrief,
    RunInfo,
    ValidationResult,
)
from app.services.evaluation import (
    DatasetHistory,
    EvaluationSet,
    LiveServices,
    citations_valid,
    deterministic_report,
    live_report,
    load_dataset,
    regressions,
)
from app.services.originality import ShingleOriginalityChecker

pytestmark = pytest.mark.evaluation

HERE = Path(__file__).parent
DATA = load_dataset(HERE / "dataset.json")
BASELINE_FILE = HERE / "baseline.json"
BASELINE: dict[str, Any] | None = (
    json.loads(BASELINE_FILE.read_text(encoding="utf-8")) if BASELINE_FILE.exists() else None
)
# Shown in the -ra summary of every run until the live evaluation has been recorded.
needs_baseline = pytest.mark.skipif(
    BASELINE is None,
    reason="live baseline pending: run scripts/run_evaluation.py --update-baseline (T7.10)",
)
# Deterministic checks must agree with every label; the live baseline must clear these.
LIVE_THRESHOLDS = {
    "structured_output_validity": 1.0,
    "grounding": 0.75,
    "citation_correctness": 1.0,
    "originality": 1.0,
    "image_relevance": 0.75,
    "topic_relevance": 0.8,
}


def originality(data: EvaluationSet) -> ShingleOriginalityChecker:
    history = DatasetHistory(data.sources)
    return ShingleOriginalityChecker(history, history, max_similarity=0.3, recent_days=60)


def test_deterministic_checks_agree_with_every_label() -> None:
    report = deterministic_report(DATA, originality(DATA))
    assert report["mismatches"] == []
    assert set(report["metrics"].values()) == {1.0}
    assert set(report["metrics"]) == {
        "grounded",
        "style_clean",
        "original",
        "citations_valid",
        "duplicate_topics",
        "image_relevance",
    }


def test_dataset_covers_every_label_both_ways() -> None:
    for label in ("grounded", "style_clean", "original", "citations_valid"):
        assert {case.expect[label] for case in DATA.drafts} == {True, False}, label
    assert {dup for _, _, dup in DATA.topics} == {True, False}
    assert {brief.opinion_only for brief, _ in DATA.briefs.values()} == {True, False}


@needs_baseline
def test_baseline_matches_the_current_prompts() -> None:
    """A prompt change must be followed by `scripts/run_evaluation.py`, which compares the
    new outputs with this baseline and then records a new one."""
    assert BASELINE is not None
    assert BASELINE["prompt_version"] == GENERATION_PROMPT_VERSION
    assert {c["brief"] for c in BASELINE["cases"]} == set(DATA.briefs)


@needs_baseline
def test_baseline_meets_live_thresholds() -> None:
    assert BASELINE is not None
    metrics = BASELINE["metrics"]
    for name, minimum in LIVE_THRESHOLDS.items():
        assert metrics[name] >= minimum, name


def test_regressions_respect_tolerances() -> None:
    before = {"metrics": {"grounding": 1.0, "mean_quality_score": 85.0, "pass_rate": 0.75}}
    same = {"metrics": {"grounding": 0.95, "mean_quality_score": 81.0, "pass_rate": 0.75}}
    worse = {"metrics": {"grounding": 0.75, "mean_quality_score": 79.0}}
    assert regressions(same, before) == []
    assert regressions(worse, before) == [
        "grounding: 1.0 -> 0.75",
        "mean_quality_score: 85.0 -> 79.0",
        "pass_rate: 0.75 -> 0.0",
    ]


def test_citations_must_come_from_the_brief() -> None:
    brief = DATA.briefs["mcp"][0]
    case = next(c for c in DATA.drafts if c.case_id == "foreign_citation")
    assert not citations_valid(case.draft, brief)
    no_sources = case.draft.model_copy(update={"source_ids": []})
    assert not citations_valid(no_sources, brief)
    assert citations_valid(no_sources, DATA.briefs["autonomy"][0])


class ScriptedServices:
    """Deterministic stand-ins for the live writer, judge and planner (report mechanics)."""

    def __init__(self, failing_topics: set[str]) -> None:
        self.failing_topics = failing_topics

    def write(
        self, brief: ResearchBrief, patterns: list[PatternHint], run: RunInfo, feedback: list[str]
    ) -> PostDraft:
        if brief.topic in self.failing_topics:
            raise LLMUnavailableError("provider down")
        case = next(c for c in DATA.drafts if DATA.briefs[c.brief_key][0] == brief)
        return case.draft

    def validate(self, draft: PostDraft, brief: ResearchBrief) -> ValidationResult:
        return ValidationResult(
            passed=True,
            quality_score=84,
            quality_breakdown={"topic_relevance": 9.0},
            factual_issues=[],
            quality_issues=[],
        )

    def check(self, draft: PostDraft, brief: ResearchBrief) -> OriginalityResult:
        return OriginalityResult(passed=True, max_similarity=0.0)

    def find(self, draft: PostDraft, brief: ResearchBrief) -> ImageChoice | None:
        return None


def test_live_report_mechanics() -> None:
    fake = ScriptedServices({DATA.briefs["autonomy"][0].topic})
    services = LiveServices(fake, fake, fake, fake, describe_model="scripted")
    report = live_report(DATA, services, "test-v0")
    metrics = report["metrics"]
    assert report["prompt_version"] == "test-v0"
    assert datetime.fromisoformat(report["generated_at"]).tzinfo == UTC
    assert metrics["structured_output_validity"] == 0.75  # 3 of 4 briefs produced output
    assert metrics["pass_rate"] == 1.0
    assert metrics["image_relevance"] == 0.0
    assert metrics["topic_relevance"] == 0.9
    assert metrics["mean_quality_score"] == 84.0
    assert report["cases"][-1] == {
        "brief": "autonomy",
        "valid_output": False,
        "error": "provider down",
    }


def test_live_report_with_no_output_at_all() -> None:
    fake = ScriptedServices({brief.topic for brief, _ in DATA.briefs.values()})
    report = live_report(DATA, LiveServices(fake, fake, fake, fake, "scripted"), "v")
    assert set(report["metrics"].values()) == {0.0}  # no output earns no credit


def test_dataset_history_has_no_past_posts() -> None:
    history = DatasetHistory(DATA.sources)
    assert history.recent_post_texts(datetime.now(UTC)) == []
    assert history.diversity_entries(datetime.now(UTC).date()) == []
    assert history.source_texts([uuid4()]) == {}


def test_a_wrong_label_is_reported_as_a_mismatch() -> None:
    first = DATA.drafts[0]
    flipped = replace(first, expect={**first.expect, "grounded": not first.expect["grounded"]})
    data = replace(DATA, drafts=[flipped])
    report = deterministic_report(data, originality(data))
    assert report["mismatches"] == [f"{first.case_id}: grounded"]
    assert report["metrics"]["grounded"] == 0.0


class FailsFirstDraft(ScriptedServices):
    """The first validation of each brief fails; the rewrite gets its feedback and passes."""

    def __init__(self) -> None:
        super().__init__(set())
        self.feedback: list[list[str]] = []
        self.validations = 0

    def write(
        self, brief: ResearchBrief, patterns: list[PatternHint], run: RunInfo, feedback: list[str]
    ) -> PostDraft:
        self.feedback.append(feedback)
        return super().write(brief, patterns, run, feedback)

    def validate(self, draft: PostDraft, brief: ResearchBrief) -> ValidationResult:
        self.validations += 1
        passed = self.validations % 2 == 0
        return ValidationResult(
            passed=passed,
            quality_score=84 if passed else 70,
            quality_breakdown={"topic_relevance": 9.0},
            factual_issues=[] if passed else ["Unsupported claim: x"],
            quality_issues=[],
        )


def test_live_report_rewrites_a_failed_first_draft_once() -> None:
    fake = FailsFirstDraft()
    report = live_report(DATA, LiveServices(fake, fake, fake, fake, "scripted"), "v")
    assert report["metrics"]["first_draft_pass_rate"] == 0.0
    assert report["metrics"]["pass_rate"] == 1.0
    assert fake.feedback[:2] == [[], ["Unsupported claim: x"]]
