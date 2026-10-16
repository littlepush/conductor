"""binding HTTP 端点（协议 §4，冻结路径，无 /api 前缀）。

- GET  /sessions/{sid}/providers/{provider}/binding
    → 200 {"agent_session_id": …} / 404（查无）；
- PUT  同路径，body {"agent_session_id": …} → 204；
- 鉴权：不要求用户凭证（协议决策 12），受 auth 中间件双层防护
  （D15 回环来源 + D16 turn 令牌，失败 401）。
"""

from __future__ import annotations

from aiohttp import web

from podium.appkeys import KEY_STORE
from podium.ids import now_ts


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


def register_routes(app: web.Application) -> None:
    """把 binding 路由挂到应用（路径冻结，baton 侧已按此实现并冻结）。"""
    app.router.add_get("/sessions/{session_id}/providers/{provider}/binding", get_binding)
    app.router.add_put("/sessions/{session_id}/providers/{provider}/binding", put_binding)
