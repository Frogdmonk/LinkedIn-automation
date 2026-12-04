"""Workflow nodes (plan.md §7): thin adapters that validate state, call one service,
and return a partial state update.

Each node reads its inputs through `load()` (validated) and writes `dump()`ed models.
Attempt counters live in state, so routing can bound every loop. `await_human_approval`
has no side effects before `interrupt()`: LangGraph re-runs an interrupted node from its
start on resume, and `save_draft` is a separate, earlier node (D-007).
"""

from uuid import UUID

from langgraph.types import interrupt

from app.graph.services import GenerationServices
from app.graph.state import GenerationState, dump, load
from app.schemas.generation import (
    ApprovalDecision,
    ImageChoice,
    OriginalityResult,
    PatternHint,
    PostDraft,
    ResearchBrief,
    ResearchContext,
    RunInfo,
    TopicChoice,
    ValidationResult,
)

ORIGINALITY_FEEDBACK = (
    "The previous draft was too similar to a source (similarity {score:.2f}). "
    "Take a clearly different angle and use your own structure and wording."
)


class GenerationNodes:
    def __init__(self, services: GenerationServices) -> None:
        self._s = services

    def load_research_context(self, state: GenerationState) -> GenerationState:
        run = load(state, "run", RunInfo)
        return {
            "research": dump(self._s.context.load(run)),
            "brief_attempts": 0,
            "draft_attempts": 0,
            "feedback": [],
        }

    def discover_topics(self, state: GenerationState) -> GenerationState:
        context = load(state, "research", ResearchContext)
        return {"topic": dump(self._s.topics.select(context, load(state, "run", RunInfo)))}

    def prepare_research_brief(self, state: GenerationState) -> GenerationState:
        brief = self._s.briefs.build(
            load(state, "topic", TopicChoice),
            load(state, "research", ResearchContext),
            state.get("feedback", []),
        )
        # The feedback stays in state: unsupported claims usually come from the writer, so
        # the next draft must see them too.
        return {
            "brief": dump(brief),
            "brief_attempts": state.get("brief_attempts", 0) + 1,
            "draft_attempts": 0,  # a new brief gets a fresh set of draft attempts
        }

    def analyze_content_patterns(self, state: GenerationState) -> GenerationState:
        patterns = self._s.patterns.select(load(state, "brief", ResearchBrief))
        return {"patterns": [dump(p) for p in patterns]}

    def generate_linkedin_post(self, state: GenerationState) -> GenerationState:
        draft = self._s.writer.write(
            load(state, "brief", ResearchBrief),
            [PatternHint.model_validate(p) for p in state.get("patterns", [])],
            load(state, "run", RunInfo),
            state.get("feedback", []),
        )
        return {"draft": dump(draft), "draft_attempts": state.get("draft_attempts", 0) + 1}

    def validate_post(self, state: GenerationState) -> GenerationState:
        result = self._s.validator.validate(
            load(state, "draft", PostDraft), load(state, "brief", ResearchBrief)
        )
        return {
            "validation": dump(result),
            "feedback": result.factual_issues + result.quality_issues,
        }

    def check_originality(self, state: GenerationState) -> GenerationState:
        result = self._s.originality.check(
            load(state, "draft", PostDraft), load(state, "brief", ResearchBrief)
        )
        feedback = (
            [] if result.passed else [ORIGINALITY_FEEDBACK.format(score=result.max_similarity)]
        )
        return {"originality": dump(result), "feedback": feedback}

    def discover_relevant_image(self, state: GenerationState) -> GenerationState:
        image = self._s.images.find(
            load(state, "draft", PostDraft), load(state, "brief", ResearchBrief)
        )
        return {"image": dump(image) if image is not None else None}

    def validate_image(self, state: GenerationState) -> GenerationState:
        """Keep a valid candidate. Otherwise use the deterministic SVG fallback, so a
        post is never lost because image discovery failed (plan.md §7, §19)."""
        raw = state.get("image")
        if raw is not None and self._s.image_validator.is_valid(ImageChoice.model_validate(raw)):
            return {}
        fallback = self._s.fallback_images.make(
            load(state, "draft", PostDraft), load(state, "brief", ResearchBrief)
        )
        return {"image": dump(fallback)}

    def save_draft(self, state: GenerationState) -> GenerationState:
        post_id = self._s.drafts.save(
            load(state, "run", RunInfo),
            load(state, "topic", TopicChoice),
            load(state, "brief", ResearchBrief),
            load(state, "draft", PostDraft),
            load(state, "validation", ValidationResult),
            load(state, "originality", OriginalityResult),
            load(state, "image", ImageChoice),
        )
        return {"post_id": str(post_id)}

    def await_human_approval(self, state: GenerationState) -> GenerationState:
        """Pause until the dashboard resumes the thread with an ApprovalDecision. Nothing
        happens before `interrupt()`, so re-running this node on resume is safe."""
        decision = interrupt(
            {"post_id": state["post_id"], "thread_id": load(state, "run", RunInfo).thread_id}
        )
        return {"approval": dump(ApprovalDecision.model_validate(decision))}

    def publish_approved_post(self, state: GenerationState) -> GenerationState:
        result = self._s.publisher.publish(
            UUID(state["post_id"]), load(state, "approval", ApprovalDecision)
        )
        return {"publish": dump(result)}

    def mark_failed(self, state: GenerationState) -> GenerationState:
        reasons = "; ".join(state.get("feedback", [])) or "validation limits reached"
        return {"failure": f"Draft could not pass validation within attempt limits: {reasons}"}
