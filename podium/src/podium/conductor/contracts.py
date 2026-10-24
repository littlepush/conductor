"""输出契约：追加措辞生成、确定性提取、格式修复重跑判定（设计文档 §4.3）。

三层职责：
- 追加措辞（权威原文，templates.md 保存不变内容）：在四段拼接结果末尾追加
  「追加不改写」的格式要求（marker 单独一行 VERDICT / json 围栏块）；
- 确定性提取：marker 取最后一条 assistant 消息中**最后一次**匹配的标记行；
  json 取最后一个 ```json 围栏块 → json.loads → 校验必填字段与类型；
  无 LLM 参与解析；
- 格式修复重跑判定（C1 预留的 retry_decider 接线处）：解析失败 → 返回纠正
  提示并要求同 job 重跑；预算耗尽 → job failed(output_format_error)。

用法示例：
    prompt = append_contract(base_prompt, output_spec)
    value = extract_output(output_spec, text)   # 提取成功返回值，失败 None
"""

from __future__ import annotations

import json
import re
from typing import Any

# 追加措辞权威原文（§4.3(1a)：追加不改写；首行分隔标记 + 要求 + 枚举/字段清单）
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
# 标记行提取（取最后一次匹配；行首 VERDICT: 前缀 + 值）
_VERDICT_RE = re.compile(r"^\s*VERDICT:\s*(.+?)\s*$", re.MULTILINE)
# ```json 围栏块提取
_JSON_FENCE_RE = re.compile(r"```json\s*(.*?)```", re.DOTALL)

# 纠正提示权威措辞（§4.3(2)：同 agent 会话续接的增量消息，templates.md 保存原文）
STEP_CORRECTION_HINT = (
    "你上一次回复的结尾缺少流程调度所需的标记，不改变你已输出的内容，"
    "请重新给出完整回复，并按系统附加要求在结尾追加标记。"
)


def contract_requirement_text(output: dict[str, Any]) -> str:
    """契约声明 → 追加措辞（§4.3 权威原文；调用方先经静态校验）。"""
    ctype = output.get("type")
    if ctype == "marker":
        enums = " / ".join(_marker_enums(output["pattern"]))
        return "\n".join(line.replace("{enums}", enums) for line in CONTRACT_MARKER_LINES)
    if ctype == "json":
        fields = "、".join(str(f) for f in output.get("fields", []))
        return "\n".join(line.replace("{fields}", fields) for line in CONTRACT_JSON_LINES)
    return ""


def append_contract(prompt: str, output: dict[str, Any] | None) -> str:
    """在四段拼接结果末尾追加格式要求（无契约原样返回）。"""
    if not output:
        return prompt
    text = contract_requirement_text(output)
    if not text:
        return prompt
    return f"{prompt}\n\n{text}"


def _marker_enums(pattern: str) -> list[str]:
    """marker pattern 的枚举值列表（校验已保证非空枚举）。"""
    return [part.strip() for part in pattern.split("|")]


def parse_json_block(text: str) -> Any:
    """取文本中最后一个 ```json 围栏块并 json.loads；无合法块抛 ValueError。"""
    blocks = _JSON_FENCE_RE.findall(text or "")
    if not blocks:
        raise ValueError("回复中未找到 ```json 围栏代码块")
    try:
        return json.loads(blocks[-1])
    except json.JSONDecodeError as exc:
        raise ValueError(f"```json 围栏块不是合法 JSON：{exc}") from exc


def extract_output(output: dict[str, Any], text: str) -> dict[str, Any]:
    """从最终消息文本提取契约值，返回扁平字典（供转移条件与 output_json）。

    - marker：最后一次标记行的值（必须 ∈ 枚举）→ {name: value}；
    - json：最后一个围栏块（必须含全部声明字段，[] 结尾的字段须为列表）
      → {字段名: 值, ...}。
    提取 / 校验失败抛 ValueError（message 为具体失败原因，供纠正提示与
    format_failed 错误信息使用）。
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
    """提取值 / 条件值的文本形态（T2 分流的新口径，§4.2.5）。

    数字 / 布尔 / null 按其文本形态参与比较：布尔转 true / false（JSON 书写
    形态），数字转十进制字面量，null 转 null（同为 JSON 书写形态，避免
    str(None) 产出 "None" 使空值误命中字符串条件）。现行实现按 JSON 文本
    双向比较，数字 / 布尔标量与字符串条件值恒不相等（裸值条件是死路径）；
    改为文本形态比较后该路径可用，且不影响任何可正常运行的存量模板。
    """
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _parse_condition(spec: Any) -> tuple[str, Any]:
    """条件值的两种语法形态（§4.2.1）：裸值 = match 简写；单键对象 = 操作符。

    形态合法性由静态校验保证，这里按宽松方式取值（非法形态不会到达）。
    """
    if isinstance(spec, dict) and spec:
        operator, operand = next(iter(spec.items()))
        return str(operator), operand
    return "match", spec


def condition_matches(
    extracted: dict[str, Any] | None, when: dict[str, Any], *, job_status: str
) -> bool:
    """单条转移规则的条件求值（§4.2.2：操作符体系，多键 AND；确定性，无 LLM）。

    - status 键：裸值 / match 等值，或 in（值属于清单）；
    - output.<名> 键：标量字段用裸值 / match / in（文本形态比较），
      清单字段用 contains（清单含值）/ contains_any（清单与清单有交集）；
    - 契约 / 提取缺失 → 不匹配。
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
            # 清单操作符：提取值必须是清单（声明为 [] 的字段，校验保证）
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
            # 标量操作符（裸值 / match / in）：按文本形态比较
            if operator == "in":
                options = {value_text(v) for v in operand} if isinstance(operand, list) else set()
                if value_text(actual) not in options:
                    return False
            elif value_text(actual) != value_text(operand):
                return False
    return True
