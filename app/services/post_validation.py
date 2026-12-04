"""Post validation (T7.5 factuality, T7.7 quality scoring): implements PostValidator.

Hard checks (deterministic, override any score):
- Factual: every significant number in the post appears in the research brief;
  opinion-only posts state no numbers; every claim the judge found maps to a real brief
  fact. Failures route back to the brief (plan.md §7).
- Quality: banned phrases, engagement bait, a CTA that is not a question, length,
  walls of text, markdown, emoji overuse. Failures route back to the writer.

Score (plan.md §10, 100 points): the judge scores the subjective criteria; research
support (15) is the share of claims backed by a brief fact. Below the minimum (default
80) the post fails, and the judge's issues become the rewrite feedback.
"""

import re
import unicodedata
from typing import Protocol

from app.agents.post_judge import JudgeReport
from app.prompts.generation_prompts import BANNED_PHRASES, CITATION_MARKER, ENGAGEMENT_BAIT
from app.schemas.generation import PostDraft, ResearchBrief, ValidationResult

RESEARCH_SUPPORT_POINTS = 15.0
MIN_BODY_WORDS, MAX_BODY_WORDS = 80, 350
MAX_POST_CHARS = 3_000  # LinkedIn's limit for a post's text
MAX_PARAGRAPH_WORDS = 90
MAX_EMOJIS = 2
_NUMBER = re.compile(r"\$?\d+(?:[.,]\d+)*\s?(?:%|x\b|\u00d7)?")
_UNIT_MARKS = "%x\u00d7"
_MARKDOWN = re.compile(r"(^|\n)\s*#{1,6}\s|\*\*|__|```")
_SUPPORT = re.compile(r"^([FIO])(\d+)$")
GENERAL_KNOWLEDGE = "G"
NOT_RESEARCH = (GENERAL_KNOWLEDGE, "O")  # support labels that are not research evidence
# "we fine-tuned", "I built": a fabricated first-hand experience (plan.md §10). Past-tense
# actions only (not "-eed" verbs), so "we need" or "I think" (opinion) stay allowed.
_FIRST_PERSON_ACTION = re.compile(
    r"\b(?:we|i)\s+(?:\w+ly\s+)?(?:[\w-]*[a-df-z]ed|built|ran|took|made|wrote|saw|found|shipped|"
    r"brought|chose|set up|put)\b",
    re.IGNORECASE,
)
_APOSTROPHES = str.maketrans({"\u2019": "'", "\u2018": "'"})


class Judge(Protocol):
    def review(self, draft: PostDraft, brief: ResearchBrief) -> JudgeReport: ...


def _digits(token: str) -> str:
    return re.sub(r"[^\d.]", "", token.replace(",", "")).rstrip(".")


def significant_numbers(text: str) -> set[str]:
    """Numbers that state a fact: two or more digits, a decimal, a percentage, a
    multiplier or money. Single digits ("3 steps", "GPT-4") are wording, not claims."""
    found = set()
    for match in _NUMBER.finditer(text):
        token = match.group().strip()
        digits = _digits(token)
        long_or_decimal = len(digits.replace(".", "")) >= 2 or "." in digits
        if long_or_decimal or token[-1] in _UNIT_MARKS or "$" in token:
            found.add(digits)
    return found


def _brief_text(brief: ResearchBrief) -> str:
    return " ".join(
        [brief.topic, brief.angle, *(f.statement for f in brief.facts), *brief.inferences,
         *brief.opinions]
    )  # fmt: skip


def grounding_issues(draft: PostDraft, brief: ResearchBrief) -> list[str]:
    text = f"{draft.hook}\n{draft.body}\n{draft.takeaway}\n{draft.cta}"
    issues = [
        f"'{m.group()}' presents work as the author's own experience: say who did it, in "
        "the third person"
        for m in _FIRST_PERSON_ACTION.finditer(text)
    ]
    numbers = significant_numbers(text)
    if brief.opinion_only and numbers:
        return [*issues, f"Opinion-only post states numbers {sorted(numbers)}: remove them"]
    unsupported = sorted(numbers - significant_numbers(_brief_text(brief)))
    return issues + [
        f"Number {n} is not in the research brief: remove it or use a brief fact"
        for n in unsupported
    ]


def _normalised(text: str) -> str:
    return unicodedata.normalize("NFKC", text).translate(_APOSTROPHES).lower()


def style_issues(draft: PostDraft) -> list[str]:
    text = _normalised(draft.rendered_text())
    issues = [f"Remove the phrase '{p}'" for p in BANNED_PHRASES if p in text]
    issues += [f"Remove engagement bait '{b}'" for b in ENGAGEMENT_BAIT if b in text]
    if "?" not in draft.cta:
        issues.append("The CTA must be a genuine question")
    words = len(draft.body.split())
    if not MIN_BODY_WORDS <= words <= MAX_BODY_WORDS:
        issues.append(f"Body has {words} words; write {MIN_BODY_WORDS}-{MAX_BODY_WORDS}")
    if len(draft.rendered_text()) > MAX_POST_CHARS:
        issues.append(f"Post exceeds LinkedIn's {MAX_POST_CHARS} characters")
    if any(len(p.split()) > MAX_PARAGRAPH_WORDS for p in draft.body.split("\n\n")):
        issues.append(f"Break paragraphs longer than {MAX_PARAGRAPH_WORDS} words")
    if CITATION_MARKER.search(draft.rendered_text()):
        issues.append("Remove citation markers such as [F2] or (fact 1) from the text")
    if _MARKDOWN.search(draft.body):
        issues.append("Remove markdown: LinkedIn shows it literally")
    if sum(1 for ch in text if ord(ch) >= 0x1F300) > MAX_EMOJIS:
        issues.append(f"Use at most {MAX_EMOJIS} emojis")
    return issues


def _label(support: str | None) -> str:
    return (support or "").strip().upper()


def is_supported(support: str | None, brief: ResearchBrief) -> bool:
    """True for general engineering knowledge (G) or a label naming a real brief fact
    (F<n>), inference (I<n>) or opinion (O<n>). An invented label counts as no support."""
    if _label(support) == GENERAL_KNOWLEDGE:
        return True
    match = _SUPPORT.match(_label(support))
    if match is None:
        return False
    counts = {"F": len(brief.facts), "I": len(brief.inferences), "O": len(brief.opinions)}
    return int(match.group(2)) < counts[match.group(1)]


def research_support(report: JudgeReport, brief: ResearchBrief) -> float:
    """15 x the share of research claims backed by a brief fact or inference. General
    knowledge and argued opinions are not research claims, so they are left out. An
    opinion-only post makes no research claims by design; a factual post without any has
    no research support."""
    claims = [c for c in report.claims if not _label(c.support).startswith(NOT_RESEARCH)]
    if not claims:
        return RESEARCH_SUPPORT_POINTS if brief.opinion_only else 0.0
    backed = sum(1 for c in claims if is_supported(c.support, brief))
    return round(RESEARCH_SUPPORT_POINTS * backed / len(claims), 2)


class PostValidationService:
    def __init__(self, judge: Judge, *, min_score: float) -> None:
        self._judge = judge
        self._min_score = min_score

    def validate(self, draft: PostDraft, brief: ResearchBrief) -> ValidationResult:
        factual = grounding_issues(draft, brief)
        quality = style_issues(draft)
        report = self._judge.review(draft, brief)
        factual += [
            f"Unsupported claim: {c.claim}"
            for c in report.claims
            if not is_supported(c.support, brief)
        ]
        breakdown = {k: float(v) for k, v in report.scores.model_dump().items()}
        breakdown["research_support"] = research_support(report, brief)
        score = round(sum(breakdown.values()), 2)
        if score < self._min_score:
            quality += [f"Quality score {score:.0f} is below {self._min_score:.0f}"]
            quality += report.issues
        return ValidationResult(
            passed=not factual and not quality,
            quality_score=score,
            quality_breakdown=breakdown,
            factual_issues=factual,
            quality_issues=quality,
        )
