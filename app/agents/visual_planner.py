"""Visual Planner Agent (T6.4, D-020): post draft to a structured design spec.

Typed input: PostDraft (plus, for revisions, the failed design and its problems).
Typed output: VisualPlan.
Tools: none (LLM gateway only).
Calls: one per post, plus at most one revision. Both are non-essential and use low
reasoning effort. On failure, the image finder returns nothing and the deterministic
fallback design is used (plan.md §7).
"""

from collections.abc import Sequence

from app.llm.base import ChatMessage
from app.llm.gateway import LLMGateway
from app.prompts.image_prompts import revision_messages, visual_messages
from app.schemas.generation import PostDraft, ResearchBrief
from app.schemas.image import VisualDesign, VisualPlan

# Room for the JSON plus a reasoning model's hidden tokens: OpenRouter's fallback model
# exhausted 900 + 1,024 tokens before answering (observed live 2026-12-04).
MAX_OUTPUT_TOKENS = 1_500


class VisualPlanner:
    def __init__(self, gateway: LLMGateway) -> None:
        self._gateway = gateway

    def plan(self, draft: PostDraft, brief: ResearchBrief) -> VisualPlan:
        """`brief` is part of the planning contract; the design is grounded in the draft,
        which already reflects the brief's facts."""
        del brief
        return self._call("visual_plan", visual_messages(draft))

    def revise(
        self,
        draft: PostDraft,
        brief: ResearchBrief,
        previous: VisualDesign,
        problems: Sequence[str],
    ) -> VisualPlan:
        del brief
        return self._call("visual_plan_revision", revision_messages(draft, previous, problems))

    def _call(self, task: str, messages: list[ChatMessage]) -> VisualPlan:
        return self._gateway.generate_structured(
            task_name=task,
            messages=messages,
            schema=VisualPlan,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            temperature=0.3,
            essential=False,
            reasoning_effort="low",
        )
