"""api 层序列化与发布参数解析（会话 / turn 接口共用）。

行序列化（turn_to_api / message_to_api / tool_call_to_api）在
podium.serializers（internal 推送帧共用，避免跨层依赖）；本模块只留
会话专用组装与请求体解析。
"""

from __future__ import annotations

import os
from typing import Any

from aiohttp import web

from podium.api.errors import bad_request
from podium.serializers import turn_to_api  # noqa: F401  # re-export 兼容既有引用


def session_to_api(
    row: dict[str, Any],
    *,
    active_turn: dict[str, Any] | None = None,
    queued_count: int | None = None,
) -> dict[str, Any]:
    """会话行 → API 形态。

    active_turn：在途 turn 快照或 null（列表与详情同口径）；queued_count：
    排队任务数量（仅会话详情传入真实值——列表场景缺省 None 不输出该字段，
    避免每项带恒为 0 的假数据）。
    """
    result = dict(row)
    result["active_turn"] = turn_to_api(active_turn) if active_turn else None
    if queued_count is not None:
        result["queued_count"] = queued_count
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
    thought_level = body.get("thought_level")
    conductor_template = body.get("conductor_template")
    text = body.get("text")
    prompt = body.get("prompt")

    for name, value in (
        ("provider", provider),
        ("workdir", workdir),
        ("agent", agent),
        ("thought_level", thought_level),
        ("conductor_template", conductor_template),
    ):
        if value is not None and (not isinstance(value, str) or not value.strip()):
            return fail(f"{name} 必须是非空字符串")
    provider = provider.strip() if isinstance(provider, str) else None
    workdir = workdir.strip() if isinstance(workdir, str) else None
    agent = agent.strip() if isinstance(agent, str) else None
    # thought_level 只校验非空字符串，值内容不校验（透传；非法值由 baton 降级，设计 D5）
    thought_level = thought_level.strip() if isinstance(thought_level, str) else None
    conductor_template = conductor_template.strip() if isinstance(conductor_template, str) else None

    if require_all:
        # conductor_template 存在时 provider 不再必填（§4.5：各步骤回退会话
        # 缺省值，仍缺的步骤在发布时 400 指名）
        if not provider and not conductor_template:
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

    return {
        "provider": provider,
        "workdir": workdir,
        "agent": agent,
        "thought_level": thought_level,
        "conductor_template": conductor_template,
        "blocks": blocks,
    }, None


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


def resolve_step_providers(template_body: dict, default_provider: str | None) -> list[str]:
    """编排发布的步骤 provider 解析检查（§4.5）：agent 步骤无 provider 且会话
    也无缺省值时，返回缺失的步骤名列表（调用方转 400 指名）。"""
    missing: list[str] = []
    for step_id, step in (template_body.get("steps") or {}).items():
        if not isinstance(step, dict):
            continue
        if step.get("type") == "human":
            continue  # human 步骤不声明 provider
        if not step.get("provider") and not default_provider:
            missing.append(step_id)
    return missing


def title_from_blocks(blocks: list[dict]) -> str:
    """会话标题：首条 prompt 的首段文本前 50 字符（无文本块 → 空标题，边界无害）。"""
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text", "")).strip()
            if text:
                return text[:50]
    return ""
