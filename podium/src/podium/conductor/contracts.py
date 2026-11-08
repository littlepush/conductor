"""Transition condition evaluation helpers (the unified outputs model).

The marker / inline contract machinery is gone: structured results always
arrive by submit (formatter job channel / direct endpoint tool_call) and land
in the artifacts table; this module keeps only:

- parse_json_block: take the last ```json fenced block of a text and
  json.loads it (the fallback parsing of the llm_endpoint channel when the
  model answered without a tool call);
- value_text: the textual comparison form of an extracted value (numbers /
  booleans / null compare as their JSON spelling);
- condition_matches: the deterministic evaluation of one transition rule
  (the operator system, AND across multiple keys; no LLM involved).

Usage examples:
    ok = condition_matches(extracted, {"output.verdict": "通过"}, job_status="completed")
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


def condition_matches(
    extracted: dict[str, Any] | None, when: dict[str, Any], *, job_status: str
) -> bool:
    """The condition evaluation of a single transition rule (§4.2.2: the operator system, AND across multiple keys; deterministic, no LLM).

    - the status key: bare value / match equality, or in (the value belongs to the list);
    - the output.<name> key: scalar fields use bare value / match / in (textual-form
      comparison); list fields use contains (the list contains the value) /
      contains_any (the list and the list have an intersection);
    - a missing contract / extraction -> no match.
    """
    for key, spec in when.items():
        operator, operand = _parse_condition(spec)
        if key == "status":
            if operator == "in":
                options = {value_text(v) for v in operand} if isinstance(operand, list) else set()
                if job_status not in options:
                    return False
            elif job_status != operand:
                return False
            continue
        if not key.startswith("output."):
            continue
        name = key[len("output.") :]
        actual = (extracted or {}).get(name)
        if operator in ("contains", "contains_any"):
            # List operators: the extracted value must be a list (guaranteed by the validation for fields declared as [])
            items = actual if isinstance(actual, list) else None
            if items is None:
                return False
            if operator == "contains":
                target = value_text(operand)
                if not any(value_text(item) == target for item in items):
                    return False
            else:
                options = {value_text(v) for v in operand} if isinstance(operand, list) else set()
                if not any(value_text(item) in options for item in items):
                    return False
        else:
            # Scalar operators (bare value / match / in): compared in textual form
            if operator == "in":
                options = {value_text(v) for v in operand} if isinstance(operand, list) else set()
                if value_text(actual) not in options:
                    return False
            elif value_text(actual) != value_text(operand):
                return False
    return True
