from typing import Any

import pytest
from pydantic import BaseModel, Field

from app.core.exceptions import InvalidOutputError
from app.llm.structured import parse_structured, strict_json_schema

pytestmark = pytest.mark.unit


class Image(BaseModel):
    provider: str
    title: str  # a property literally named "title" must survive annotation stripping


class Draft(BaseModel):
    hook: str = Field(title="Opening hook", description="first line")
    hashtags: list[str] = Field(default_factory=list, min_length=3, max_length=5)
    image: Image
    cta: str | None = None


def walk_objects(node: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(node, dict):
        if node.get("type") == "object":
            found.append(node)
        for value in node.values():
            found.extend(walk_objects(value))
    elif isinstance(node, list):
        for item in node:
            found.extend(walk_objects(item))
    return found


class TestStrictSchema:
    def test_every_object_is_closed_and_fully_required(self) -> None:
        schema = strict_json_schema(Draft)
        objects = walk_objects(schema)
        assert len(objects) == 2  # Draft and the inlined Image
        for obj in objects:
            assert obj["additionalProperties"] is False
            assert obj["required"] == list(obj["properties"])

    def test_refs_are_inlined(self) -> None:
        schema = strict_json_schema(Draft)
        assert "$defs" not in schema
        assert "$ref" not in str(schema)
        assert schema["properties"]["image"]["properties"]["provider"] == {"type": "string"}

    def test_annotations_removed_but_property_names_kept(self) -> None:
        schema = strict_json_schema(Draft)
        assert "title" not in schema
        assert "default" not in schema["properties"]["hashtags"]
        assert "title" in schema["properties"]["image"]["properties"]
        assert schema["properties"]["hook"]["description"] == "first line"

    def test_optional_field_stays_nullable(self) -> None:
        cta = strict_json_schema(Draft)["properties"]["cta"]
        assert {"type": "null"} in cta["anyOf"]

    def test_constraints_preserved(self) -> None:
        hashtags = strict_json_schema(Draft)["properties"]["hashtags"]
        assert (hashtags["minItems"], hashtags["maxItems"]) == (3, 5)


VALID = (
    '{"hook": "h", "hashtags": ["a", "b", "c"], '
    '"image": {"provider": "p", "title": "t"}, "cta": null}'
)


class TestParse:
    def test_parses_plain_json(self) -> None:
        assert parse_structured(VALID, Draft).image.title == "t"

    @pytest.mark.parametrize(
        "wrapped", [f"```json\n{VALID}\n```", f"```\n{VALID}\n```", f"  {VALID}  "]
    )
    def test_tolerates_code_fences_and_whitespace(self, wrapped: str) -> None:
        assert parse_structured(wrapped, Draft).hook == "h"

    @pytest.mark.parametrize(
        ("content", "fragment"),
        [
            ("not json at all", "<root>"),
            (
                '{"hook": "h", "hashtags": ["a"], "image": {"provider": "p", "title": "t"}}',
                "hashtags",
            ),
            ('{"hook": "h"}', "image"),
        ],
    )
    def test_invalid_output_raises_with_location(self, content: str, fragment: str) -> None:
        with pytest.raises(InvalidOutputError, match=fragment) as excinfo:
            parse_structured(content, Draft)
        assert excinfo.value.__cause__ is None
