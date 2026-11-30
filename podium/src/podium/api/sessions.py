"""The session endpoints (design doc §8.3, the full nesting paradigm: the session is the aggregate root, review decisions 7-10).

- POST /api/sessions: create a session (must carry the first turn; no empty sessions) -> 202;
- GET /api/sessions: the list (paginated; every item carries the active_turn in-flight summary
  and the last_turn_status latest-turn reading);
- GET /api/sessions/{sid}: the detail (with active_turn);
- PATCH /api/sessions/{sid}: rename (only title is changed; updated_at is not refreshed);
- DELETE /api/sessions/{sid}: cascade hard delete (409 when in flight; "validate no in-flight -> delete" shares
  the same per-session lock with publishing, D13).
"""

from __future__ import annotations

from pathlib import Path

from aiohttp import web

from podium.api.errors import bad_request, error_response, not_found, parse_json_body, parse_paging
from podium.api.serializers import (
    session_to_api,
)
from podium.appkeys import KEY_BUS, KEY_CONFIG, KEY_STORE, KEY_TURN_MANAGER
from podium.publishing import PublishFailure, create_published_session
from podium.uploads import UploadStore

# The session title length cap (for the rename validation; the title derivation at creation remains the first 50 characters of the first prompt)
MAX_SESSION_TITLE_LENGTH = 100


async def create_session(request: web.Request) -> web.Response:
    """POST /api/sessions: create a session + the first turn (the defaults are derived from the first turn), starting at creation."""
    body = await parse_json_body(request)
    if body is None:
        return bad_request("request body is not a valid JSON object")
    try:
        result = await create_published_session(request.app, body)
    except PublishFailure as exc:
        return error_response(exc.status, exc.code, exc.message)
    return web.json_response(result, status=202)


async def list_sessions(request: web.Request) -> web.Response:
    """GET /api/sessions: the session list (paginated, in reverse insertion order; every item carries active_turn).

    ?q= is the server-side global search (title / session_id substring,
    case-insensitive for ASCII; whitespace-only = absent). It filters the
    whole table, not just the current page — the frontend history panel
    relies on this for searching beyond the handful of listed rows.
    """
    limit, offset = parse_paging(request)
    query = (request.query.get("q") or "").strip()
    store = request.app[KEY_STORE]
    rows, total = await store.list_sessions(limit, offset, query or None)
    items = [
        session_to_api(
            row,
            active_turn=active,
            last_turn_status=last_turn_status,
            last_turn_created_at=last_turn_created_at,
            waiting_human=waiting_human,
            first_template_name=first_template_name,
        )
        for row, active, last_turn_status, last_turn_created_at, waiting_human, first_template_name in rows
    ]
    return web.json_response({"items": items, "total": total})


async def get_session(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}: the session detail (with active_turn and queued_count)."""
    store = request.app[KEY_STORE]
    session_id = request.match_info["session_id"]
    row = await store.get_session(session_id)
    if row is None:
        return not_found(f"session not found: {session_id}")
    active = await store.get_active_turn(session_id)
    queued_count = await store.count_queued_tasks(session_id)
    last_turn_status = await store.get_last_turn_status(session_id)
    last_turn_created_at = await store.get_last_turn_created_at(session_id)
    waiting_human = bool(active) and await store.turn_is_waiting_human(active["turn_id"])
    first_template_name = await store.get_first_template_name(session_id)
    return web.json_response(
        session_to_api(
            row,
            active_turn=active,
            last_turn_status=last_turn_status,
            last_turn_created_at=last_turn_created_at,
            queued_count=queued_count,
            waiting_human=waiting_human,
            first_template_name=first_template_name,
        )
    )


async def rename_session(request: web.Request) -> web.Response:
    """PATCH /api/sessions/{sid}: rename (only title is changed; updated_at is not refreshed).

    The request body {"title": "new title"}; title is non-empty after stripping
    leading/trailing whitespace and ≤ 100 characters (400 bad_request); 404
    when the session does not exist. The response is 200, same shape as the
    session detail (including active_turn / last_turn_status /
    last_turn_created_at / queued_count). After the rename lands, the
    session_title frame is broadcast with source="user" (api.md §7) so other
    clients refresh the title in real time; an unchanged title sends no frame.
    A manual rename marks the session title_source='user':
    later agent-side title updates (the baton session_title event) no longer
    override it (see Store.apply_provider_title).
    """
    session_id = request.match_info["session_id"]
    body = await parse_json_body(request)
    if body is None:
        return bad_request("request body is not a valid JSON object")
    title = body.get("title")
    if not isinstance(title, str):
        return bad_request("title must be a string")
    title = title.strip()
    if not title:
        return bad_request("title cannot be empty after trimming whitespace")
    if len(title) > MAX_SESSION_TITLE_LENGTH:
        return bad_request(f"title must be at most {MAX_SESSION_TITLE_LENGTH} characters")
    store = request.app[KEY_STORE]

    old_row = await store.get_session(session_id)
    if not await store.rename_session(session_id, title):
        return not_found(f"session not found: {session_id}")
    row = await store.get_session(session_id)
    active = await store.get_active_turn(session_id)
    queued_count = await store.count_queued_tasks(session_id)
    last_turn_status = await store.get_last_turn_status(session_id)
    last_turn_created_at = await store.get_last_turn_created_at(session_id)
    waiting_human = bool(active) and await store.turn_is_waiting_human(active["turn_id"])
    first_template_name = await store.get_first_template_name(session_id)

    if old_row is not None and old_row["title"] != title:
        request.app[KEY_BUS].publish_server(
            frame={
                "frame": "session_title",
                "session_id": session_id,
                "title": title,
                "source": "user",
            }
        )
    return web.json_response(
        session_to_api(
            row,
            active_turn=active,
            last_turn_status=last_turn_status,
            last_turn_created_at=last_turn_created_at,
            queued_count=queued_count,
            waiting_human=waiting_human,
            first_template_name=first_template_name,
        )
    )


async def delete_session(request: web.Request) -> web.Response:
    """DELETE /api/sessions/{sid}: cascade hard delete (shares the lock with publishing, D13).

    With an in-flight turn -> 409 session_busy (cancel it before deleting); not found -> 404.
    After the cascade lands, the sessions_changed (deleted) frame is broadcast
    (api.md §7); when the session was in the opened list, the
    opened_sessions_changed (removed) frame goes out with it.
    """
    session_id = request.match_info["session_id"]
    store = request.app[KEY_STORE]
    turn_manager = request.app[KEY_TURN_MANAGER]
    # The whole "validate no in-flight -> cascade delete" section runs inside the publish lock (D13), strictly mutually exclusive with append / create
    async with turn_manager.session_lock(session_id):
        if not await store.session_exists(session_id):
            return not_found(f"session not found: {session_id}")
        active = await store.get_active_turn(session_id)
        if active is not None:
            return error_response(
                409,
                "session_busy",
                f"session has an active turn ({active['turn_id']}), cancel it before deleting",
            )

        opened_row = await store.get_opened_session(session_id)
        await store.delete_session_cascade(session_id)
        # The queued rows are gone with the cascade deletion; clear the preempt preferred mark of the session at the same time (a memory-state leftover)
        turn_manager.queue_manager.clear_preferred(session_id)
        # W11 cascade deletion: the session's upload directory (uploads/sessions/<sid>/) is removed together
        UploadStore(Path(request.app[KEY_CONFIG].home) / "uploads").remove_session_uploads(
            session_id
        )

    request.app[KEY_BUS].publish_server(
        frame={"frame": "sessions_changed", "action": "deleted", "session_id": session_id}
    )
    if opened_row is not None:
        request.app[KEY_BUS].publish_server(
            frame={
                "frame": "opened_sessions_changed",
                "action": "removed",
                "session_id": session_id,
            }
        )
    return web.Response(status=204)


def register_routes(app: web.Application) -> None:
    """Mount the session routes (/api/sessions)."""
    app.router.add_post("/api/sessions", create_session)
    app.router.add_get("/api/sessions", list_sessions)
    app.router.add_get("/api/sessions/{session_id}", get_session)
    app.router.add_patch("/api/sessions/{session_id}", rename_session)
    app.router.add_delete("/api/sessions/{session_id}", delete_session)
