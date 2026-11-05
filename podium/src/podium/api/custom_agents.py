"""自定义 Agent（subagent 定义）端点（api.md §20）。

- GET    /api/custom-agents：列表（name / description / 时间，不含正文）；
- POST   /api/custom-agents：创建（body {name, content}）；
- GET    /api/custom-agents/{id}：详情（含 content 全文）；
- PUT    /api/custom-agents/{id}：整体替换（body {content}；PUT 语义 = 单文件
  全文替换；name 创建后不可变——frontmatter name 必须等于注册名，不符 400，
  改名 = 删除 + 新建，规则同 skills）；
- DELETE /api/custom-agents/{id}：删除（204；分发清理在下一轮同步）。

校验（api.md §20）：content 含 frontmatter；frontmatter name 必须 = 请求 name；
description 必填（提取存列，不允许手工改写）；content ≤ 512 KiB。当前仅
opencode 支持自定义 agent 分发（分发到 ~/.config/opencode/agents/）。
"""

from __future__ import annotations

import re

from aiohttp import web

from podium.api.errors import bad_request, error_response, not_found, parse_json_body
from podium.appkeys import KEY_PROVISIONING, KEY_STORE
from podium.extensions import extract_description, extract_name, parse_frontmatter
from podium.ids import new_custom_agent_id, now_ts

NAME_PATTERN = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
MAX_CONTENT_BYTES = 512 * 1024


def _validate_content(content: str, expected_name: str) -> tuple[str, str | web.Response]:
    """content 校验：frontmatter name = 注册名、description 必填、大小上限。

    返回 (description, None)；不合法返回 ("" , 错误响应)。
    """
    if len(content.encode("utf-8")) > MAX_CONTENT_BYTES:
        return "", error_response(
            400,
            "agent_def_invalid",
            f"content 超过 512 KiB 上限（{len(content.encode('utf-8'))} 字节）",
        )
    meta, _ = parse_frontmatter(content)
    front_name = extract_name(meta)
    if front_name != expected_name:
        return "", error_response(
            400,
            "agent_def_invalid",
            f"frontmatter name（{front_name!r}）必须与 name（{expected_name!r}）一致",
        )
    description = extract_description(meta)
    if not description:
        return "", error_response(
            400, "agent_def_invalid", "frontmatter description 必填（列表展示用，提取存列）"
        )
    return description, None


async def list_custom_agents(request: web.Request) -> web.Response:
    """GET /api/custom-agents：列表（不含正文）。"""
    rows = await request.app[KEY_STORE].list_custom_agents()
    return web.json_response({"items": rows, "total": len(rows)})


async def create_custom_agent(request: web.Request) -> web.Response:
    """POST /api/custom-agents：创建（201）。"""
    body = await parse_json_body(request)
    if body is None:
        return bad_request("请求体必须是 JSON 对象")
    name = body.get("name")
    content = body.get("content")
    if not isinstance(name, str) or not NAME_PATTERN.match(name):
        return bad_request(f"name 必填且须匹配 {NAME_PATTERN.pattern}（分发文件名 <name>.md）")
    if not isinstance(content, str) or not content.strip():
        return bad_request("content 必填（完整 markdown：frontmatter + 正文提示词）")
    store = request.app[KEY_STORE]
    existing = await store.get_custom_agent_by_name(name)
    if existing is not None:
        return error_response(409, "agent_def_name_taken", f"name 已存在：{name}")
    description, error = _validate_content(content, name)
    if error is not None:
        return error
    agent_id = new_custom_agent_id()
    ts = now_ts()
    await store.insert_custom_agent(
        agent_id=agent_id, name=name, description=description, content=content, ts=ts
    )
    request.app[KEY_PROVISIONING].schedule("auto")
    row = await store.get_custom_agent(agent_id)
    return web.json_response(_detail(row), status=201)


def _detail(row: dict) -> dict:
    """详情形态（含 content 全文）。"""
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "content": row["content"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


async def get_custom_agent(request: web.Request) -> web.Response:
    """GET /api/custom-agents/{id}：详情（含 content 全文）。"""
    agent_id = request.match_info["id"]
    row = await request.app[KEY_STORE].get_custom_agent(agent_id)
    if row is None:
        return not_found(f"custom agent 不存在：{agent_id}")
    return web.json_response(_detail(row))


async def replace_custom_agent(request: web.Request) -> web.Response:
    """PUT /api/custom-agents/{id}：整体替换（frontmatter name 必须等于注册名）。"""
    agent_id = request.match_info["id"]
    store = request.app[KEY_STORE]
    row = await store.get_custom_agent(agent_id)
    if row is None:
        return not_found(f"custom agent 不存在：{agent_id}")
    body = await parse_json_body(request)
    if body is None or not isinstance(body.get("content"), str):
        return bad_request('请求体必须是 {"content": "<markdown 全文>"}')
    description, error = _validate_content(body["content"], row["name"])
    if error is not None:
        return error
    await store.update_custom_agent_content(agent_id, body["content"], description, now_ts())
    request.app[KEY_PROVISIONING].schedule("auto")
    updated = await store.get_custom_agent(agent_id)
    return web.json_response(_detail(updated))


async def delete_custom_agent(request: web.Request) -> web.Response:
    """DELETE /api/custom-agents/{id}：删除（204；分发清理在下一轮同步）。"""
    agent_id = request.match_info["id"]
    deleted = await request.app[KEY_STORE].delete_custom_agent(agent_id)
    if not deleted:
        return not_found(f"custom agent 不存在：{agent_id}")
    request.app[KEY_PROVISIONING].schedule("auto")
    return web.Response(status=204)


def register_routes(app: web.Application) -> None:
    """Mount the custom agent routes (api.md §20)."""
    app.router.add_get("/api/custom-agents", list_custom_agents)
    app.router.add_post("/api/custom-agents", create_custom_agent)
    app.router.add_get("/api/custom-agents/{id}", get_custom_agent)
    app.router.add_put("/api/custom-agents/{id}", replace_custom_agent)
    app.router.add_delete("/api/custom-agents/{id}", delete_custom_agent)
