"""노드 속성 모델 → 화면이 쓰는 JSON 스키마(계약 2.1의 작은 부분집합)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

ALLOWED_PROPERTY_TYPES = frozenset({"string", "integer", "number", "boolean"})
# 목록 칸은 스킬 고르기(`x-widget: "skill-picker"`, 글 id 목록)만 허용한다
LIST_WIDGETS = frozenset({"skill-picker"})


class UnsupportedSchema(Exception):
    pass


def form_schema(model: type[BaseModel]) -> dict[str, Any]:
    """평평한 객체 스키마. `$ref`·`anyOf`·중첩 객체가 나오면 등록 때 막는다."""
    schema = model.model_json_schema()
    if "$defs" in schema:
        raise UnsupportedSchema("nested models are not supported in node params")
    properties: dict[str, Any] = schema.get("properties", {})
    for name, prop in properties.items():
        if prop.get("type") not in ALLOWED_PROPERTY_TYPES and not _string_list_widget(prop):
            raise UnsupportedSchema(f"property {name} must be a plain scalar")
    return {
        "type": "object",
        "title": schema.get("title", model.__name__),
        "properties": properties,
        "required": list(schema.get("required", [])),
        "additionalProperties": False,
    }


def _string_list_widget(prop: dict[str, Any]) -> bool:
    items = prop.get("items")
    return (
        prop.get("type") == "array"
        and prop.get("x-widget") in LIST_WIDGETS
        and isinstance(items, dict)
        and items.get("type") == "string"
    )
