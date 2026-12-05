"""CSV/JSON import of user-provided research posts (T4.2 remainder, T8.5).

The reviewer uploads posts they are permitted to use (plan.md §2.2): their own exports or
posts they have collected by hand. Each row is validated as a `ResearchPostIn` marked
`user_provided`, so engagement metrics stay optional and are never estimated.
Invalid rows are reported and never stored. Valid rows go through the same deduplicating
insert as every other research post.
"""

import csv
import io
import json
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from pydantic import ValidationError

from app.core.exceptions import NotAuthorizedError
from app.database.repositories.research import InsertResult
from app.schemas.research import PostAccessMethod, ProvenanceStatus, ResearchPostIn

MAX_IMPORT_BYTES = 2_000_000
MAX_IMPORT_ROWS = 1_000
MAX_REPORTED_ERRORS = 20
FIELDS = frozenset(
    {
        "content",
        "source_url",
        "post_date",
        "metrics_observed_at",
        "reactions",
        "comments",
        "reposts",
        "views",
        "topic",
        "platform",
    }
)
type ImportFormat = Literal["csv", "json"]


class PostWriter(Protocol):
    def insert_new_posts(self, posts: list[ResearchPostIn]) -> InsertResult: ...


@dataclass(frozen=True, slots=True)
class ImportPreview:
    posts: list[ResearchPostIn]
    errors: list[str]


def _rows(data: bytes, kind: ImportFormat) -> list[dict[str, Any]]:
    text = data.decode("utf-8-sig")
    if kind == "csv":
        return list(csv.DictReader(io.StringIO(text)))
    parsed = json.loads(text)
    if not isinstance(parsed, list) or not all(isinstance(r, dict) for r in parsed):
        raise ValueError("A JSON import must be a list of objects")
    return parsed


def parse_posts(data: bytes, kind: ImportFormat) -> ImportPreview:
    """Validate every row; never store anything."""
    if len(data) > MAX_IMPORT_BYTES:
        raise ValueError(f"The file is larger than {MAX_IMPORT_BYTES // 1_000_000} MB")
    try:
        rows = _rows(data, kind)
    except (UnicodeDecodeError, json.JSONDecodeError, csv.Error) as exc:
        raise ValueError(f"The file could not be read as {kind.upper()}: {exc}") from None
    if len(rows) > MAX_IMPORT_ROWS:
        raise ValueError(f"At most {MAX_IMPORT_ROWS} rows per import")
    method = PostAccessMethod.CSV_IMPORT if kind == "csv" else PostAccessMethod.JSON_IMPORT
    posts: list[ResearchPostIn] = []
    errors: list[str] = []
    for number, row in enumerate(rows, start=1):
        unknown = set(row) - FIELDS
        if unknown:
            errors.append(f"Row {number}: unknown columns {sorted(unknown)}")
            continue
        values = {k: v for k, v in row.items() if v not in ("", None)}
        try:
            posts.append(
                ResearchPostIn(
                    **values,
                    access_method=method,
                    provenance_status=ProvenanceStatus.USER_PROVIDED,
                )
            )
        except ValidationError as exc:
            reasons = "; ".join(
                f"{'.'.join(str(p) for p in e['loc']) or 'row'}: {e['msg']}"
                for e in exc.errors(include_input=False, include_url=False)
            )
            errors.append(f"Row {number}: {reasons}")
    return ImportPreview(posts, errors[:MAX_REPORTED_ERRORS])


class ImportService:
    def __init__(self, writer: PostWriter, allowed_emails: frozenset[str]) -> None:
        self._writer = writer
        self._allowed = allowed_emails

    def import_posts(self, email: str | None, preview: ImportPreview) -> InsertResult:
        """Store the valid rows of a preview (duplicates are skipped by the database)."""
        if (email or "").strip().lower() not in self._allowed:
            raise NotAuthorizedError(f"{email or 'anonymous'} may not import research")
        return self._writer.insert_new_posts(preview.posts)
