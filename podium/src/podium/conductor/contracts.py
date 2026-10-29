"""Output contracts: append-wording generation, deterministic extraction, and the format-repair rerun decision (design doc §4.3).

Three layers of responsibility:

- Append wording (the authoritative original text, kept unchanged in
  templates.md): append the "append-does-not-rewrite" format requirement at the
  end of the four-part assembled result (a marker line VERDICT / a json fenced
  block on its own line);
- Deterministic extraction: the marker takes the **last** matching marker line
  of the last assistant message; the json takes the last ```json fenced block
  -> json.loads -> validation of required fields and types; no LLM is involved
  in parsing;
- The format-repair rerun decision (the retry_decider wiring point reserved by
  C1): on a parse failure -> return a correction hint and ask the same job to
  rerun; when the budget is exhausted -> the job fails(output_format_error).

Usage examples:
    value = extract_output(output_spec, text)   # returns the extracted value on success, None on failure
"""

from __future__ import annotations

import json
import re
from typing import Any

# The authoritative original text of the append wording (§4.3(1a): append without rewriting;
# first line is the separation marker + the requirement + the enum/field list)
CONTRACT_MARKER_LINES = (
    "---（编排系统附加，不改变你的任何输出规范）---",
    "请在完成你的全部正常输出之后，于回复最末尾追加单独一行，格式为「VERDICT: 结论」。",
    "结论只能从以下取值中选择：{enums}。此行仅供流程调度使用。",
)
CONTRACT_JSON_LINES = (
    "---（编排系统附加，不改变你的任何输出规范）---",
    "请在完成你的全部正常输出之后，于回复最末尾追加一个 ```json 围栏代码块，"
    "块内为恰好含以下字段的对象：{fields}。",
    "此块仅供流程调度使用。",
)

# Marker line extraction (take the last match; the VERDICT: prefix at line start + the value)
_VERDICT_RE = re.compile(r"^VERDICT:\s*(.+?)\s*$", re.MULTILINE)
# ```json fenced block extraction
_JSON_FENCE_RE = re.compile(r"```json\s*\n(.*?)```", re.DOTALL)

# The authoritative correction hint wording (§4.3(2): an incremental message continuing the same agent session; the original text is kept in templates.md)
STEP_CORRECTION_HINT = (
    "你上一次回复的结尾缺少流程调度所需的标记，不改变你已输出的内容，"
    "请重新给出完整回复，并按系统附加要求在结尾追加标记。"
)


def contract_requirement_text(output: dict[str, Any]) -> str:
    """Contract declaration -> append wording (§4.3 authoritative original text; the caller runs the static validation first)."""
    ctype = output.get("type")
    if ctype == "marker":
        enums = " / ".join(_marker_enums(output["pattern"]))
        return "\n".join(line.replace("{enums}", enums) for line in CONTRACT_MARKER_LINES)
    if ctype == "json":
        fields = "、".join(str(f) for f in output.get("fields", []))
        return "\n".join(line.replace("{fields}", fields) for line in CONTRACT_JSON_LINES)
    return ""


def append_contract(prompt: str, output: dict[str, Any] | None) -> str:
    """Append the format requirement at the end of the four-part assembled result (returns the prompt unchanged when there is no contract)."""
    if not output:
        return prompt
    text = contract_requirement_text(output)
    if not text:
        return prompt
    return f"{prompt}\n\n{text}"


def _marker_enums(pattern: str) -> list[str]:
    """The enum value list of a marker pattern (validation guarantees a non-empty enum)."""
    return [part.strip() for part in pattern.split("|")]


def parse_json_block(text: str) -> Any:
    """Take the last ```json fenced block of the text and json.loads it; raise ValueError when there is no valid block."""
    blocks = _JSON_FENCE_RE.findall(text or "")
    if not blocks:
        raise ValueError("回复中未找到 ```json 围栏代码块")
    try:
        return json.loads(blocks[-1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"```json 围栏块不是合法 JSON：{exc}") from exc


def extract_output(output: dict[str, Any], text: str) -> dict[str, Any]:
    """Extract the contract values from the final message text, returning a flat dictionary (for transition conditions and output_json).

    - marker: the value of the last marker line (must be ∈ the enum) -> {name: value};
    - json: the last fenced block (must contain all declared fields; fields ending
      with [] must be lists) -> {field name: value, ...}.
    Extraction / validation failures raise ValueError (the message is the
    concrete failure reason, used by the correction hint and the format_failed
    error message).
    """
    ctype = output.get("type")
    if ctype == "marker":
        matches = _VERDICT_RE.findall(text or "")
        if not matches:
            raise ValueError("回复中未找到 VERDICT 标记行")
        value = matches[-1]
        enums = _marker_enums(output["pattern"])
        if value not in enums:
            raise ValueError(f"标记值 {value!r} 不在枚举 {enums} 内")
        return {str(output["name"]): value}
    if ctype == "json":
        parsed = parse_json_block(text)
        if not isinstance(parsed, dict):
            raise ValueError("```json 围栏块内容不是对象")
        result: dict[str, Any] = {}
        for field in output.get("fields", []):
            name = str(field)
            if name.endswith("[]"):
                base = name[:-2]
                if base not in parsed:
                    raise ValueError(f"围栏块缺少必填字段：{base}")
                if not isinstance(parsed[base], list):
                    raise ValueError(f"字段 {base} 必须是列表（声明为 {name}）")
                result[base] = parsed[base]
            else:
                if name not in parsed:
                    raise ValueError(f"围栏块缺少必填字段：{name}")
                result[name] = parsed[name]
        return result
    raise ValueError(f"未知契约类型：{ctype!r}")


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
