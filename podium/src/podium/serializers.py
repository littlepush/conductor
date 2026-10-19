"""行序列化（DB 行 → API/推送帧形态；internal 与 api 层共用的纯函数）。

独立成模块：internal/baton_ws（message / turn 推送帧）与 api 层
（历史接口）需要同一套行序列化，避免 internal → api 的跨层依赖。
"""

from __future__ import annotations

import json
from typing import Any


def turn_to_api(row: dict[str, Any]) -> dict[str, Any]:
    """turn 行 → API 形态（§8.3：全部业务字段；JSON 列解析为对象）。

    prompt_json 不返回（prompt 内容经 messages 接口按 user 消息读取，
    避免在详情里重复大块内容）；template_json 不返回（发布时的模板快照
    仅作复现依据，模板本体经 /api/templates 读取）；response_text 以
    "response" 呈现（C3：终态回复，失败 / 中断终态为 null）。
    """
    result: dict[str, Any] = {}
    for key, value in row.items():
        if key in ("prompt_json", "template_json"):
            continue
        if key == "usage_json":
            result["usage"] = json.loads(value) if value else None
        elif key == "open_tool_calls_json":
            result["open_tool_calls"] = json.loads(value) if value else None
        elif key == "response_text":
            result["response"] = value
        else:
            result[key] = value
    return result


def job_to_api(row: dict[str, Any]) -> dict[str, Any]:
    """job 行 → API / WS job 帧形态（§8.3 jobs 接口；JSON 列解析为对象）。"""
    result: dict[str, Any] = {}
    for key, value in row.items():
        if key in ("prompt_json", "prompt_history_json"):
            # prompt 全文与纠正提示历史不进列表帧（体积大；复现走库内排障）
            continue
        if key == "usage_json":
            result["usage"] = json.loads(value) if value else None
        elif key == "output_json":
            result["output"] = json.loads(value) if value else None
        else:
            result[key] = value
    return result


def artifact_to_api(row: dict[str, Any]) -> dict[str, Any]:
    """artifact 行 → API 形态（format_json 解析为 format 对象）。"""
    return {
        "turn_id": row["turn_id"],
        "session_id": row["session_id"],
        "name": row["name"],
        "job_id": row["job_id"],
        "formatted": bool(row["formatted"]),
        "format": json.loads(row["format_json"]) if row["format_json"] else None,
        "update_mode": row["update_mode"],
        "content": row["content"],
        "created_at": row["created_at"],
    }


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
