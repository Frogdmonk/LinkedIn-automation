"""Dashboard pages and controls (T8.1-T8.9, T8.11), run headlessly with Streamlit's
AppTest. Services are fakes patched into `app.dashboard.runtime`, so every button is shown
to call the right service with the right arguments, and no page shows invented data."""

from collections.abc import Generator
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from app.core.config import Settings
from app.core.exceptions import ReviewConflictError
from app.core.hashing import content_hash
from app.dashboard import runtime
from app.database.repositories.insights import CorpusSize, RunRecord
from app.database.repositories.research import InsertResult
from app.schemas.creator import CreatorAccessStatus, CreatorCategory, CreatorSummary
from app.schemas.generation import (
    ContentFormat,
    ContextSource,
    ImageChoice,
    ScheduledSlot,
    render_post_text,
)
from app.schemas.llm import LLMProvider, UsageTotals
from app.schemas.post import PostStatus
from app.schemas.research import Platform, ResearchTopic, TopResearchPost
from app.schemas.review import (
    ApprovalView,
    CandidateView,
    ImageView,
    PostReview,
    PostSummary,
    PostVersionView,
    SourceView,
)

pytestmark = pytest.mark.unit

ME = "reviewer@example.com"
NOW = datetime(2026, 12, 5, 9, 0, tzinfo=UTC)
TAGS = ["AIEngineering", "LLM", "AgenticAI"]
SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="1350">'
    '<rect width="1080" height="1350" fill="#fff"/></svg>'
)
GENERATED = ImageView(
    id=uuid4(),
    provider="generated",
    license_code="original",
    image_url=None,
    landing_url=None,
    creator_name=None,
    attribution_text=None,
    svg_markup=SVG,
    width=1080,
    height=1350,
)
PHOTO_VIEW = ImageView(
    id=uuid4(),
    provider="openverse",
    license_code="cc0",
    image_url="https://img.example/a.jpg",
    landing_url="https://openverse.org/a",
    creator_name="Ann",
    attribution_text=None,
    svg_markup=None,
    width=1600,
    height=900,
)
PHOTO = ImageChoice(
    provider="openverse",
    license_code="pdm",
    asset_id="p1",
    image_url="https://img.example/p1.jpg",
    landing_url="https://openverse.org/p1",
    attribution_text="Photo by B",
)


def post(
    slot: ScheduledSlot,
    status: PostStatus,
    *,
    image: ImageView | None = GENERATED,
    approved: bool = False,
    facts: bool = True,
) -> PostReview:
    text = render_post_text("Hook line", "Body text.", "Takeaway", "Why?", TAGS)
    version = PostVersionView(
        version=1,
        hook="Hook line",
        body="Body text.",
        takeaway="Takeaway",
        cta="Why?",
        hashtags=TAGS,
        content_hash=content_hash(text),
        edited_by=None,
        created_at=NOW,
    )
    approval = ApprovalView(
        id=uuid4(),
        approved_version=1,
        content_hash=version.content_hash,
        image_id=image.id if image else None,
        approved_by=ME,
        approved_at=NOW,
    )
    summary: dict[str, Any] = {"rationale": "It matters now", "angle": "a"}
    if facts:
        summary["facts"] = [{"statement": "A fact.", "source_ids": [str(uuid4())]}]
    return PostReview(
        post_id=uuid4(),
        generation_date=date(2026, 12, 5),
        slot=slot,
        topic=f"{slot.value} topic",
        content_format=ContentFormat.TECHNICAL_EXPLAINER,
        research_summary=summary,
        status=status,
        quality_score=84,
        originality_score=None,
        quality_breakdown={"originality": 16.0} if facts else {},
        hook_type=None,
        structure=None,
        scheduled_for=None,
        version=version,
        image=image,
        sources=[
            SourceView(
                id=uuid4(),
                title="A paper",
                url="https://arxiv.org/abs/1",
                publisher=None,
                publication_date=NOW,
            )
        ]
        if facts
        else [],
        approval=approval if approved else None,
    )


class Recorder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...]]] = []


class FakeReviews:
    def __init__(self, posts: list[PostReview]) -> None:
        self.posts = posts

    def posts_for_date(self, day: date) -> list[PostReview]:
        return self.posts

    def post(self, post_id: UUID) -> PostReview | None:
        return next((p for p in self.posts if p.post_id == post_id), None)

    def candidates(self, post_id: UUID) -> list[CandidateView]:
        return [
            CandidateView(image=GENERATED, rank=1, relevance_score=90),
            CandidateView(image=PHOTO_VIEW, rank=2, relevance_score=60),
        ]

    def history(self, **kwargs: Any) -> tuple[list[PostSummary], int]:
        if not self.posts:
            return [], 0
        rows = [
            PostSummary(
                post_id=p.post_id,
                generation_date=p.generation_date,
                slot=p.slot,
                topic=p.topic,
                content_format=p.content_format,
                status=p.status,
                quality_score=p.quality_score,
                current_version=1,
                created_at=NOW,
            )
            for p in self.posts
        ]
        return rows, 41

    def status_counts(self) -> dict[PostStatus, int]:
        return {s: (2 if s is PostStatus.PENDING_REVIEW else 0) for s in PostStatus}


class FakeApprovals(Recorder):
    def __init__(self, error: Exception | None = None) -> None:
        super().__init__()
        self.error = error

    def _record(self, name: str, *args: Any) -> None:
        if self.error:
            raise self.error
        self.calls.append((name, args))

    def approve(self, email: str | None, post: PostReview) -> UUID:
        self._record("approve", email, post.post_id)
        return uuid4()

    def reject(self, email: str | None, post: PostReview, reason: str) -> None:
        self._record("reject", email, reason)

    def edit(self, email: str | None, post: PostReview, edit: Any) -> int:
        self._record("edit", email, edit)
        return 2

    def change_image(self, email: str | None, post: PostReview, image: ImageChoice) -> UUID:
        self._record("change_image", email, image)
        return uuid4()

    def schedule(self, email: str | None, post: PostReview, when: datetime) -> None:
        self._record("schedule", email, when)


class FakeInsights:
    def corpus_size(self) -> CorpusSize:
        return CorpusSize(research_sources=1234, research_posts=56, creators=7)

    def recent_runs(self, since: datetime) -> list[RunRecord]:
        return [
            RunRecord("morning_generation", "failed", "workflow_failed", NOW, "quota"),
            RunRecord("evening_generation", "failed", None, NOW, "x" * 400),
            RunRecord("morning_generation", "failed", "incomplete", NOW, None),
            RunRecord("evening_generation", "succeeded", "awaiting_approval", NOW, None),
        ]


class FakeUsage:
    def totals_since(self, since: datetime) -> list[UsageTotals]:
        return [
            UsageTotals(provider=LLMProvider.GROQ, requests=12, input_tokens=9, output_tokens=8)
        ]


class FakeResearch:
    def __init__(self, empty: bool = False) -> None:
        self.empty = empty

    def top_posts(self, *, offset: int, limit: int) -> tuple[list[TopResearchPost], int]:
        if self.empty:
            return [], 0
        posts = [
            TopResearchPost(
                id=uuid4(),
                content="A measured post",
                creator_name="Ann",
                platform=Platform.BLUESKY,
                source_url="https://bsky.app/p/1",
                topic="agentic_ai",
                post_date=NOW,
                metrics_observed_at=NOW,
                reactions=10,
                comments=None,
                reposts=2,
                engagement_score=0.7,
                quality_score=None,
                is_sample=False,
            ),
            TopResearchPost(
                id=uuid4(),
                content="A fixture",
                creator_name=None,
                platform=None,
                source_url=None,
                topic=None,
                post_date=None,
                metrics_observed_at=None,
                reactions=None,
                comments=None,
                reposts=None,
                engagement_score=None,
                quality_score=None,
                is_sample=True,
            ),
        ]
        return posts, 2

    def topic_counts(self, since: datetime, until: datetime) -> dict[ResearchTopic, int]:
        return dict.fromkeys(ResearchTopic, 0 if self.empty else 3)

    def top_sources(self, since: datetime, *, limit: int, methods: Any) -> list[ContextSource]:
        if self.empty:
            return []
        return [
            ContextSource(
                id=uuid4(),
                title="org/repo",
                url="https://github.com/org/repo",
                summary=None,
                topic=None,
                research_score=81,
                publication_date=None,
            )
        ]


class FakeCreators:
    def __init__(self, empty: bool = False) -> None:
        self.empty = empty

    def list_creators(self, *, offset: int, limit: int) -> list[CreatorSummary]:
        if self.empty:
            return []
        return [
            CreatorSummary(
                id=uuid4(),
                display_name="Ann",
                profile_url="https://bsky.app/profile/ann",
                relevance_score=None,
                access_status=CreatorAccessStatus.PUBLIC_METADATA_ONLY,
                last_verified_at=None,
                categories=frozenset({CreatorCategory.AGENTIC_AI}),
                post_count=3,
            )
        ]


class FakeImporter(Recorder):
    def import_posts(self, email: str | None, preview: Any) -> InsertResult:
        self.calls.append(("import", (email, len(preview.posts))))
        return InsertResult(submitted=len(preview.posts), inserted=len(preview.posts))


class FakePhotos:
    def find(self, query: str) -> list[ImageChoice]:
        return [PHOTO] if "server" in query else []


class Dashboard:
    """The fakes behind one test's dashboard."""

    def __init__(self, posts: list[PostReview], approvals: FakeApprovals) -> None:
        self.posts = posts
        self.approvals = approvals
        self.importer = FakeImporter()


@pytest.fixture
def install(monkeypatch: pytest.MonkeyPatch) -> Generator[Any]:
    st.cache_data.clear()

    def setup(
        posts: list[PostReview] | None = None,
        *,
        approvals: FakeApprovals | None = None,
        email: str | None = ME,
        empty_research: bool = False,
    ) -> Dashboard:
        board = Dashboard(posts or [], approvals or FakeApprovals())
        monkeypatch.setenv("ALLOWED_EMAILS", ME)
        settings = Settings(_env_file=None)
        values = {
            "settings": lambda: settings,
            "reviews": lambda: FakeReviews(board.posts),
            "approvals": lambda: board.approvals,
            "insights": FakeInsights,
            "usage": FakeUsage,
            "research": lambda: FakeResearch(empty_research),
            "creators": lambda: FakeCreators(empty_research),
            "importer": lambda: board.importer,
            "photo_finder": FakePhotos,
            "signed_in_email": lambda: email,
        }
        for name, value in values.items():
            monkeypatch.setattr(runtime, name, value)
        return board

    yield setup
    st.cache_data.clear()


def page(target: str) -> AppTest:
    def script(name: str) -> None:
        import importlib

        module, function = name.split(".")
        getattr(importlib.import_module(f"app.dashboard.{module}"), function)()

    at = AppTest.from_function(script, args=(target,), default_timeout=30)
    return at.run()


def texts(at: AppTest) -> str:
    parts = [m.value for m in at.markdown] + [c.value for c in at.caption]
    parts += [e.value for e in (*at.warning, *at.info, *at.success, *at.error)]
    return "\n".join(str(p) for p in parts)


def button(at: AppTest, key: str) -> Any:
    return at.button(key=key)


class TestStudio:
    def test_empty_day(self, install: Any) -> None:
        install([])
        at = page("studio.render")
        assert "No posts were generated" in texts(at)

    def test_shows_what_a_reviewer_needs(self, install: Any) -> None:
        morning = post(ScheduledSlot.MORNING, PostStatus.PENDING_REVIEW)
        evening = post(ScheduledSlot.EVENING, PostStatus.APPROVED, image=PHOTO_VIEW, approved=True)
        install([morning, evening])
        at = page("studio.render")
        assert not at.exception
        shown = texts(at)
        for expected in (
            "It matters now",
            "A paper",
            "A fact.",
            "Not approved",
            "ready to publish",
        ):
            assert expected in shown
        assert "Unavailable" in next(c.value for c in at.caption)  # originality unmeasured
        assert button(at, f"approve-{evening.post_id}").disabled  # already approved
        assert not button(at, f"approve-{morning.post_id}").disabled
        assert len(at.code) == 2  # copy-ready text for both posts

    def test_approve_calls_the_service(self, install: Any) -> None:
        pending = post(ScheduledSlot.MORNING, PostStatus.PENDING_REVIEW)
        board = install([pending])
        at = page("studio.render")
        button(at, f"approve-{pending.post_id}").click().run()
        assert board.approvals.calls == [("approve", (ME, pending.post_id))]

    def test_reject_with_reason(self, install: Any) -> None:
        pending = post(ScheduledSlot.MORNING, PostStatus.PENDING_REVIEW)
        board = install([pending])
        at = page("studio.render")
        at.text_input(key=f"reason-{pending.post_id}").input("Off-topic")
        button(at, f"reject-{pending.post_id}").click().run()
        assert board.approvals.calls == [("reject", (ME, "Off-topic"))]

    def test_schedule_an_approved_post(self, install: Any) -> None:
        approved = post(ScheduledSlot.MORNING, PostStatus.APPROVED, approved=True)
        board = install([approved])
        at = page("studio.render")
        button(at, f"schedule-{approved.post_id}").click().run()
        ((name, (email, when)),) = board.approvals.calls
        assert (name, email, when.tzinfo is not None) == ("schedule", ME, True)

    def test_edit_saves_a_new_version(self, install: Any) -> None:
        pending = post(ScheduledSlot.MORNING, PostStatus.PENDING_REVIEW)
        board = install([pending])
        at = page("studio.render")
        next(a for a in at.text_area if a.label == "Hook").input("A sharper hook")
        next(t for t in at.text_input if t.label.startswith("Hashtags")).input("RAG, , LLM")
        at.button[[b.label for b in at.button].index("Save new version")].click().run()
        ((name, (email, edit)),) = board.approvals.calls
        assert (name, email, edit.hook, edit.hashtags) == (
            "edit",
            ME,
            "A sharper hook",
            ["RAG", " LLM"],
        )

    def test_change_image_from_candidates_and_search(self, install: Any) -> None:
        pending = post(ScheduledSlot.MORNING, PostStatus.PENDING_REVIEW)
        board = install([pending])
        at = page("studio.render")
        assert button(at, f"cand-{pending.post_id}-{GENERATED.id}").disabled  # in use
        button(at, f"cand-{pending.post_id}-{PHOTO_VIEW.id}").click().run()
        assert board.approvals.calls[-1][1][1].image_url == PHOTO_VIEW.image_url

        at = page("studio.render")
        at.text_input(key=f"q-{pending.post_id}").input("nothing")
        button(at, f"search-{pending.post_id}").click().run()
        assert "No valid photo matched" in texts(at)
        at.text_input(key=f"q-{pending.post_id}").input("server room")
        button(at, f"search-{pending.post_id}").click().run()
        assert "identifiable person" in texts(at)
        button(at, f"photo-{pending.post_id}-0").click().run()
        assert board.approvals.calls[-1] == ("change_image", (ME, PHOTO))

    def test_service_errors_are_shown_sanitised(self, install: Any) -> None:
        pending = post(ScheduledSlot.MORNING, PostStatus.PENDING_REVIEW)
        install([pending], approvals=FakeApprovals(ReviewConflictError("internal detail")))
        at = page("studio.render")
        button(at, f"approve-{pending.post_id}").click().run()
        assert "Reload it and review again" in at.error[0].value
        assert "internal detail" not in texts(at)

    def test_validation_messages_are_shown_as_warnings(self, install: Any) -> None:
        pending = post(ScheduledSlot.MORNING, PostStatus.PENDING_REVIEW)
        install([pending], approvals=FakeApprovals(ValueError("Choose a time in the future")))
        at = page("studio.render")
        button(at, f"approve-{pending.post_id}").click().run()
        assert "Choose a time in the future" in texts(at)

    def test_published_opinion_post_without_image(self, install: Any) -> None:
        published = post(ScheduledSlot.EVENING, PostStatus.PUBLISHED, image=None, facts=False)
        install([published])
        at = page("studio.render")
        shown = texts(at)
        assert "Published." in shown
        assert "opinion-based" in shown
        assert "This post has no image." in shown
        assert not any(b.label == "Save new version" for b in at.button)  # not editable

    def test_photo_post_offers_its_source_page(self, install: Any) -> None:
        install([post(ScheduledSlot.MORNING, PostStatus.PENDING_REVIEW, image=PHOTO_VIEW)])
        at = page("studio.render")
        assert "Photo by Ann" in texts(at)


class TestOtherPages:
    def test_overview_uses_live_counts(self, install: Any) -> None:
        install([post(ScheduledSlot.MORNING, PostStatus.PENDING_REVIEW)])
        at = page("overview.render")
        metrics = {m.label: m.value for m in at.metric}
        assert metrics["Pending approval"] == "2"
        assert metrics["Research sources"] == "1,234"
        assert at.dataframe[0].value["requests"].tolist() == [12, 0]
        reasons = at.dataframe[1].value["reason"].tolist()
        assert reasons[0] == "quota"
        assert len(reasons[1]) == 160
        assert reasons[1].endswith("…")
        assert reasons[2] == "no reason recorded"

    def test_overview_empty_states(self, install: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        install([])
        monkeypatch.setattr(FakeInsights, "recent_runs", lambda self, since: [])
        at = page("overview.render")
        assert "No posts yet today" in texts(at)
        assert "No failed runs." in texts(at)

    def test_history_filters_and_pages(self, install: Any) -> None:
        install([post(ScheduledSlot.MORNING, PostStatus.REJECTED)])
        at = page("history.render")
        assert "41 posts · page 1 of 3" in texts(at)
        assert at.dataframe[0].value["status"].tolist() == ["Rejected"]
        at.date_input[0].set_value(date(2026, 12, 1)).run()
        assert not at.exception

    def test_history_empty(self, install: Any) -> None:
        install([])
        assert "No posts match" in texts(page("history.render"))

    def test_research_pages_mark_unavailable_values(self, install: Any) -> None:
        install([])
        research = page("research_pages.top_research")
        table = research.dataframe[0].value
        assert table["comments"].tolist() == ["Unavailable", "Unavailable"]
        assert table["data"].tolist() == ["Measured", "Sample data"]
        trends = page("research_pages.trends")
        assert len(trends.dataframe) == 5  # topics plus four source sections
        creators = page("research_pages.creators")
        assert creators.dataframe[0].value["relevance"].tolist() == ["Unavailable"]

    def test_research_pages_empty_states(self, install: Any) -> None:
        install([], empty_research=True)
        assert "No research posts yet" in texts(page("research_pages.top_research"))
        assert "Nothing collected" in texts(page("research_pages.trends"))
        assert "No creators yet" in texts(page("research_pages.creators"))

    def test_settings_never_show_secrets(
        self, install: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("GROQ_API_KEY", "gsk_secretvalue123")
        install([])
        monkeypatch.setattr(runtime, "settings", lambda: Settings(_env_file=None))
        at = page("settings_page.render")
        providers = at.dataframe[0].value
        assert providers["status"].tolist()[0] == "Configured"
        assert "secretvalue" not in at.dataframe[0].value.to_string()
        assert "secretvalue" not in texts(at)
        assert providers["detail"].tolist()[-1] == "Connected"


class TestImport:
    def test_import_flow(self, install: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        board = install([])
        from app.dashboard import research_pages

        data = b"content,reactions\nA real post,\n,3\n"

        class Upload:
            name = "posts.csv"

            def getvalue(self) -> bytes:
                return data

        monkeypatch.setattr(research_pages.st, "file_uploader", lambda *a, **k: Upload())
        at = page("research_pages.creators")
        assert "1 valid rows, 1 rejected." in texts(at)
        at.button[[b.label for b in at.button].index("Import valid rows")].click().run()
        assert board.importer.calls == [("import", (ME, 1))]

    def test_unreadable_upload(self, install: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        install([])
        from app.dashboard import research_pages

        class Upload:
            name = "posts.json"

            def getvalue(self) -> bytes:
                return b"{not json"

        monkeypatch.setattr(research_pages.st, "file_uploader", lambda *a, **k: Upload())
        assert "could not be read as JSON" in texts(page("research_pages.creators"))


class TestEdgeStates:
    def test_clean_text_and_missing_rationale(self, install: Any) -> None:
        clean = post(ScheduledSlot.MORNING, PostStatus.PENDING_REVIEW)
        body = "\n\n".join(["Traces show what users ask and which tools worked. " * 5] * 2)
        clean = clean.model_copy(
            update={
                "research_summary": {"angle": "a"},
                "version": clean.version.model_copy(update={"body": body}),
            }
        )
        install([clean])
        shown = texts(page("studio.render"))
        assert "passes the grounding and writing checks" in shown
        assert "Why this topic" not in shown

    def test_photo_without_a_file_url(self, install: Any) -> None:
        bare = PHOTO_VIEW.model_copy(update={"image_url": None, "attribution_text": "By C"})
        install([post(ScheduledSlot.MORNING, PostStatus.PENDING_REVIEW, image=bare)])
        at = page("studio.render")
        assert "By C" in texts(at)

    def test_settings_report_an_unreachable_database(
        self, install: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.core.exceptions import DatabaseUnavailableError

        install([])

        class Down(FakeInsights):
            def corpus_size(self) -> CorpusSize:
                raise DatabaseUnavailableError("timeout")

        monkeypatch.setattr(runtime, "insights", Down)
        at = page("settings_page.render")
        assert (
            at.dataframe[0].value["detail"].tolist()[-1] == "The database is currently unavailable."
        )
