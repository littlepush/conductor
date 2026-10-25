"""会话接口（设计文档 §8.3，全嵌套范式：session 是聚合根，评审决策 7-10）。

- POST /api/sessions：创建会话（必须携带首个 turn，无空会话）→ 202；
- GET /api/sessions：列表（分页）；
- GET /api/sessions/{sid}：详情（含 active_turn）；
- DELETE /api/sessions/{sid}：级联硬删（在途 409；「校验无在途 → 删除」与
  发布共用同一把 per-session 锁，D13）。
"""

from __future__ import annotations

import json

from aiohttp import web

from podium.api.errors import bad_request, error_response, not_found, parse_json_body, parse_paging
from podium.api.serializers import (
    extract_turn_params,
    resolve_step_providers,
    resolve_workdir,
    session_to_api,
    title_from_blocks,
)
from podium.appkeys import KEY_STORE, KEY_TURN_MANAGER
from podium.ids import new_session_id, now_ts
from podium.turn_manager import InvalidPromptBlock, OrchestrationPublishError


async def create_session(request: web.Request) -> web.Response:
    """POST /api/sessions：创建会话 + 首个 turn（缺省值派生自首 turn），创建即启动。"""
    body = await parse_json_body(request)
    if body is None:
        return bad_request("请求体不是合法 JSON 对象")
    params, err = extract_turn_params(body, require_all=True)
    if err is not None:
        return err

    store = request.app[KEY_STORE]
    turn_manager = request.app[KEY_TURN_MANAGER]
    workdir, err = resolve_workdir(params["workdir"], None)
    if err is not None:
        return err
    blocks = params["blocks"]
    try:
        session_id = new_session_id()
        await store.insert_session(
            session_id=session_id,
            title=title_from_blocks(blocks),
            default_provider=params["provider"],
            default_workdir=workdir,
            created_at=now_ts(),
        )
        if params["conductor_template"]:
            # 编排发布（§4.5）：provider 可缺省（步骤回退会话缺省值）
            template_row = await store.get_template(params["conductor_template"])
            if template_row is None:
                return not_found(f"模板不存在：{params['conductor_template']}")
            template_body = json.loads(template_row["body_json"])
            missing = resolve_step_providers(template_body, params["provider"])
            if missing:
                return bad_request(f"以下步骤缺少 provider（会话也无缺省值）：{', '.join(missing)}")
            ctx = await turn_manager.publish_orchestrated_turn(
                session_id=session_id,
                workdir=workdir,
                prompt_blocks=blocks,
                template_row=template_row,
                default_provider=params["provider"],
            )
        else:
            ctx = await turn_manager.publish_turn(
                session_id=session_id,
                provider=params["provider"],
                workdir=workdir,
                prompt_blocks=blocks,
                agent=params["agent"],
                thought_level=params["thought_level"],
            )
    except (InvalidPromptBlock, OrchestrationPublishError) as exc:
        return bad_request(str(exc))
    return web.json_response(
        {"session_id": session_id, "turn_id": ctx.turn_id, "status": "pending"}, status=202
    )


async def list_sessions(request: web.Request) -> web.Response:
    """GET /api/sessions：会话列表（分页，插入倒序）。"""
    limit, offset = parse_paging(request)
    store = request.app[KEY_STORE]
    rows, total = await store.list_sessions(limit, offset)
    return web.json_response({"items": [session_to_api(row) for row in rows], "total": total})


async def get_session(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}：会话详情（含 active_turn 与 queued_count）。"""
    store = request.app[KEY_STORE]
    session_id = request.match_info["session_id"]
    row = await store.get_session(session_id)
    if row is None:
        return not_found(f"session 不存在：{session_id}")
    active = await store.get_active_turn(session_id)
    queued_count = await store.count_queued_tasks(session_id)
    return web.json_response(session_to_api(row, active_turn=active, queued_count=queued_count))


async def delete_session(request: web.Request) -> web.Response:
    """DELETE /api/sessions/{sid}：级联硬删（与发布共用锁，D13）。

    有在途 turn → 409 session_busy（先取消再删）；查无 → 404。
    """
    session_id = request.match_info["session_id"]
    store = request.app[KEY_STORE]
    turn_manager = request.app[KEY_TURN_MANAGER]
    # 「校验无在途 → 级联删除」整段在发布锁内（D13），与追加 / 创建严格互斥
    async with turn_manager.session_lock(session_id):
        if not await store.session_exists(session_id):
            return not_found(f"session 不存在：{session_id}")
        active = await store.get_active_turn(session_id)
        if active is not None:
            return error_response(
                409,
                "session_busy",
                f"session 有在途 turn（{active['turn_id']}），先取消再删除",
            )
        await store.delete_session_cascade(session_id)
        # 排队行已随级联删除消亡，一并清掉该会话的抢占优先标记（内存态残留）
        turn_manager.queue_manager.clear_preferred(session_id)
    return web.Response(status=204)


def register_routes(app: web.Application) -> None:
    """挂会话路由（/api/sessions）。"""
    app.router.add_post("/api/sessions", create_session)
    app.router.add_get("/api/sessions", list_sessions)
    app.router.add_get("/api/sessions/{session_id}", get_session)
    app.router.add_delete("/api/sessions/{session_id}", delete_session)
