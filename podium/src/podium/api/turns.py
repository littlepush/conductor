"""turn 接口（设计文档 §8.3，嵌套于 session → turn 层级，评审决策 8-9）。

- POST /api/sessions/{sid}/turns：追加 turn（缺省回退且缺省值固定不刷新，D6）；
- GET /api/sessions/{sid}/turns：会话的 turn 列表（子资源读取，分页倒序）；
- GET /api/sessions/{sid}/turns/{tid}：turn 详情（归属校验，不符 → 404）；
- POST /api/sessions/{sid}/turns/{tid}/cancel：取消（命令优先 / SIGTERM 兜底）；
- GET .../messages：turn 历史（归一化消息，S2 起 user prompt 可见）；
- GET .../tool_calls：工具调用（?include=raw 开关）；
- GET .../events：原始事件（?after_seq=&limit= 顺序翻页）。
"""

from __future__ import annotations

import json

from aiohttp import web

from podium.api.errors import bad_request, error_response, not_found, parse_json_body, parse_paging
from podium.api.serializers import (
    extract_turn_params,
    message_to_api,
    resolve_workdir,
    tool_call_to_api,
    turn_to_api,
)
from podium.appkeys import KEY_STORE, KEY_TURN_MANAGER
from podium.turn_manager import InvalidPromptBlock, SessionBusy, SessionNotFound


async def _owned_turn(store, session_id: str, turn_id: str) -> dict | None:
    """归属校验：turn 存在且属于该会话（路径即归属断言，不符 → None → 404）。"""
    row = await store.get_turn(turn_id)
    if row is None or row["session_id"] != session_id:
        return None
    return row


async def append_turn(request: web.Request) -> web.Response:
    """POST /api/sessions/{sid}/turns：追加 turn（404 / 409 / 缺省回退）。"""
    session_id = request.match_info["session_id"]
    body = await parse_json_body(request)
    if body is None:
        return bad_request("请求体不是合法 JSON 对象")
    params, err = extract_turn_params(body, require_all=False)
    if err is not None:
        return err

    store = request.app[KEY_STORE]
    turn_manager = request.app[KEY_TURN_MANAGER]
    # 查无会话 → 404（优先于缺省解析；最终一致性仍由 publish 锁内校验兜底，D13）
    session = await store.get_session(session_id)
    if session is None:
        return not_found(f"session 不存在：{session_id}")
    # 缺省回退：provider / workdir 缺省取会话缺省值（显式传入仅覆盖本 turn，
    # 缺省值固定不刷新——D6，会话行创建后不再改写）
    provider = params["provider"] or session.get("default_provider")
    workdir, err = resolve_workdir(params["workdir"], session.get("default_workdir"))
    if err is not None:
        return err
    try:
        # publish_turn 锁内校验会话存在（SessionNotFound）——与 DELETE 互斥（D13）
        ctx = await turn_manager.publish_turn(
            session_id=session_id,
            provider=provider,
            workdir=workdir,
            prompt_blocks=params["blocks"],
            agent=params["agent"],
        )
    except InvalidPromptBlock as exc:
        return bad_request(str(exc))
    except SessionNotFound:
        return not_found(f"session 不存在：{session_id}")
    except SessionBusy as exc:
        return error_response(409, "session_busy", str(exc))
    return web.json_response({"turn_id": ctx.turn_id, "status": "pending"}, status=202)


async def list_turns(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns：会话的 turn 列表（分页，创建时间倒序）。"""
    session_id = request.match_info["session_id"]
    store = request.app[KEY_STORE]
    if not await store.session_exists(session_id):
        return not_found(f"session 不存在：{session_id}")
    limit, offset = parse_paging(request)
    rows, total = await store.list_turns(session_id, limit, offset)
    return web.json_response({"items": [turn_to_api(row) for row in rows], "total": total})


async def get_turn(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns/{tid}：turn 详情（归属校验）。"""
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    row = await _owned_turn(request.app[KEY_STORE], session_id, turn_id)
    if row is None:
        return not_found(f"turn 不存在或不属于该会话：{turn_id}")
    return web.json_response(turn_to_api(row))


async def cancel_turn(request: web.Request) -> web.Response:
    """POST /api/sessions/{sid}/turns/{tid}/cancel：取消在途 turn（§6.5）。

    命令优先（活动连接），无连接 SIGTERM 兜底；终态 → 409 turn_not_cancellable。
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    turn_manager = request.app[KEY_TURN_MANAGER]
    row = await _owned_turn(store, session_id, turn_id)
    if row is None:
        return not_found(f"turn 不存在或不属于该会话：{turn_id}")
    ctx = turn_manager.active_turn_by_id(turn_id)
    if ctx is None:
        return error_response(
            409,
            "turn_not_cancellable",
            f"turn 已是终态（{row['status']}），不可取消",
        )
    via = await turn_manager.cancel(ctx)
    return web.json_response({"turn_id": turn_id, "cancel_via": via}, status=202)


async def get_turn_messages(request: web.Request) -> web.Response:
    """GET .../messages：turn 历史（归一化消息；ended_at 为 null 表示未闭合）。"""
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    if await _owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn 不存在或不属于该会话：{turn_id}")
    rows = await store.list_messages_by_turn(turn_id)
    return web.json_response({"items": [message_to_api(row) for row in rows]})


async def get_turn_tool_calls(request: web.Request) -> web.Response:
    """GET .../tool_calls：turn 的工具调用（?include=raw 才含 raw 字段）。"""
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    if await _owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn 不存在或不属于该会话：{turn_id}")
    include_raw = request.query.get("include") == "raw"
    rows = await store.list_tool_calls(turn_id)
    return web.json_response(
        {"items": [tool_call_to_api(row, include_raw=include_raw) for row in rows]}
    )


async def get_turn_events(request: web.Request) -> web.Response:
    """GET .../events：turn 的原始事件（?after_seq=&limit= 顺序翻页）。"""
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    if await _owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn 不存在或不属于该会话：{turn_id}")
    limit, _offset = parse_paging(request)
    try:
        after_seq = int(request.query.get("after_seq", "0"))
    except ValueError:
        return bad_request("after_seq 必须是整数")
    rows = await store.list_events(turn_id, after_seq=after_seq, limit=limit)
    return web.json_response(
        {
            "items": [
                {
                    "seq": row["seq"],
                    "event_id": row["event_id"],
                    "turn_id": row["turn_id"],
                    "session_id": row["session_id"],
                    "event": row["event"],
                    "ts": row["ts"],
                    "payload": json.loads(row["payload_json"]),
                }
                for row in rows
            ]
        }
    )


async def get_session_messages(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/messages：会话全量历史（跨 turn 按消息 id 排序）。"""
    session_id = request.match_info["session_id"]
    store = request.app[KEY_STORE]
    if not await store.session_exists(session_id):
        return not_found(f"session 不存在：{session_id}")
    rows = await store.list_messages_by_session(session_id)
    return web.json_response({"items": [message_to_api(row) for row in rows]})


def register_routes(app: web.Application) -> None:
    """挂 turn 路由（/api/turns 路径不存在——一切经 session 层级导航）。"""
    app.router.add_post("/api/sessions/{session_id}/turns", append_turn)
    app.router.add_get("/api/sessions/{session_id}/turns", list_turns)
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}", get_turn)
    app.router.add_post("/api/sessions/{session_id}/turns/{turn_id}/cancel", cancel_turn)
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}/messages", get_turn_messages)
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}/tool_calls", get_turn_tool_calls)
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}/events", get_turn_events)
    app.router.add_get("/api/sessions/{session_id}/messages", get_session_messages)
