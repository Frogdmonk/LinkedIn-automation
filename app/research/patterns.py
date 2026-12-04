"""Deterministic pattern aggregation from classified posts (plan.md §5 Agent 4). Pure.

A pattern is one taxonomy value (for example `hook:contrarian`) or one hook+structure
combination, observed in at least `MIN_PATTERN_EVIDENCE` posts.
- **confidence:** the share of total engagement carried by the posts that use it, which
  measures how much of what performed well relies on the pattern, not just how often it
  appears.
- **topic:** the most common topic among the supporting posts.
"""

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.schemas.content import MIN_PATTERN_EVIDENCE, ContentFeatures, ContentPatternIn

# Our own generic descriptions. No creator text is ever used.
DESCRIPTIONS: Mapping[str, str] = {
    "hook:bold_claim": "Open with a confident, specific claim the post then backs up.",
    "hook:question": "Open with a sharp question the reader wants answered.",
    "hook:statistic": "Open with a concrete number or measured result.",
    "hook:story_opening": "Open in the middle of a concrete situation.",
    "hook:contrarian": "Open by challenging a common belief, then justify it.",
    "hook:how_to_promise": "Open by promising a practical outcome the post delivers.",
    "hook:news_hook": "Open with a recent release or development and why it matters.",
    "hook:list_teaser": "Open by announcing a short list of takeaways.",
    "hook:other": "Uncategorised opening.",
    "structure:listicle": "Numbered or bulleted points, one idea each.",
    "structure:step_by_step": "Ordered steps a practitioner can follow.",
    "structure:problem_solution": "State a concrete problem, then the approach that solves it.",
    "structure:story_lesson": "A short narrative that ends in an explicit lesson.",
    "structure:comparison": "Contrast two tools, approaches or results side by side.",
    "structure:myth_vs_reality": "Name a misconception, then correct it with evidence.",
    "structure:single_insight": "One focused insight developed in depth.",
    "structure:announcement": "Share a release or result and its implications.",
    "structure:other": "Uncategorised structure.",
    "device:concrete_example": "Ground the point in a specific, concrete example.",
    "device:code_or_command": "Include a short code snippet, command or config.",
    "device:numbers_benchmarks": "Support claims with measured numbers or benchmarks.",
    "device:personal_experience": "Draw on first-hand experience (never fabricated).",
    "device:analogy": "Explain a technical idea through an analogy.",
    "device:link_resource": "Point to a primary resource for depth.",
    "device:open_question": "Leave the reader with a genuine open question.",
    "device:visual_reference": "Refer to a diagram, chart or screenshot.",
    "cta:question_to_audience": "Close by asking readers for their experience or view.",
    "cta:link_click": "Close by pointing to a resource.",
    "cta:follow_share": "Close with a follow or share request.",
    "cta:none": "Close without an explicit call to action.",
}


@dataclass(frozen=True, slots=True)
class AnalysedPost:
    post_id: UUID
    features: ContentFeatures
    engagement_score: float | None
    topic: str | None
    post_date: datetime | None


def _pattern_keys(features: ContentFeatures) -> list[str]:
    keys = [
        f"hook:{features.hook_style.value}",
        f"structure:{features.structure.value}",
        f"cta:{features.cta_style.value}",
        f"combo:{features.hook_style.value}+{features.structure.value}",
    ]
    keys.extend(f"device:{device.value}" for device in set(features.devices))
    return keys


def _description(key: str) -> str:
    if key.startswith("combo:"):
        hook, structure = key.removeprefix("combo:").split("+")
        return f"{DESCRIPTIONS[f'hook:{hook}']} Then: {DESCRIPTIONS[f'structure:{structure}']}"
    return DESCRIPTIONS[key]


def aggregate_patterns(posts: Sequence[AnalysedPost]) -> list[ContentPatternIn]:
    """Patterns with enough evidence, strongest (by confidence) first. `other`
    categories are not reported as patterns."""
    supporting: dict[str, list[AnalysedPost]] = defaultdict(list)
    for post in posts:
        for key in _pattern_keys(post.features):
            if not key.endswith(":other") and "+other" not in key and "other+" not in key:
                supporting[key].append(post)

    weight = {p.post_id: max(p.engagement_score or 0.0, 0.0) for p in posts}
    total = sum(weight.values())
    patterns = []
    for key, items in supporting.items():
        if len(items) < MIN_PATTERN_EVIDENCE:
            continue
        share = sum(weight[p.post_id] for p in items) / total if total else len(items) / len(posts)
        topics = Counter(p.topic for p in items if p.topic)
        dates = [p.post_date for p in items if p.post_date is not None]
        patterns.append(
            ContentPatternIn(
                pattern_name=key,
                description=_description(key),
                topic=topics.most_common(1)[0][0] if topics else None,
                evidence_count=len(items),
                supporting_source_ids=sorted(p.post_id for p in items),
                confidence_score=round(min(share, 1.0), 4),
                last_observed_at=max(dates) if dates else None,
            )
        )
    patterns.sort(
        key=lambda p: (p.confidence_score, p.evidence_count, p.pattern_name), reverse=True
    )
    return patterns
