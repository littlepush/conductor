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
from podium.appkeys import KEY_STORE
from podium.serializers import message_to_api


async def _owned_turn(store, session_id: str, turn_id: str) -> dict | None:
    """The ownership check: the turn exists and belongs to the session (the path is the ownership assertion; a mismatch -> None -> 404)."""
    row = await store.get_turn(turn_id)
    if row is None or row["session_id"] != session_id:
        return None
    return row


async def get_turn_messages(request: web.Request) -> web.Response:
    """GET .../messages: the turn history (normalized messages; ended_at null means unclosed; paginated)."""
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    if await _owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn 不存在或不属于该会话：{turn_id}")
    limit, offset = parse_paging(request)
    rows, total = await store.list_messages_by_turn(turn_id, limit, offset)
    return web.json_response({"items": [message_to_api(row) for row in rows], "total": total})


async def get_session_messages(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/messages: the full session history (ordered by message id across turns; paginated)."""
    session_id = request.match_info["session_id"]
    store = request.app[KEY_STORE]
    if not await store.session_exists(session_id):
        return not_found(f"session 不存在：{session_id}")
    limit, offset = parse_paging(request)
    rows, total = await store.list_messages_by_session(session_id, limit, offset)
    return web.json_response({"items": [message_to_api(row) for row in rows], "total": total})


async def get_turn_events(request: web.Request) -> web.Response:
    """GET .../events: the raw events of the turn (?after_seq=&limit=&exclude=&fold= sequential paging).

    The item carries job_id / step_id (session -> turn -> step -> event_list
    nesting; step_id=NULL means a turn-level event, e.g. podium-generated
    user_input / final_response).

    exclude: comma-separated event names to omit from the paging (e.g.
    exclude=message_chunk). The S2 client passes it when loading a closed
    turn: the aggregated messages already carry the final text, so replaying
    the raw chunk events is pure load-time waste. Exclusion creates gaps in
    the seq sequence by design; the after_seq cursor advances by the max seq
    of each returned page and stays consistent as long as the caller keeps
    the same exclusion.

    fold=1: terminal-turn folded paging (2026-11-04 user feedback: a closed
    turn does not need patch-by-patch replay — the final state is known
    server-side). tool_call is folded to one event per tool_call_id (the last
    patch, which carries the full snapshot; first/last patch timestamps are
    synthesized into payload.data.started_at / ended_at when missing), usage
    samples with an unchanged used value collapse to the last of each run,
    everything else passes through. Folding is applied to the whole turn
    before paging, so the cursor semantics stay the same as unfolded. The S2
    client sends fold=1 together with exclude=message_chunk for terminal
    turns; in-flight turns keep the full replay (streaming text only lives
    in chunk events).
    """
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
    raw_exclude = request.query.get("exclude", "")
    exclude = [name.strip() for name in raw_exclude.split(",") if name.strip()]
    if len(exclude) > 16 or any(len(name) > 64 for name in exclude):
        return bad_request("exclude 事件名列表非法（最多 16 个，单个最长 64 字符）")
    fold = request.query.get("fold", "") in ("1", "true")
    if fold:
        rows = await store.list_events_folded(
            turn_id, after_seq=after_seq, limit=limit, exclude=exclude
        )
    else:
        rows = await store.list_events(turn_id, after_seq=after_seq, limit=limit, exclude=exclude)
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
