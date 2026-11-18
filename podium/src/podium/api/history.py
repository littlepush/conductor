"""The history endpoints (design doc §5.2 api/history.py / §7.2 / §8.3).

The exit of the normalized history: turn messages, the full session messages
(in order across turns), and raw events (?after_seq=&limit= sequential paging).
Everything is nested under the session -> turn hierarchy; a turn_id ownership
mismatch -> 404. Tool calls have no separate endpoint (2026-11-03 user
decision: the event is the atomic record, and tool calls are fully rebuilt by
the client replaying tool_call events — the old aggregate endpoint and the
tool_calls table with it were removed).
"""

from __future__ import annotations

import json

from aiohttp import web

from podium.api.errors import bad_request, not_found, parse_paging
from podium.api.ownership import owned_turn
from podium.appkeys import KEY_STORE
from podium.serializers import message_to_api


async def get_turn_messages(request: web.Request) -> web.Response:
    """GET .../messages: the turn history (normalized messages; ended_at null means unclosed; paginated)."""
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    if await owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn not found or does not belong to this session: {turn_id}")
    limit, offset = parse_paging(request)
    rows, total = await store.list_messages_by_turn(turn_id, limit, offset)
    return web.json_response({"items": [message_to_api(row) for row in rows], "total": total})


async def get_session_messages(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/messages: the full session history (ordered by message id across turns; paginated)."""
    session_id = request.match_info["session_id"]
    store = request.app[KEY_STORE]
    if not await store.session_exists(session_id):
        return not_found(f"session not found: {session_id}")
    limit, offset = parse_paging(request)
    rows, total = await store.list_messages_by_session(session_id, limit, offset)
    return web.json_response({"items": [message_to_api(row) for row in rows], "total": total})


async def get_turn_events(request: web.Request) -> web.Response:
    """GET .../events: the raw events of the turn (?after_seq=&limit= sequential paging).

    The item carries job_id / step_id (session -> turn -> step -> event_list
    nesting; step_id=NULL means a turn-level event, e.g. podium-generated
    user_input / final_response).

    原始原子记录的顺序翻页：排障与进行中 turn 的补洞重放用。终态 turn 的记录
    装载走 snapshot 端点（2026-11-04 用户反馈：终态记录应是独立接口，不在
    events 翻页上叠 exclude / fold 过滤参数）。
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    if await owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn not found or does not belong to this session: {turn_id}")
    limit, _offset = parse_paging(request)
    try:
        after_seq = int(request.query.get("after_seq", "0"))
    except ValueError:
        return bad_request("after_seq must be an integer")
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
                    "job_id": row["job_id"],
                    "step_id": row["step_id"],
                    "payload": json.loads(row["payload_json"]),
                }
                for row in rows
            ]
        }
    )


async def get_recent_message_chunks(request: web.Request) -> web.Response:
    """GET .../chunks: return the newest chunks and all stored message identities."""
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    if await owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn not found or does not belong to this session: {turn_id}")
    limit, _offset = parse_paging(request)
    rows = await store.list_recent_message_chunks(turn_id, limit=min(limit, 512))
    identities = await store.list_message_chunk_identities(turn_id)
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
                    "job_id": row["job_id"],
                    "step_id": row["step_id"],
                    "payload": json.loads(row["payload_json"]),
                }
                for row in rows
            ],
            "identities": [
                {
                    "message_id": row["message_id"],
                    "role": row["role"],
                    "subagent": row["subagent"],
                    "job_id": row["job_id"],
                }
                for row in identities
            ],
        }
    )


async def get_turn_snapshot(request: web.Request) -> web.Response:
    """GET .../snapshot: the terminal-turn record snapshot (structured final state, one response).

    终态 turn 的记录接口（2026-11-04 用户反馈：终态不需要逐补丁重放，也不该
    在 events 翻页上叠过滤参数——最终状态服务端直接给出，一次返回）：

    - tool_calls：每个工具调用一条最终快照（快照为全量替换语义，取最后一个
      补丁的完整数据，含 raw / content），首末补丁的 ts 合成进 started_at /
      ended_at（真实上报缺这两项），并带 job_id / step_id / subagent 归属；
    - usage：上下文 token 采样（used 相同的连续双发已合并，保留每段末条）；
    - human_requests：人工请求记录 + ts / subagent。

    正文在 messages 端点（聚合落库）、STEP 头在 jobs 端点——两者本就是聚合
    接口，快照不重复携带。进行中的 turn 也能取（返回当前累积状态），但 S2
    客户端只对终态 turn 用它；实时流与断线补洞走 events / WS 事件帧。
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    if await owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn not found or does not belong to this session: {turn_id}")
    rows = await store.turn_snapshot_rows(turn_id)
    return web.json_response(_snapshot_from_rows(rows))


def _snapshot_from_rows(rows: list[dict]) -> dict:
    """折叠事件行 → 快照结构（纯函数便于测试）：只投影 tool_call / usage /
    human_request 三类（其余事件或未被时间线消费，或已由聚合端点承载）。"""
    tool_calls: list[dict] = []
    usage: list[dict] = []
    human_requests: list[dict] = []
    for row in rows:
        try:
            payload = json.loads(row["payload_json"])
        except (TypeError, ValueError):
            continue
        data = payload.get("data")
        if not isinstance(data, dict):
            continue
        event = row["event"]
        if event == "tool_call" and data.get("tool_call_id"):
            item = dict(data)
            item["job_id"] = row["job_id"]
            item["step_id"] = row["step_id"]
            item["subagent"] = payload.get("subagent")
            tool_calls.append(item)
        elif event == "usage" and isinstance(data.get("used"), (int, float)):
            usage.append(
                {
                    "ts": row["ts"],
                    "used": data["used"],
                    "size": data.get("size"),
                    "cost": data.get("cost"),
                }
            )
        elif event == "human_request" and data.get("request_id"):
            item = dict(data)
            item["ts"] = row["ts"]
            item["subagent"] = payload.get("subagent")
            item["job_id"] = row["job_id"]
            human_requests.append(item)
    return {"tool_calls": tool_calls, "usage": usage, "human_requests": human_requests}
