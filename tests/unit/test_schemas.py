import re
from datetime import UTC, datetime
from enum import StrEnum

import pytest
from pydantic import ValidationError

from app.database.migrator import MIGRATIONS_DIR
from app.schemas.creator import CreatorAccessStatus, CreatorCategory, CreatorIn
from app.schemas.generation import ScheduledSlot
from app.schemas.llm import LLMProvider, LLMUsageRecord, RequestStatus
from app.schemas.post import PostStatus
from app.schemas.research import (
    CollectionMethod,
    PermissionStatus,
    Platform,
    PostAccessMethod,
    ProvenanceStatus,
    ResearchPostIn,
    ResearchSourceIn,
    ResearchTopic,
    RetrievalStatus,
    SourceType,
)

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 4, tzinfo=UTC)
# Newest migration first: a later migration may redefine a CHECK constraint.
MIGRATION_SQL = [
    p.read_text(encoding="utf-8") for p in sorted(MIGRATIONS_DIR.glob("*.sql"), reverse=True)
]
SCHEMA_SQL = (MIGRATIONS_DIR / "0001_initial_schema.sql").read_text(encoding="utf-8")


def sql_check_values(table: str, column: str) -> set[str]:
    """The current `column in (...)` CHECK list for `table`, from the newest migration
    statement (create or alter table) that defines one."""
    for sql in MIGRATION_SQL:
        for statement in reversed(sql.split(";")):
            # The lookahead stops "table creators" matching "table creators_archive".
            if not re.search(rf"table {table}(?![a-z_])", statement):
                continue
            check = re.search(rf"check \({column} in \((.*?)\)\)", statement, re.DOTALL)
            if check:
                return set(re.findall(r"'([a-z_]+)'", check[1]))
    return _create_table_check(table, column)


def _create_table_check(table: str, column: str) -> set[str]:
    table_sql = re.search(rf"create table {table} \((.*?)\n\);", SCHEMA_SQL, re.DOTALL)
    assert table_sql, table
    check = re.search(
        rf"\b{column}\b[^;]*?check \({column} in \((.*?)\)\)", table_sql[1], re.DOTALL
    )
    assert check, (table, column)
    return set(re.findall(r"'([a-z_]+)'", check[1]))


@pytest.mark.parametrize(
    ("enum", "table", "column"),
    [
        (SourceType, "research_sources", "source_type"),
        (CollectionMethod, "research_sources", "collection_method"),
        (PermissionStatus, "research_sources", "permission_status"),
        (RetrievalStatus, "research_sources", "retrieval_status"),
        (PostAccessMethod, "research_posts", "access_method"),
        (ProvenanceStatus, "research_posts", "provenance_status"),
        (CreatorAccessStatus, "creators", "access_status"),
        (CreatorCategory, "creator_categories", "category"),
        (LLMProvider, "llm_usage", "provider"),
        (RequestStatus, "llm_usage", "request_status"),
        (PostStatus, "generated_posts", "status"),
        (Platform, "creators", "platform"),
        (Platform, "research_posts", "platform"),
        (ResearchTopic, "research_sources", "topic"),
        (ScheduledSlot, "daily_briefs", "scheduled_slot"),
        (ScheduledSlot, "workflow_runs", "scheduled_slot"),
    ],
)
def test_enums_match_database_check_constraints(
    enum: type[StrEnum], table: str, column: str
) -> None:
    assert {member.value for member in enum} == sql_check_values(table, column)


def source(**overrides: object) -> ResearchSourceIn:
    fields: dict[str, object] = {
        "source_type": SourceType.PRIMARY,
        "source_url": "https://github.com/org/repo/releases/tag/v1",
        "collection_method": CollectionMethod.GITHUB_API,
        "permission_status": PermissionStatus.PUBLIC_METADATA,
        "retrieval_status": RetrievalStatus.RETRIEVED,
    }
    return ResearchSourceIn.model_validate(fields | overrides)


def post(**overrides: object) -> ResearchPostIn:
    fields: dict[str, object] = {
        "content": "RAG pipelines need evaluation.",
        "access_method": PostAccessMethod.CSV_IMPORT,
        "provenance_status": ProvenanceStatus.USER_PROVIDED,
    }
    return ResearchPostIn.model_validate(fields | overrides)


class TestResearchSource:
    def test_valid_source(self) -> None:
        assert source().source_type is SourceType.PRIMARY

    @pytest.mark.parametrize("url", ["not-a-url", "ftp://x.com/a", ""])
    def test_rejects_non_http_url(self, url: str) -> None:
        with pytest.raises(ValidationError):
            source(source_url=url)

    def test_rejects_naive_publication_date(self) -> None:
        with pytest.raises(ValidationError):
            source(publication_date=datetime(2026, 1, 1))  # noqa: DTZ001 - naive on purpose

    def test_reliability_bounds(self) -> None:
        with pytest.raises(ValidationError):
            source(reliability_score=101)

    def test_unknown_fields_rejected(self) -> None:
        with pytest.raises(ValidationError):
            source(unexpected="x")


class TestResearchPost:
    def test_missing_metrics_stay_none(self) -> None:
        p = post()
        assert (p.reactions, p.comments, p.reposts, p.views) == (None, None, None, None)

    def test_metrics_require_observation_time(self) -> None:
        with pytest.raises(ValidationError, match="metrics_observed_at"):
            post(reactions=10)

    def test_metrics_with_observation_time(self) -> None:
        assert post(reactions=10, metrics_observed_at=NOW).reactions == 10

    def test_negative_metrics_rejected(self) -> None:
        with pytest.raises(ValidationError):
            post(comments=-1, metrics_observed_at=NOW)

    @pytest.mark.parametrize("content", ["", "   "])
    def test_blank_content_rejected(self, content: str) -> None:
        with pytest.raises(ValidationError):
            post(content=content)

    def test_invalid_source_url_rejected(self) -> None:
        with pytest.raises(ValidationError):
            post(source_url="javascript:alert(1)")


class TestCreator:
    def test_profile_url_is_canonicalised(self) -> None:
        creator = CreatorIn(
            display_name="Ada",
            profile_url="https://www.LinkedIn.com/in/ada/?utm_source=share",
            platform=Platform.LINKEDIN,
            categories=frozenset({CreatorCategory.AGENTIC_AI}),
            discovery_source="user_list",
        )
        assert creator.profile_url == "https://linkedin.com/in/ada"
        assert creator.access_status is CreatorAccessStatus.UNVERIFIED

    def test_requires_a_category(self) -> None:
        with pytest.raises(ValidationError):
            CreatorIn(
                display_name="Ada",
                profile_url="https://linkedin.com/in/ada",
                platform=Platform.LINKEDIN,
                categories=frozenset(),
                discovery_source="user_list",
            )


def test_usage_record_rejects_negative_tokens() -> None:
    with pytest.raises(ValidationError):
        LLMUsageRecord(
            provider=LLMProvider.GROQ,
            model="m",
            task_name="t",
            request_status=RequestStatus.SUCCESS,
            duration_ms=5,
            input_tokens=-1,
        )


def test_engagement_score_requires_its_method() -> None:
    with pytest.raises(ValidationError, match="engagement_method"):
        post(engagement_score=0.5)
    assert post(engagement_score=0.5, engagement_method="engagement-v1").engagement_score == 0.5
