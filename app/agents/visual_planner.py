"""Visual Planner Agent (T6.4): post draft to diagram spec plus photo-search phrases.

Typed input: PostDraft. Typed output: VisualPlan. Tools: none (LLM gateway only).
One cheap call per post: non-essential, low reasoning effort. On failure, the image
finder returns nothing and the deterministic takeaway card is used (plan.md §7).
"""

from app.llm.gateway import LLMGateway
from app.prompts.image_prompts import visual_messages
from app.schemas.generation import PostDraft, ResearchBrief
from app.schemas.image import VisualPlan

MAX_OUTPUT_TOKENS = 600


class VisualPlanner:
    def __init__(self, gateway: LLMGateway) -> None:
        self._gateway = gateway

    def plan(self, draft: PostDraft, brief: ResearchBrief) -> VisualPlan:
        """`brief` is part of the planning contract; the plan is grounded in the draft, which
        already reflects the brief's facts."""
        del brief
        return self._gateway.generate_structured(
            task_name="visual_plan",
            messages=visual_messages(draft),
            schema=VisualPlan,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            temperature=0.3,
            essential=False,
            reasoning_effort="low",
        )
