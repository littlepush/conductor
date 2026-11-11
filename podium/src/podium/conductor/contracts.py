"""Transition condition evaluation helpers (the unified outputs model).

The marker / inline contract machinery is gone: structured results always
arrive by submit (formatter job channel / direct endpoint tool_call) and land
in the artifacts table; this module keeps only:

- parse_json_block: take the last ```json fenced block of a text and
  json.loads it (the fallback parsing of the llm_endpoint channel when the
  model answered without a tool call);
- value_text: the textual comparison form of an extracted value (numbers /
  booleans / null compare as their JSON spelling);
- branch_matches: whether one routing branch's when matches the table's own
  result value (protocol v3, Issue #134 — a branch condition is scoped to a
  single result; no LLM involved).

Usage examples:
    ok = branch_matches("通过", "通过")
    ok = branch_matches("需修改", {"in": ["需修改", "需人工确认"]})
"""

from __future__ import annotations

import json
import re
from typing import Any

# ```json fenced block extraction
_JSON_FENCE_RE = re.compile(r"```json\s*\n(.*?)```", re.DOTALL)


def parse_json_block(text: str) -> Any:
    """Take the last ```json fenced block of the text and json.loads it; raise ValueError when there is no valid block."""
    blocks = _JSON_FENCE_RE.findall(text or "")
    if not blocks:
        raise ValueError("回复中未找到 ```json 围栏代码块")
    try:
        return json.loads(blocks[-1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"```json 围栏块不是合法 JSON：{exc}") from exc


def value_text(value: Any) -> str:
    """The textual form of an extracted value / condition value (the new reading of the T2 split, §4.2.5).

    Numbers / booleans / null participate in comparisons in their textual
    form: booleans become true / false (the JSON spelling), numbers become
    decimal literals, and null becomes null (also the JSON spelling, avoiding
    str(None) producing "None" and falsely matching string conditions). The
    current implementation compares bidirectionally as JSON text, so numeric /
    boolean scalars never equal string condition values (a bare-value
    condition is a dead path); switching to textual-form comparison makes that
    path usable without affecting any existing template that runs normally.
    """
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _parse_condition(spec: Any) -> tuple[str, Any]:
    """The two syntactic forms of a condition value (§4.2.1): a bare value = the match shorthand; a single-key object = an operator.

    The legality of the forms is guaranteed by the static validation; the value
    is taken leniently here (illegal forms never reach this point).
    """
    if isinstance(spec, dict) and spec:
        operator, operand = next(iter(spec.items()))
        return str(operator), operand
    return "match", spec


def branch_matches(value: Any, when: Any) -> bool:
    """Whether one routing branch's when matches the table's own result value (protocol v3, deterministic).

    when forms: True (unconditional) / a bare literal (the match shorthand) /
    an operator object ({"in"/"match": …} for scalars, {"contains"/
    "contains_any": …} for list results); values compare in their textual
    form (numbers / booleans / null as their JSON spelling). The default
    branch marker "otherwise" is decided by the caller (last branch, no prior
    hit in the table) — this function answers False for it. A list operator
    against a non-list value never matches.
    """
    if when is True:
        return True
    if when == "otherwise":
        return False
    operator, operand = _parse_condition(when)
    if operator in ("contains", "contains_any"):
        items = value if isinstance(value, list) else None
        if items is None:
            return False
        if operator == "contains":
            target = value_text(operand)
            return any(value_text(item) == target for item in items)
        options = {value_text(v) for v in operand} if isinstance(operand, list) else set()
        return any(value_text(item) in options for item in items)
    if operator == "in":
        options = {value_text(v) for v in operand} if isinstance(operand, list) else set()
        return value_text(value) in options
    return value_text(value) == value_text(operand)
