"""Strict JSON-schema generation and parsing for structured outputs (plan.md §5, §6).

Providers' strict mode requires every object to declare `additionalProperties: false` and
list every property as required (Groq structured-outputs docs; D-008). Optional fields stay
expressible as nullable via `anyOf [..., null]`. `$ref`s are inlined because strict-mode
support for references varies by provider.
"""

import re
from typing import Any

from pydantic import BaseModel, ValidationError

from app.core.exceptions import InvalidOutputError

# Keys that are annotations, not constraints, and that some strict validators reject.
_ANNOTATION_KEYS = frozenset({"default", "title", "examples"})
_CODE_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL)
_MAX_ERROR_DETAIL = 300


def strict_json_schema[T: BaseModel](model: type[T]) -> dict[str, Any]:
    schema = model.model_json_schema()
    definitions = schema.pop("$defs", {})
    inlined = _inline_refs(schema, definitions)
    strict: dict[str, Any] = _strictify(inlined)
    return strict


def _inline_refs(node: Any, definitions: dict[str, Any]) -> Any:
    if isinstance(node, dict):
        if "$ref" in node:
            return _inline_refs(definitions[node["$ref"].rsplit("/", 1)[-1]], definitions)
        return {key: _inline_refs(value, definitions) for key, value in node.items()}
    if isinstance(node, list):
        return [_inline_refs(item, definitions) for item in node]
    return node


def _strictify(node: Any) -> Any:
    if isinstance(node, list):
        return [_strictify(item) for item in node]
    if not isinstance(node, dict):
        return node
    result: dict[str, Any] = {}
    for key, value in node.items():
        if key in _ANNOTATION_KEYS:
            continue
        if key == "properties":
            # Property *names* are data: never filter them, only their schemas.
            result[key] = {name: _strictify(sub) for name, sub in value.items()}
        else:
            result[key] = _strictify(value)
    if result.get("type") == "object" and "properties" in result:
        result["additionalProperties"] = False
        result["required"] = list(result["properties"])
    return result


def parse_structured[T: BaseModel](content: str, model: type[T]) -> T:
    """Validate model output against `model`, tolerating a surrounding ```json fence."""
    fenced = _CODE_FENCE.match(content)
    payload = fenced.group(1) if fenced else content.strip()
    try:
        return model.model_validate_json(payload)
    except ValidationError as exc:
        detail = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or '<root>'}: {err['msg']}"
            for err in exc.errors(include_input=False, include_url=False)
        )
        raise InvalidOutputError(
            f"Structured output invalid: {detail[:_MAX_ERROR_DETAIL]}"
        ) from None
