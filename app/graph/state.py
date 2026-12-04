"""Typed workflow state (D-018).

The state is a TypedDict of JSON-compatible values: each domain model is stored as
`model_dump(mode="json")`, and nodes re-validate what they read through `load()`. This
keeps checkpoints plain JSON (the checkpointer never deserialises custom classes, which
is safer than pickling models) while still giving every node typed, validated inputs.
"""

from typing import Any, TypedDict

from pydantic import BaseModel

type Json = dict[str, Any]


class GenerationState(TypedDict, total=False):
    run: Json  # RunInfo
    research: Json  # ResearchContext
    topic: Json  # TopicChoice
    brief: Json  # ResearchBrief
    patterns: list[Json]  # PatternHint
    draft: Json  # PostDraft
    validation: Json  # ValidationResult
    originality: Json  # OriginalityResult
    image: Json | None  # ImageChoice
    post_id: str
    approval: Json  # ApprovalDecision
    publish: Json  # PublishResult
    brief_attempts: int
    draft_attempts: int
    feedback: list[str]  # reasons fed back into the next brief or draft attempt
    failure: str  # set by mark_failed; terminal


def dump(model: BaseModel) -> Json:
    return model.model_dump(mode="json")


def load[T: BaseModel](state: GenerationState, key: str, model: type[T]) -> T:
    """Validate a stored value back into its model. A missing key is a programming error
    in the graph's wiring, so it raises KeyError rather than returning None."""
    return model.model_validate(dict(state)[key])
