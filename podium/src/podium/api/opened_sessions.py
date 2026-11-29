"""The opened-session list endpoints (2026-11-04 user decision: the sidebar "opened" list follows the server).

The Web UI sidebar lists the sessions the user has opened; the list used to
live in the browser localStorage, so every computer / browser had its own copy
and switching computers meant re-finding the working sessions. It now lives in
the opened_sessions table of this podium (schema v11): any browser connecting
to this server reads and writes the same list.

Endpoints (api.md §4.6):

- GET /api/opened-sessions — the full list (no pagination), descending by
  opened_at (newest first);
- POST /api/opened-sessions — register {"session_id": ...} as opened; the
  first open wins the position (re-registering keeps the original opened_at,
  INSERT OR IGNORE); unknown session -> 404;
- DELETE /api/opened-sessions/{sid} — remove from the list (the session
  itself stays; the sidebar × semantics); not opened -> 404.

Session deletion cleans the registration together (delete_session_cascade).
"""

from __future__ import annotations

from aiohttp import web

from podium.api.errors import bad_request, not_found, parse_json_body
from podium.api.serializers import session_to_api
from podium.appkeys import KEY_BUS, KEY_STORE
from podium.ids import now_ts


async def get_opened_sessions(request: web.Request) -> web.Response:
    """GET /api/opened-sessions: the full list, descending by opened_at (newest first)."""
    store = request.app[KEY_STORE]
    items = await store.list_opened_sessions()
    if request.query.get("include") == "session" and items:
        rows, _ = await store.list_sessions(len(items), 0, opened_only=True)
        sessions = {
            row["session_id"]: session_to_api(
                row,
                active_turn=active,
                last_turn_status=last_turn_status,
                last_turn_created_at=last_turn_created_at,
                waiting_human=waiting_human,
                first_template_name=first_template_name,
            )
            for row, active, last_turn_status, last_turn_created_at, waiting_human, first_template_name in rows
        }
        items = [
            {**item, "session": sessions[item["session_id"]]}
            for item in items
            if item["session_id"] in sessions
        ]
    return web.json_response({"items": items, "total": len(items)})


async def post_opened_session(request: web.Request) -> web.Response:
    """POST /api/opened-sessions: register a session as opened ({"session_id": ...})."""
    body = await parse_json_body(request)
    if body is None:
        return bad_request("request body must be a JSON object")
    session_id = body.get("session_id")
    if not isinstance(session_id, str) or not session_id.strip():
        return bad_request("session_id is required and must be a non-empty string")
    session_id = session_id.strip()
    store = request.app[KEY_STORE]
    registered, inserted = await store.register_opened_session(session_id, now_ts())
    if not registered:
        return not_found(f"session not found: {session_id}")
    items = {item["session_id"]: item["opened_at"] for item in await store.list_opened_sessions()}
    opened_at = items[session_id]

    if inserted:
        request.app[KEY_BUS].publish_server(
            frame={
                "frame": "opened_sessions_changed",
                "action": "registered",
                "session_id": session_id,
                "opened_at": opened_at,
            }
        )
    return web.json_response({"session_id": session_id, "opened_at": opened_at})


async def delete_opened_session(request: web.Request) -> web.Response:
    """DELETE /api/opened-sessions/{sid}: remove from the opened list (the session itself stays)."""
    session_id = request.match_info["sid"]
    store = request.app[KEY_STORE]
    removed = await store.remove_opened_session(session_id)
    if not removed:
        return not_found(f"session is not in the opened list: {session_id}")

    request.app[KEY_BUS].publish_server(
        frame={"frame": "opened_sessions_changed", "action": "removed", "session_id": session_id}
    )
    return web.Response(status=204)


def register_routes(app: web.Application) -> None:
    """Mount the opened-session list routes (GET / POST /api/opened-sessions, DELETE /api/opened-sessions/{sid})."""
    app.router.add_get("/api/opened-sessions", get_opened_sessions)
    app.router.add_post("/api/opened-sessions", post_opened_session)
    app.router.add_delete("/api/opened-sessions/{sid}", delete_opened_session)
