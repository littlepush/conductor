"""exec 模式输出解析器（设计文档 §3.5）：plain / jsonl。

解析器只负责把 stdout 行变成结构化条目（kind, payload），事件合成在 runner：
- plain：每条非空行 → 一条 assistant 文本（整体一条消息，按行流式）；
- jsonl：每行一个 JSON 对象，支持三类（其余类型前向兼容、安静跳过）：
  {"type": "text",  "text": …}                 → assistant 文本；
  {"type": "tool",  "name" | "title", "rawInput"} → 工具调用（行为归一化复用
    toolmap，与 ACP 模式同源，§2.6.1）；
  {"type": "error", "message": …}              → error 事件。
坏 JSON 行（恶意样本）安静跳过，不炸进程。
"""

from __future__ import annotations

import json
from dataclasses import dataclass

# 解析条目类型
KIND_TEXT = "text"
KIND_TOOL = "tool"
KIND_ERROR = "error"


@dataclass(frozen=True)
class Item:
    """一条解析结果：kind + payload。"""

    kind: str
    payload: object


class PlainParser:
    """plain 解析：非空行 → 文本条目（保留行结构，追加换行）。"""

    def feed(self, line: str) -> list[Item]:
        if line.strip():
            return [Item(KIND_TEXT, line.rstrip("\n") + "\n")]
        return []


class JsonlParser:
    """jsonl 解析：每行一个 JSON 对象（text / tool / error）。"""

    def feed(self, line: str) -> list[Item]:
        text = line.strip()
        if not text:
            return []
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            return []  # 坏行：安静跳过（恶意样本不炸）
        if not isinstance(obj, dict):
            return []
        kind = obj.get("type")
        if kind == KIND_TEXT and isinstance(obj.get("text"), str):
            return [Item(KIND_TEXT, obj["text"])]
        if kind == KIND_TOOL:
            return [Item(KIND_TOOL, obj)]
        if kind == KIND_ERROR and isinstance(obj.get("message"), str):
            return [Item(KIND_ERROR, obj["message"])]
        return []  # 未知类型：前向兼容，安静跳过


def build_parser(parser_name: str) -> PlainParser | JsonlParser:
    """按 catalog 条目的 parser 字段构建解析器。"""
    if parser_name == "plain":
        return PlainParser()
    if parser_name == "jsonl":
        return JsonlParser()
    raise ValueError(f"unknown parser: {parser_name} (only plain / jsonl are supported)")
