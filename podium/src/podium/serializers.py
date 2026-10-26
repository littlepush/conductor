"""行序列化（DB 行 → API/推送帧形态；internal 与 api 层共用的纯函数）。

独立成模块：internal/baton_ws（message / turn 推送帧）与 api 层
（历史接口）需要同一套行序列化，避免 internal → api 的跨层依赖。
"""

from __future__ import annotations

import json
from typing import Any

from podium.conductor.human_request import waiting_request_view


def _steps_total_from_template(template_json: Any) -> int | None:
    """从模板快照求步骤总数（m 口径）；快照缺失或形态异常返回 None。

    口径（api.md §4.2b）：m = 模板快照 steps 总数（含未执行步骤，
    human 步骤也计入）；模板改版不影响历史 turn（快照口径）。
    """
    if not template_json or not isinstance(template_json, str):
        return None
    try:
        template = json.loads(template_json)
    except (json.JSONDecodeError, TypeError):
        return None
    steps = template.get("steps") if isinstance(template, dict) else None
    # 空 steps 视为快照形态异常，统一走兜底 1（与简单 turn / 坏快照口径一致）
    return len(steps) if isinstance(steps, dict) and steps else None


def turn_to_api(row: dict[str, Any]) -> dict[str, Any]:
    """turn 行 → API 形态（§8.3：全部业务字段；JSON 列解析为对象）。

    prompt_json 不返回（prompt 内容经 messages 接口按 user 消息读取，
    避免在详情里重复大块内容）；template_json 不返回（发布时的模板快照
    仅作复现依据，模板本体经 /api/templates 读取）；response_text 以
    "response" 呈现（C3：终态回复，失败 / 中断终态为 null）。
    新增 steps_total：编排 turn = 模板快照 steps 总数；简单 turn 恒为 1
    （序列化时从快照求值，无数据库列，见 api.md §4.2b）。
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
    steps_total = _steps_total_from_template(row.get("template_json"))
    result["steps_total"] = steps_total if steps_total is not None else 1
    return result


def job_to_api(row: dict[str, Any], *, include_prompt_history: bool = False) -> dict[str, Any]:
    """job 行 → API / WS job 帧形态（§8.3 jobs 接口；JSON 列解析为对象）。

    prompt_history 默认不返回（体积大；列表帧与 WS job 帧不含）。
    显式 ?include=prompt_history（仅 job 详情端点支持）才附加：
    prompt_history_json 解析为字符串数组（一次格式修复重跑 = 一条纠正
    提示）；库里为 NULL（从未纠正）时为 []。
    """
    result: dict[str, Any] = {}
    for key, value in row.items():
        if key in ("prompt_json", "prompt_history_json"):
            continue
        if key == "usage_json":
            result["usage"] = json.loads(value) if value else None
        elif key == "output_json":
            result["output"] = json.loads(value) if value else None
        elif key == "waiting_request_json":
            # 等待中的人工请求原文：库里存的是 JSON 文本，对外是对象
            result["waiting_request"] = waiting_request_to_api(value)
        else:
            result[key] = value
    if include_prompt_history:
        raw = row.get("prompt_history_json")
        result["prompt_history"] = json.loads(raw) if raw else []
    return result


def waiting_request_to_api(value: Any) -> dict[str, Any] | None:
    """等待中的人工请求原文（库内 JSON 文本 → 对外对象）。

    对外只给 kind / title / description / options 四个字段（客户端据此
    渲染提问界面）；内部用的 request_id 不对外呈现。
    """
    if not value:
        return None
    try:
        payload = json.loads(value) if isinstance(value, str) else value
    except (json.JSONDecodeError, TypeError):
        return None
    return waiting_request_view(payload)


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


def job_transition_to_api(row: dict[str, Any]) -> dict[str, Any]:
    """job_transitions 行 → API 形态（detail_json 解析为 detail 对象）。

    matched 是首个命中规则的下标（无命中为 null）；detail 是评估明细
    （job_status + 逐规则 eligible / matched 记录，engine 落库口径）。
    """
    return {
        "id": row["id"],
        "from_job_id": row["from_job_id"],
        "step_id": row["step_id"],
        "matched": row["matched"],
        "detail": json.loads(row["detail_json"]) if row["detail_json"] else None,
        "next_step_id": row["next_step_id"],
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


def queued_task_to_api(row: dict[str, Any]) -> dict[str, Any]:
    """排队任务行 → API 形态（§4.9 item；prompt 返回用户原始输入的完整块）。

    prompt_json 解析为块数组（前端回填输入框的数据源）；模板只给快照标识
    conductor_template = {name, version}（模板本体不外露，与 turn 详情同
    口径），简单任务为 null。
    """
    return {
        "queue_id": row["queue_id"],
        "session_id": row["session_id"],
        "created_at": row["created_at"],
        "provider": row["provider"],
        "agent": row["agent"],
        "thought_level": row["thought_level"],
        "workdir": row["workdir"],
        "prompt": json.loads(row["prompt_json"]),
        "conductor_template": (
            {"name": row["template_name"], "version": row["template_version"]}
            if row["template_name"] is not None
            else None
        ),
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
