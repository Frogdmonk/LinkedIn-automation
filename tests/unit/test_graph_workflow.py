from uuid import uuid4

import pytest

from app.core.exceptions import WorkflowStateError
from app.graph.routing import GraphLimits
from app.graph.workflow import TaskEvent
from app.schemas.generation import ApprovalDecision, ImageChoice, PublishResult
from tests.support.graph_fakes import (
    PHOTO,
    RUN,
    SVG,
    Fakes,
    factual_fail,
    original,
    passed,
    quality_fail,
    workflow,
)

pytestmark = pytest.mark.unit

APPROVE = ApprovalDecision(approved=True, decided_by="me@example.com", approval_id=uuid4())
REJECT = ApprovalDecision(approved=False, decided_by="me@example.com", reason="off-brand")


def test_happy_path_pauses_for_approval_then_publishes() -> None:
    fakes = Fakes()
    wf = workflow(fakes)
    outcome = wf.start(RUN)
    assert outcome.status == "awaiting_approval"
    assert outcome.post_id == str(fakes.post_id)
    assert outcome.thread_id == "post-2026-12-05-morning"
    assert fakes.calls["publish"] == 0  # never published without approval

    final = wf.resume(RUN.thread_id, APPROVE)
    assert final.status == "published"
    assert fakes.calls["publish"] == 1
    assert fakes.saved_image == PHOTO


def test_rejection_ends_without_publishing() -> None:
    fakes = Fakes()
    wf = workflow(fakes)
    wf.start(RUN)
    outcome = wf.resume(RUN.thread_id, REJECT)
    assert (outcome.status, outcome.detail) == ("rejected", "off-brand")
    assert fakes.calls["publish"] == 0


def test_factual_failure_rebuilds_brief_with_feedback() -> None:
    fakes = Fakes(validations=[factual_fail(), passed()])
    assert workflow(fakes).start(RUN).status == "awaiting_approval"
    assert fakes.calls["brief"] == 2
    assert fakes.feedback[2] == ["unsupported claim: 40% faster"]  # second brief call


def test_quality_failure_regenerates_post_only() -> None:
    fakes = Fakes(validations=[quality_fail(), passed()])
    workflow(fakes).start(RUN)
    assert (fakes.calls["brief"], fakes.calls["write"]) == (1, 2)
    assert fakes.feedback[-1] == ["generic hook"]


def test_originality_failure_regenerates_with_new_angle() -> None:
    fakes = Fakes(originality=[original(False), original()])
    workflow(fakes).start(RUN)
    assert fakes.calls["write"] == 2
    assert "too similar" in fakes.feedback[-1][0]


def test_persistent_factual_failure_is_bounded() -> None:
    fakes = Fakes(validations=[factual_fail()] * 10)
    outcome = workflow(fakes, GraphLimits(max_brief_attempts=2)).start(RUN)
    assert outcome.status == "failed"
    assert "unsupported claim" in (outcome.detail or "")
    assert fakes.calls["brief"] == 2
    assert fakes.calls["save"] == 0


def test_persistent_quality_failure_is_bounded() -> None:
    fakes = Fakes(validations=[quality_fail()] * 10)
    outcome = workflow(fakes, GraphLimits(max_draft_attempts=3)).start(RUN)
    assert outcome.status == "failed"
    assert fakes.calls["write"] == 3


def test_persistent_originality_failure_is_bounded() -> None:
    fakes = Fakes(originality=[original(False)] * 10)
    assert workflow(fakes, GraphLimits(max_draft_attempts=2)).start(RUN).status == "failed"
    assert fakes.calls["write"] == 2


@pytest.mark.parametrize(("image", "valid"), [(None, True), (PHOTO, False)])
def test_missing_or_invalid_image_uses_svg_fallback(image: ImageChoice | None, valid: bool) -> None:
    fakes = Fakes(image=image, image_valid=valid)
    assert workflow(fakes).start(RUN).status == "awaiting_approval"
    assert fakes.calls["fallback"] == 1
    assert fakes.saved_image == SVG


def test_resume_requires_a_paused_thread() -> None:
    wf = workflow(Fakes())
    with pytest.raises(WorkflowStateError):
        wf.resume("post-2099-01-01-morning", APPROVE)


def test_duplicate_start_of_paused_thread_is_a_no_op() -> None:
    fakes = Fakes()
    wf = workflow(fakes)
    wf.start(RUN)
    assert wf.start(RUN).status == "awaiting_approval"
    assert fakes.calls["write"] == 1
    assert fakes.calls["save"] == 1


def test_crashed_run_resumes_from_checkpoint() -> None:
    fakes = Fakes(validator_crashes=1)
    wf = workflow(fakes)
    with pytest.raises(RuntimeError, match="validator crashed"):
        wf.start(RUN)
    assert wf.outcome(RUN.thread_id).status == "incomplete"
    assert wf.start(RUN).status == "awaiting_approval"
    assert fakes.calls["context"] == 1  # completed steps are not repeated
    assert fakes.calls["write"] == 1


def test_step_limit_ends_the_run_as_failed() -> None:
    outcome = workflow(Fakes(), GraphLimits(recursion_limit=3)).start(RUN)
    assert (outcome.status, outcome.detail) == ("failed", "graph step limit reached")


def test_publish_failure_is_reported() -> None:
    fakes = Fakes(publish=PublishResult(status="failed", error="token expired"))
    wf = workflow(fakes)
    wf.start(RUN)
    outcome = wf.resume(RUN.thread_id, APPROVE)
    assert (outcome.status, outcome.detail) == ("publish_failed", "token expired")


def test_writer_sees_factual_feedback_after_the_brief_is_rebuilt() -> None:
    fakes = Fakes(validations=[factual_fail(), passed()])
    workflow(fakes).start(RUN)
    assert fakes.feedback[-1] == ["unsupported claim: 40% faster"]  # second write call


def test_factual_failure_after_brief_cap_gets_a_rewrite() -> None:
    fakes = Fakes(validations=[factual_fail(), factual_fail(), passed()])
    outcome = workflow(fakes, GraphLimits(max_brief_attempts=2)).start(RUN)
    assert outcome.status == "awaiting_approval"
    assert (fakes.calls["brief"], fakes.calls["write"]) == (2, 3)


def test_task_stream_reports_a_failing_node() -> None:
    events: list[TaskEvent] = []
    with pytest.raises(RuntimeError):
        workflow(Fakes(validator_crashes=1)).start(RUN, on_task=events.append)
    failed = [e for e in events if e.error]
    assert [e.node for e in failed] == ["validate_post"]
    assert failed[0].finished  # a node that raised still finishes, with its error
