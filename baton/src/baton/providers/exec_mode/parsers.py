"""Parsers module."""

from __future__ import annotations

import json
from dataclasses import dataclass

KIND_TEXT = "text"
KIND_TOOL = "tool"
KIND_ERROR = "error"


@dataclass(frozen=True)
class Item:
    """Item."""

    kind: str
    payload: object


class PlainParser:
    """Plain Parser."""

    def feed(self, line: str) -> list[Item]:
        if line.strip():
            return [Item(KIND_TEXT, line.rstrip("\n") + "\n")]
        return []


class JsonlParser:
    """Jsonl Parser."""

    def feed(self, line: str) -> list[Item]:
        text = line.strip()
        if not text:
            return []
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            return []
        if not isinstance(obj, dict):
            return []
        kind = obj.get("type")
        if kind == KIND_TEXT and isinstance(obj.get("text"), str):
            return [Item(KIND_TEXT, obj["text"])]
        if kind == KIND_TOOL:
            return [Item(KIND_TOOL, obj)]
        if kind == KIND_ERROR and isinstance(obj.get("message"), str):
            return [Item(KIND_ERROR, obj["message"])]
        return []


def build_parser(parser_name: str) -> PlainParser | JsonlParser:
    """Build parser."""
    if parser_name == "plain":
        return PlainParser()
    if parser_name == "jsonl":
        return JsonlParser()
    raise ValueError(f"unknown parser: {parser_name} (only plain / jsonl are supported)")
