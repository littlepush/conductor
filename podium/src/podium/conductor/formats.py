"""Shared format declarations, result checks, and formatter representations.

Example:
    errors = []
    validate_format_schema({"type": "number"}, errors, "output")
    assert check_format_value({"type": "number"}, 3) is None
"""

from __future__ import annotations

import math
from typing import Any

FORMAT_TYPES = ("number", "boolean", "enum", "string", "list", "object")
FORMAT_SCALAR_TYPES = ("number", "boolean", "enum", "string")
STRING_MAX_LENGTH_RANGE = (1, 65536)


def _finite_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and (not isinstance(value, float) or math.isfinite(value))
    )


def validate_format_schema(format_spec: Any, errors: list[str], where: str) -> None:
    """The format declaration validation: the six types and their constraint fields."""
    if not isinstance(format_spec, dict):
        errors.append(f"{where}: format must be a schema object, got {type(format_spec).__name__}")
        return
    ftype = format_spec.get("type")
    if ftype not in FORMAT_TYPES:
        errors.append(
            f"{where}: format.type must be one of {'/'.join(FORMAT_TYPES)}, got {ftype!r}"
        )
        return
    if ftype == "enum":
        values = format_spec.get("values")
        if not isinstance(values, list) or not values:
            errors.append(f"{where}: enum.values must be a non-empty list")
        elif any(not isinstance(v, str) for v in values):
            errors.append(f"{where}: every item of enum.values must be a string")
        elif len(set(values)) != len(values):
            errors.append(f"{where}: enum.values must not contain duplicates")
    elif ftype == "object":
        fields = format_spec.get("fields")
        if not isinstance(fields, list) or not fields:
            errors.append(f"{where}: object.fields must be a non-empty list")
        elif any(not isinstance(f, str) or f.removesuffix("[]") == "" for f in fields):
            errors.append(f"{where}: every item of object.fields must be a non-empty string")
        elif len({f.removesuffix("[]") for f in fields}) != len(fields):
            errors.append(f"{where}: object.fields must not contain duplicate field names")
    elif ftype == "number":
        vmin = format_spec.get("min")
        vmax = format_spec.get("max")
        if vmin is not None and not _finite_number(vmin):
            errors.append(f"{where}: number.min must be a number")
        if vmax is not None and not _finite_number(vmax):
            errors.append(f"{where}: number.max must be a number")
        if _finite_number(vmin) and _finite_number(vmax) and vmin > vmax:
            errors.append(f"{where}: number.min must not be greater than number.max")
    elif ftype == "string":
        max_length = format_spec.get("max_length")
        low, high = STRING_MAX_LENGTH_RANGE
        if max_length is not None and (
            not isinstance(max_length, int) or isinstance(max_length, bool)
        ):
            errors.append(f"{where}: string.max_length must be an integer")
        elif max_length is not None and not low <= max_length <= high:
            errors.append(f"{where}: string.max_length must be within [{low}, {high}]")
    elif ftype == "list":
        items = format_spec.get("items")
        if not isinstance(items, dict):
            errors.append(f"{where}: list.items is required (an object describing the item type)")
        else:
            items_type = items.get("type")
            if items_type not in FORMAT_SCALAR_TYPES:
                errors.append(
                    f"{where}: list.items.type must be one of {'/'.join(FORMAT_SCALAR_TYPES)}"
                    " (a nested list is not allowed),"
                    " got {items_type!r}".format(items_type=items_type)
                )
            else:
                validate_format_schema(items, errors, f"{where}: list.items")
    instruction = format_spec.get("instruction")
    if instruction is not None and not isinstance(instruction, str):
        errors.append(f"{where}: format.instruction must be a string")


def _check_scalar(spec: dict[str, Any], value: Any, where: str) -> str | None:
    """The scalar type validation (number / boolean / enum / string); returns an error description or None."""
    ftype = spec.get("type")
    if ftype == "number":
        if not _finite_number(value):
            return f"{where}: not a number"
        vmin = spec.get("min")
        vmax = spec.get("max")
        if vmin is not None and value < vmin:
            return f"{where}: {value} is below the minimum {vmin}"
        if vmax is not None and value > vmax:
            return f"{where}: {value} is above the maximum {vmax}"
        return None
    if ftype == "boolean":
        if not isinstance(value, bool):
            return f"{where}: not a boolean"
        return None
    if ftype == "enum":
        values = spec.get("values", [])
        if value not in values:
            return f"{where}: {value!r} is not one of the enum values {values}"
        return None
    if ftype == "string":
        if not isinstance(value, str):
            return f"{where}: not a string"
        max_length = spec.get("max_length")
        if max_length is not None and len(value) > max_length:
            return f"{where}: length {len(value)} exceeds the maximum {max_length}"
        return None
    return f"{where}: unknown type {ftype!r}"


def check_format_value(format_spec: dict[str, Any], value: Any) -> str | None:
    """Validate the formatted result item by item against the format schema (§4.4.2).

    Returns an error description (None = passed); the error description goes
    into the correction hint and the output_format_error message (containing
    the concrete validation error).
    """
    ftype = format_spec.get("type")
    if ftype == "list":
        if not isinstance(value, list):
            return "the result is not a JSON array"
        items = format_spec.get("items", {})
        for index, item in enumerate(value):
            error = _check_scalar(items, item, f"item {index}")
            if error is not None:
                return error
        return None
    if ftype == "object":
        fields = format_spec["fields"]
        expected = {field.removesuffix("[]") for field in fields}
        if not isinstance(value, dict) or set(value) != expected:
            return "the result must be an object with exactly the declared fields"
        for field in fields:
            if field.endswith("[]"):
                items = value[field[:-2]]
                if not isinstance(items, list) or any(not isinstance(item, str) for item in items):
                    return f"field {field[:-2]} must be an array of strings"
        return None
    return _check_scalar(format_spec, value, "the result")


def schema_for_format(spec: dict[str, Any]) -> dict[str, Any]:
    """Build JSON Schema for one saved format declaration."""
    ftype = spec.get("type")
    if ftype == "number":
        schema: dict[str, Any] = {"type": "number"}
        if spec.get("min") is not None:
            schema["minimum"] = spec["min"]
        if spec.get("max") is not None:
            schema["maximum"] = spec["max"]
        return schema
    if ftype == "boolean":
        return {"type": "boolean"}
    if ftype == "enum":
        return {"type": "string", "enum": list(spec.get("values", []))}
    if ftype == "string":
        schema = {"type": "string"}
        if spec.get("max_length") is not None:
            schema["maxLength"] = spec["max_length"]
        return schema
    if ftype == "list":
        return {
            "type": "array",
            "items": schema_for_format(spec.get("items") or {"type": "string"}),
        }
    if ftype == "object":
        fields = spec.get("fields") or []
        properties: dict[str, Any] = {}
        required: list[str] = []
        for f in fields:
            text = str(f)
            if text.endswith("[]"):
                properties[text[:-2]] = {"type": "array", "items": {"type": "string"}}
            else:
                properties[text] = {}
            required.append(text[:-2] if text.endswith("[]") else text)
        return {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        }
    return {}


def describe_format_schema(format_spec: dict[str, Any]) -> str:
    """A format declaration -> the structural description text (§4.4.3 generation rules per type).

    The caller should have validated the declaration's legality via
    templates.validate_template first.
    """
    ftype = format_spec.get("type")
    if ftype == "number":
        text = "a number"
        bounds = []
        if format_spec.get("min") is not None:
            bounds.append(f">= {format_spec['min']}")
        if format_spec.get("max") is not None:
            bounds.append(f"<= {format_spec['max']}")
        return f"{text} ({' / '.join(bounds)})" if bounds else text
    if ftype == "boolean":
        return "a boolean: true or false"
    if ftype == "enum":
        values = format_spec.get("values", [])
        return "one of the following enum values: " + ", ".join(str(v) for v in values)
    if ftype == "string":
        if format_spec.get("max_length") is not None:
            return f"a string (at most {format_spec['max_length']} characters)"
        return "a string"
    if ftype == "list":
        items = format_spec.get("items", {})
        return f"a JSON array whose elements are {describe_format_schema(items)}"
    if ftype == "object":
        fields = format_spec.get("fields", [])
        parts = []
        for f in fields:
            text = str(f)
            if text.endswith("[]"):
                parts.append(f"{text[:-2]} (list field; the value is a JSON array of strings)")
            else:
                parts.append(text)
        return "a JSON object with exactly these fields: " + ", ".join(parts)
    # A validated declaration never reaches here; as a safeguard return the type name, guaranteeing the function always returns a string
    return f"a value of type {ftype!r}"
