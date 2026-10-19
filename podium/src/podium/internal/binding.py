"""binding HTTP 端点（协议 §4，冻结路径，无 /api 前缀）。

- GET  /sessions/{sid}/providers/{provider}/binding
    → 200 {"agent_session_id": …} / 404（查无）；
- PUT  同路径，body {"agent_session_id": …} → 204；
- 对话槽位形态（设计 §4.7，C2）：
  GET/PUT /sessions/{sid}/providers/{provider}/conversations/{conversation}/binding
  ——binding 键扩展为 (session_id, provider, conversation) 三元组；
  conversation 取值同编排步骤名规则（^[a-z][a-z0-9_]{0,31}$），main 即主槽；
- 鉴权：不要求用户凭证（协议决策 12），受 auth 中间件双层防护
  （D15 回环来源 + D16 turn 令牌，失败 401）。

兼容性（C2 回滚前提）：既有无槽位路径冻结不动，等价主槽 main——
旧版 baton（不带 --conversation）只走旧路径，行为与升级前逐字一致；
新版 baton 缺省也不传槽位参数，同样只走旧路径。
"""

from __future__ import annotations

import re

from aiohttp import web

from podium.appkeys import KEY_STORE
from podium.ids import now_ts

# 对话槽位命名（设计 §4.7：编排 job 槽位 = step id；main 即主槽）
CONVERSATION_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def _validate_conversation(request: web.Request) -> str | None:
    """取并校验路径中的槽位名；不合法返回 None（调用方转 400）。"""
    conversation = request.match_info["conversation"]
    if not CONVERSATION_PATTERN.match(conversation):
        return None
    return conversation


async def get_binding(request: web.Request) -> web.Response:
    """GET binding：命中 200；查无 404。"""
    store = request.app[KEY_STORE]
    session_id = request.match_info["session_id"]
    provider = request.match_info["provider"]
    agent_session_id = await store.get_binding(session_id, provider)
    if agent_session_id is None:
        return web.json_response(
            {"error": {"code": "not_found", "message": "binding 不存在"}}, status=404
        )
    return web.json_response({"agent_session_id": agent_session_id})


async def put_binding(request: web.Request) -> web.Response:
    """PUT binding：body {"agent_session_id": …} → 204；缺字段 400。"""
    try:
        payload = await request.json()
    except Exception:
        return web.json_response(
            {"error": {"code": "bad_request", "message": "请求体不是合法 JSON"}}, status=400
        )
    agent_session_id = payload.get("agent_session_id") if isinstance(payload, dict) else None
    if not isinstance(agent_session_id, str) or not agent_session_id:
        return web.json_response(
            {"error": {"code": "bad_request", "message": "缺少 agent_session_id"}}, status=400
        )
    store = request.app[KEY_STORE]
    await store.put_binding(
        request.match_info["session_id"],
        request.match_info["provider"],
        agent_session_id,
        now_ts(),
    )
    return web.Response(status=204)


async def get_slot_binding(request: web.Request) -> web.Response:
    """GET 槽位 binding：命中 200；查无 404；槽位名不合法 400。"""
    conversation = _validate_conversation(request)
    if conversation is None:
        return web.json_response(
            {"error": {"code": "bad_request", "message": "对话槽位名不合法"}}, status=400
        )
    store = request.app[KEY_STORE]
    agent_session_id = await store.get_binding(
        request.match_info["session_id"], request.match_info["provider"], conversation
    )
    if agent_session_id is None:
        return web.json_response(
            {"error": {"code": "not_found", "message": "binding 不存在"}}, status=404
        )
    return web.json_response({"agent_session_id": agent_session_id})


async def put_slot_binding(request: web.Request) -> web.Response:
    """PUT 槽位 binding：body {"agent_session_id": …} → 204；缺字段 / 槽位名不合法 400。"""
    conversation = _validate_conversation(request)
    if conversation is None:
        return web.json_response(
            {"error": {"code": "bad_request", "message": "对话槽位名不合法"}}, status=400
        )
    try:
        payload = await request.json()
    except Exception:
        return web.json_response(
            {"error": {"code": "bad_request", "message": "请求体不是合法 JSON"}}, status=400
        )
    agent_session_id = payload.get("agent_session_id") if isinstance(payload, dict) else None
    if not isinstance(agent_session_id, str) or not agent_session_id:
        return web.json_response(
            {"error": {"code": "bad_request", "message": "缺少 agent_session_id"}}, status=400
        )
    store = request.app[KEY_STORE]
    await store.put_binding(
        request.match_info["session_id"],
        request.match_info["provider"],
        agent_session_id,
        now_ts(),
        conversation=conversation,
    )
    return web.Response(status=204)


def register_routes(app: web.Application) -> None:
    """把 binding 路由挂到应用（既有无槽位路径冻结；槽位形态为 C2 增补）。"""
    app.router.add_get("/sessions/{session_id}/providers/{provider}/binding", get_binding)
    app.router.add_put("/sessions/{session_id}/providers/{provider}/binding", put_binding)
    app.router.add_get(
        "/sessions/{session_id}/providers/{provider}/conversations/{conversation}/binding",
        get_slot_binding,
    )
    app.router.add_put(
        "/sessions/{session_id}/providers/{provider}/conversations/{conversation}/binding",
        put_slot_binding,
    )
