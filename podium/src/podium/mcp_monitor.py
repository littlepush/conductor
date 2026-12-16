"""SSE monitor behind get_turn monitor:true (design doc §6).

One monitored call streams the initial turn status snapshot, every persisted
Baton message and message_chunk event as dedicated notifications, keep-alive
comments while idle, and the ordinary get_turn tool result once the turn
reaches a terminal status. Monitoring is read-only: a disconnect stops the
stream without touching the turn, and resuming is the caller's choice through
the after_seq cursor.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from typing import Any

from aiohttp import web

from podium.mcp_server import _complete_tool_result, _tool_error, _tool_success, _turn_detail
from podium.store import TERMINAL_STATUSES, Store

MCP_MONITOR_EVENT_BATCH_SIZE = 200
MCP_MONITOR_POLL_INTERVAL_SECONDS = 0.25
MCP_MONITOR_HEARTBEAT_SECONDS = 15

TURN_STATUS_METHOD = "notifications/podium/turn_status"
MESSAGE_METHOD = "notifications/podium/message"
MESSAGE_EVENT_NAMES = frozenset({"message", "message_chunk"})
KEEP_ALIVE_COMMENT = b": keep-alive\n\n"


class _ClientDisconnected(Exception):
    """Raised when writing to the monitoring response fails."""


def _sse_data(payload: dict[str, Any]) -> bytes:
    """Encode one JSON-RPC object as an `event: message` frame with one compact data line."""
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return f"event: message\ndata: {line}\n\n".encode()


def _message_params(row: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    """Map one stored message or message_chunk event to the notification params."""
    return {
        "session_id": row["session_id"],
        "turn_id": row["turn_id"],
        "seq": row["seq"],
        "event_id": row["event_id"],
        "ts": row["ts"],
        "job_id": row["job_id"],
        "step_id": row["step_id"],
        "subagent": payload.get("subagent"),
        "event": row["event"],
        "data": payload.get("data"),
    }


async def monitor_turn(
    store: Store,
    request: web.Request,
    *,
    request_id: str | int,
    session_id: str,
    turn_id: str,
    after_seq: int,
    initial_detail: dict[str, Any],
) -> web.StreamResponse:
    """Stream one monitored get_turn call until the turn reaches a terminal status.

    The stream ends with the final tool result after a terminal status, with the
    ordinary 404 tool result when the turn is deleted, or silently when the
    client disconnects. It never modifies the turn.
    """
    response = web.StreamResponse(
        status=200,
        headers={
            "Content-Type": "text/event-stream; charset=utf-8",
            "Cache-Control": "no-cache, no-transform",
        },
    )
    try:
        await response.prepare(request)
    except OSError:
        # The client vanished before the stream opened; stop silently.
        return response
    last_write = time.monotonic()
    cursor = after_seq
    sent_detail = initial_detail

    async def write_chunk(chunk: bytes) -> None:
        nonlocal last_write
        try:
            await response.write(chunk)
        except OSError as exc:
            raise _ClientDisconnected from exc
        last_write = time.monotonic()

    def status_frame(detail: dict[str, Any]) -> bytes:
        return _sse_data(
            {
                "jsonrpc": "2.0",
                "method": TURN_STATUS_METHOD,
                "params": {
                    "session_id": session_id,
                    "turn_id": turn_id,
                    "after_seq": cursor,
                    "turn": detail,
                },
            }
        )

    def message_frame(row: dict[str, Any]) -> bytes:
        payload = json.loads(row["payload_json"])
        return _sse_data(
            {
                "jsonrpc": "2.0",
                "method": MESSAGE_METHOD,
                "params": _message_params(row, payload),
            }
        )

    async def send_message_rows(rows: list[dict[str, Any]]) -> None:
        nonlocal cursor
        for row in rows:
            cursor = row["seq"]
            if row["event"] in MESSAGE_EVENT_NAMES:
                await write_chunk(message_frame(row))

    async def send_scanned_events() -> None:
        while True:
            rows = await store.list_events(
                turn_id, after_seq=cursor, limit=MCP_MONITOR_EVENT_BATCH_SIZE
            )
            await send_message_rows(rows)
            if len(rows) < MCP_MONITOR_EVENT_BATCH_SIZE:
                return

    try:
        # One immediate comment so direct clients and proxies start receiving.
        await write_chunk(KEEP_ALIVE_COMMENT)
        await write_chunk(status_frame(sent_detail))
        while True:
            await send_scanned_events()
            row = await store.get_turn(turn_id)
            if row is None:
                result = _complete_tool_result(
                    _tool_error(
                        404,
                        "not_found",
                        f"turn not found or does not belong to this session: {turn_id}",
                    )
                )
                await write_chunk(_sse_data({"jsonrpc": "2.0", "id": request_id, "result": result}))
                break
            detail = await _turn_detail(store, row)
            if detail != sent_detail:
                await write_chunk(status_frame(detail))
                sent_detail = detail
            if detail["status"] in TERMINAL_STATUSES:
                # Confirm the cursor reaches an empty batch before closing, so
                # content stored while the terminal status was detected still
                # streams before the final frames.
                await send_scanned_events()
                # The final status is sent even when it equals the last snapshot.
                await write_chunk(status_frame(detail))
                result = _complete_tool_result(_tool_success(detail))
                await write_chunk(_sse_data({"jsonrpc": "2.0", "id": request_id, "result": result}))
                break
            if time.monotonic() - last_write >= MCP_MONITOR_HEARTBEAT_SECONDS:
                await write_chunk(KEEP_ALIVE_COMMENT)
            await asyncio.sleep(MCP_MONITOR_POLL_INTERVAL_SECONDS)
    except _ClientDisconnected:
        # A disconnect only stops the monitoring; the turn keeps running.
        return response
    except Exception:
        # An unexpected storage or serialization failure ends the stream with
        # the fixed internal error; the turn keeps running.
        try:
            await response.write(
                _sse_data(
                    {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "error": {"code": -32603, "message": "Turn monitoring failed"},
                    }
                )
            )
            await response.write_eof()
        except Exception:
            pass
        return response
    with contextlib.suppress(OSError):
        # A disconnect while finishing the stream only ends it silently.
        await response.write_eof()
    return response
