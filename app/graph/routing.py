"""Conditional routing (plan.md §7). Pure functions of state and limits.

- Factuality failure goes back to `prepare_research_brief` (with the issues as feedback,
  which the next draft also sees); once brief attempts are spent, to a rewrite.
- Quality or originality failure goes back to `generate_linkedin_post` (new angle).
- Any loop past its cap goes to `mark_failed`, so there is never an unbounded loop.
- Approval routes to `publish_approved_post`; rejection ends the run.
"""

from dataclasses import dataclass
from typing import Literal

from app.graph.state import GenerationState, load
from app.schemas.generation import ApprovalDecision, OriginalityResult, ValidationResult


@dataclass(frozen=True, slots=True)
class GraphLimits:
    max_brief_attempts: int = 2
    max_draft_attempts: int = 3
    recursion_limit: int = 40  # LangGraph super-steps; the default (10,007) is far too high


type AfterValidation = Literal[
    "check_originality", "prepare_research_brief", "generate_linkedin_post", "mark_failed"
]
type AfterOriginality = Literal["discover_relevant_image", "generate_linkedin_post", "mark_failed"]
type AfterApproval = Literal["publish_approved_post", "__end__"]


def route_after_validation(state: GenerationState, limits: GraphLimits) -> AfterValidation:
    result = load(state, "validation", ValidationResult)
    if result.passed:
        return "check_originality"
    if result.factual_issues and state.get("brief_attempts", 0) < limits.max_brief_attempts:
        return "prepare_research_brief"
    if state.get("draft_attempts", 0) < limits.max_draft_attempts:
        return "generate_linkedin_post"
    return "mark_failed"


def route_after_originality(state: GenerationState, limits: GraphLimits) -> AfterOriginality:
    result = load(state, "originality", OriginalityResult)
    if result.passed:
        return "discover_relevant_image"
    if state.get("draft_attempts", 0) < limits.max_draft_attempts:
        return "generate_linkedin_post"
    return "mark_failed"


def route_after_approval(state: GenerationState) -> AfterApproval:
    decision = load(state, "approval", ApprovalDecision)
    return "publish_approved_post" if decision.approved else "__end__"
