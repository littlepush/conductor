"""API 层公共序列化与发布参数解析（sessions / turns 共用）。"""

from __future__ import annotations

import json
import os
from typing import Any

from aiohttp import web

from podium.api.errors import bad_request


def turn_to_api(row: dict[str, Any]) -> dict[str, Any]:
    """turn 行 → API 形态（§8.3：全部业务字段；JSON 列解析为对象）。

    prompt_json 不返回（prompt 内容经 messages 接口按 user 消息读取，
    避免在详情里重复大块内容）。
    """
    result: dict[str, Any] = {}
    for key, value in row.items():
        if key == "prompt_json":
            continue
        if key == "usage_json":
            result["usage"] = json.loads(value) if value else None
        elif key == "open_tool_calls_json":
            result["open_tool_calls"] = json.loads(value) if value else None
        else:
            result[key] = value
    return result


def session_to_api(
    row: dict[str, Any], *, active_turn: dict[str, Any] | None = None
) -> dict[str, Any]:
    """会话行 → API 形态（详情含 active_turn：在途 turn 快照或 null）。"""
    result = dict(row)
    result["active_turn"] = turn_to_api(active_turn) if active_turn else None
    return result


def message_to_api(row: dict[str, Any]) -> dict[str, Any]:
    """消息行 → API 形态（§7.2：content 结构化块 + text 拼接文本）。"""
    return {
        "id": row["id"],
        "turn_id": row["turn_id"],
        "session_id": row["session_id"],
        "message_id": row["message_id"],
        "role": row["role"],
        "subagent": row["subagent"],
        "origin": row["origin"],
        "content": json.loads(row["content_json"]),
        "text": row["content_text"],
        "synthetic_message_id": bool(row["synthetic_message_id"]),
        "started_at": row["started_at"],
        "ended_at": row["ended_at"],
    }


def tool_call_to_api(row: dict[str, Any], *, include_raw: bool) -> dict[str, Any]:
    """工具调用行 → API 形态（raw 默认不返回，显式 ?include=raw 才含，§8.1）。"""
    result = {
        "turn_id": row["turn_id"],
        "tool_call_id": row["tool_call_id"],
        "session_id": row["session_id"],
        "title": row["title"],
        "name": row["name"],
        "kind": row["kind"],
        "action": row["action"],
        "targets": json.loads(row["targets_json"]) if row["targets_json"] else None,
        "status": row["status"],
        "background": bool(row["background"]),
        "content": json.loads(row["content_json"]) if row["content_json"] else None,
        "locations": json.loads(row["locations_json"]) if row["locations_json"] else None,
        "started_at": row["started_at"],
        "ended_at": row["ended_at"],
    }
    if include_raw:
        result["raw"] = json.loads(row["raw_json"]) if row["raw_json"] else None
    return result


def extract_turn_params(
    body: dict[str, Any], *, require_all: bool
) -> tuple[dict[str, Any] | None, web.Response | None]:
    """解析发布参数：provider / workdir / agent / text|prompt → 块列表。

    require_all=True（创建会话）：provider 与 workdir 必填；
    require_all=False（追加）：允许缺省（由调用方回退会话缺省值）。
    返回 (参数 dict, 错误响应)。错误时前者为 None。
    """

    def fail(message: str):
        return None, bad_request(message)

    provider = body.get("provider")
    workdir = body.get("workdir")
    agent = body.get("agent")
    text = body.get("text")
    prompt = body.get("prompt")

    for name, value in (("provider", provider), ("workdir", workdir), ("agent", agent)):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            return fail(f"{name} 必须是非空字符串")
    provider = provider.strip() if isinstance(provider, str) else None
    workdir = workdir.strip() if isinstance(workdir, str) else None
    agent = agent.strip() if isinstance(agent, str) else None

    if require_all:
        if not provider:
            return fail("缺少 provider（创建会话必带首个 turn）")
        if not workdir:
            return fail("缺少 workdir（创建会话必带首个 turn）")
    if text is not None and prompt is not None:
        return fail("text 与 prompt 二选一，不允许同时给出")
    if text is None and prompt is None:
        return fail("缺少 prompt 内容（text 或 prompt 二选一）")
    if text is not None:
        if not isinstance(text, str) or not text:
            return fail("text 必须是非空字符串")
        blocks: list[dict] = [{"type": "text", "text": text}]
    else:
        if not isinstance(prompt, list) or not prompt:
            return fail("prompt 必须是非空块列表")
        blocks = prompt

    return {"provider": provider, "workdir": workdir, "agent": agent, "blocks": blocks}, None


def resolve_workdir(
    explicit: str | None, default_workdir: str | None
) -> tuple[str | None, web.Response | None]:
    """解析最终 workdir 并校验存在（§8.2：须为存在的目录，否则 400）。"""
    workdir = explicit or default_workdir
    if not workdir:
        return None, bad_request("缺少 workdir（本会话无缺省值，必须显式给出）")
    if not os.path.isdir(workdir):
        return None, bad_request(f"workdir 不是存在的目录：{workdir}")
    return workdir, None


def title_from_blocks(blocks: list[dict]) -> str:
    """会话标题：首条 prompt 的首段文本前 50 字符（无文本块 → 空标题，边界无害）。"""
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text", "")).strip()
            if text:
                return text[:50]
    return ""


def text_content(blocks: list[dict]) -> str:
    """全部文本块拼接（user prompt 消息的 content_text）。"""
    parts = []
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text", "")))
    return "".join(parts)
