"""The last-selected endpoints (2026-11-07 user decision: the new-session composer
selects come back pre-filled with the values chosen at the most recent session
creation).

The five selects (template / provider / agent / thought_level / model) used to
live only in the in-memory draft of the Web UI: the blank draft is cleared
entirely after the first successful send (Issue #48), so every new session
started with all five selects empty. The creation params of POST /api/sessions
are now recorded in the last_selected table of this podium (schema v15): any
browser connecting to this server reads the same memory.

Endpoints (api.md §4.7):

- GET /api/last-selected — the recorded params (provider / agent /
  thought_level / model / template + updated_at); never recorded -> all fields
  are null (200, not 404). There is no write endpoint in v1: recording is
  automatic on the successful path of POST /api/sessions.
"""

from __future__ import annotations

from typing import Any

from aiohttp import web

from podium.appkeys import KEY_STORE

# The five composer selects, in the payload shape stored in last_selected.payload_json.
_EMPTY: dict[str, Any] = {
    "provider": None,
    "agent": None,
    "thought_level": None,
    "model": None,
    "template": None,
    "updated_at": None,
}


async def get_last_selected(request: web.Request) -> web.Response:
    """GET /api/last-selected: the params of the most recent session creation (all null when never recorded)."""
    store = request.app[KEY_STORE]
    record = await store.get_last_selected()
    if record is None:
        return web.json_response(dict(_EMPTY))
    return web.json_response(record)


def register_routes(app: web.Application) -> None:
    """Mount the last-selected route (GET /api/last-selected)."""
    app.router.add_get("/api/last-selected", get_last_selected)
