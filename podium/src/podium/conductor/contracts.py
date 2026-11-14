"""Routing condition evaluation helpers (protocol v4, Issue #151).

Structured results always arrive by submit (formatter channels / direct
endpoint tool_call) and land in the artifacts table; this module keeps only:

- parse_json_block: take the last ```json fenced block of a text and
  json.loads it (the fallback parsing of the llm_endpoint channel when the
  model answered without a tool call);
- value_text: the textual comparison form of an extracted value (numbers /
  booleans / null compare as their JSON spelling);
- condition_matches: whether one routing rule's when holds against the
  step's extracted entry values — the signal form is a conjunction list of
  routingConditions (`{"output": name, "op": …, "value"/"values": …}`),
  deterministic, no LLM involved.

Usage examples:
    ok = condition_matches({"verdict": "通过"}, [{"output": "verdict", "op": "match", "value": "通过"}])
    ok = condition_matches({"risk": "高"}, [
        {"output": "verdict", "op": "match", "value": "通过"},
        {"output": "risk", "op": "in", "values": ["高"]},
    ])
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
        raise ValueError("no ```json fenced block found in the reply")
    try:
        return json.loads(blocks[-1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"the ```json fenced block is not valid JSON: {exc}") from exc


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


def _atom_matches(extracted: dict[str, Any], atom: dict[str, Any]) -> bool:
    """One routingCondition atom against the step's extracted entry values (protocol v4).

    {"output": name, "op": …, "value"/"values": …} — the atom reads
    extracted[name]; a missing value (a format failure or an absent entry)
    never matches. Values compare in their textual form (numbers / booleans /
    null as their JSON spelling), so a boolean atom value of true matches the
    boolean entry value True. The legality of the forms is guaranteed by the
    static validation; the values are taken leniently here.
    """
    value = extracted.get(str(atom.get("output")))
    if value is None:
        return False
    operator = str(atom.get("op", "match"))
    operand = atom.get("values") if "values" in atom else atom.get("value")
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


def condition_matches(extracted: dict[str, Any], when: Any) -> bool:
    """Whether one routing rule's when holds against the step's extracted entry values (protocol v4, deterministic).

    The signal form is a conjunction list of routingConditions — every atom
    must hold (AND). True (unconditional) holds trivially; the default rule
    marker "otherwise" is decided by the caller (last rule, no prior hit) —
    this function answers False for it.
    """
    if when is True:
        return True
    if when == "otherwise" or not isinstance(when, list):
        return False
    return all(isinstance(atom, dict) and _atom_matches(extracted, atom) for atom in when)
