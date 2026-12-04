"""Post Judge (T7.5, T7.7): the LLM part of validation.

Typed input: the post text and its research brief. Typed output: `JudgeReport`, holding:
- every factual claim, mapped to the brief fact or inference supporting it (or none);
- scores for the subjective rubric criteria of plan.md §10;
- concrete issues for a rewrite.

Tools: none. Calls: one per validation, essential (a draft is never saved unjudged).
Deterministic checks and the final verdict live in `app/services/post_validation.py`; the
judge only reports.
"""

from pydantic import BaseModel, Field

from app.llm.gateway import LLMGateway
from app.prompts.generation_prompts import judge_messages
from app.schemas.generation import PostDraft, ResearchBrief

MAX_OUTPUT_TOKENS = 1_200


class ClaimCheck(BaseModel):
    claim: str
    # "F2"/"I0"/"O1": a brief fact, inference or opinion; "G": textbook engineering
    # knowledge; None: unsupported.
    support: str | None


class RubricScores(BaseModel):
    """The LLM-judged criteria of the plan.md §10 rubric. Research support (15 points) is
    computed deterministically from the claim mapping instead."""

    technical_accuracy: int = Field(ge=0, le=20)
    originality: int = Field(ge=0, le=20)
    hook_quality: int = Field(ge=0, le=10)
    readability: int = Field(ge=0, le=10)
    practical_usefulness: int = Field(ge=0, le=10)
    topic_relevance: int = Field(ge=0, le=10)
    engagement_potential: int = Field(ge=0, le=5)


class JudgeReport(BaseModel):
    claims: list[ClaimCheck]
    scores: RubricScores
    issues: list[str]


class PostJudge:
    def __init__(self, gateway: LLMGateway) -> None:
        self._gateway = gateway

    def review(self, draft: PostDraft, brief: ResearchBrief) -> JudgeReport:
        return self._gateway.generate_structured(
            task_name="post_review",
            messages=judge_messages(draft.rendered_text(), brief),
            schema=JudgeReport,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            temperature=0.0,
            reasoning_effort="medium",
        )
