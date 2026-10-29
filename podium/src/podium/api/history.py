"""The history endpoints (design doc §5.2 api/history.py / §7.2 / §8.3).

The exit of the normalized history: turn messages, the full session messages
(in order across turns), tool calls (?include=raw switch), and raw events
(?after_seq=&limit= sequential paging). Everything is nested under the
session -> turn hierarchy; a turn_id ownership mismatch -> 404.
"""

from __future__ import annotations

import json

from aiohttp import web

from podium.api.errors import bad_request, not_found, parse_paging
from podium.appkeys import KEY_STORE
from podium.serializers import message_to_api, tool_call_to_api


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


async def get_turn_tool_calls(request: web.Request) -> web.Response:
    """GET .../tool_calls: the tool calls of the turn (the raw field only with ?include=raw, §8.1)."""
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
    """GET .../events: the raw events of the turn (?after_seq=&limit= sequential paging; for troubleshooting / integration)."""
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
