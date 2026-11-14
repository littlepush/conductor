"""The binding HTTP endpoints (protocol §4, frozen paths, no /api prefix).

- GET  /sessions/{sid}/providers/{provider}/binding
    -> 200 {"agent_session_id": …} / 404 (not found);
- PUT  the same path, body {"agent_session_id": …} -> 204;
- The conversation slot form (design §4.7, C2):
  GET/PUT /sessions/{sid}/providers/{provider}/conversations/{conversation}/binding
  ——the binding key is extended to the (session_id, provider, conversation) triple;
  the conversation value follows the same naming rule as orchestration step names
  (^[a-z][a-z0-9_]{0,31}$), with main being the main slot;
- Auth: no user credential is required (protocol decision 12), protected by
  the double layer of the auth middleware (the D15 loopback origin + the D16
  turn token; 401 on failure).

Compatibility (the C2 rollback premise): the existing slot-less paths are
frozen, equivalent to the main slot main — the old baton (without
--conversation) only goes through the old paths, behavior byte-identical to
before the upgrade; the new baton also does not pass the slot parameter by
default and likewise only goes through the old paths.
"""

from __future__ import annotations

import re

from aiohttp import web

from podium.appkeys import KEY_STORE
from podium.ids import now_ts

# Conversation slot naming (design §4.7: the orchestration job slot = the step id; main is the main slot)
CONVERSATION_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def _validate_conversation(request: web.Request) -> str | None:
    """Take and validate the slot name in the path; None when invalid (the caller turns it into 400)."""
    conversation = request.match_info["conversation"]
    if not CONVERSATION_PATTERN.match(conversation):
        return None
    return conversation


async def get_binding(request: web.Request) -> web.Response:
    """GET binding: 200 on a hit; 404 when not found."""
    store = request.app[KEY_STORE]
    session_id = request.match_info["session_id"]
    provider = request.match_info["provider"]
    agent_session_id = await store.get_binding(session_id, provider)
    if agent_session_id is None:
        return web.json_response(
            {"error": {"code": "not_found", "message": "binding not found"}}, status=404
        )
    return web.json_response({"agent_session_id": agent_session_id})


async def put_binding(request: web.Request) -> web.Response:
    """PUT binding: body {"agent_session_id": …} -> 204; 400 on a missing field."""
    try:
        payload = await request.json()
    except Exception:
        return web.json_response(
            {"error": {"code": "bad_request", "message": "request body is not valid JSON"}},
            status=400,
        )
    agent_session_id = payload.get("agent_session_id") if isinstance(payload, dict) else None
    if not isinstance(agent_session_id, str) or not agent_session_id:
        return web.json_response(
            {"error": {"code": "bad_request", "message": "missing agent_session_id"}}, status=400
        )
    store = request.app[KEY_STORE]
    await store.put_binding(
        request.match_info["session_id"],
        request.match_info["provider"],
        agent_session_id,
        now_ts(),
    )
    return web.Response(status=204)


async def get_slot_binding(request: web.Request) -> web.Response:
    """GET slot binding: 200 on a hit; 404 when not found; 400 on an invalid slot name."""
    conversation = _validate_conversation(request)
    if conversation is None:
        return web.json_response(
            {"error": {"code": "bad_request", "message": "invalid conversation slot name"}},
            status=400,
        )
    store = request.app[KEY_STORE]
    agent_session_id = await store.get_binding(
        request.match_info["session_id"], request.match_info["provider"], conversation
    )
    if agent_session_id is None:
        return web.json_response(
            {"error": {"code": "not_found", "message": "binding not found"}}, status=404
        )
    return web.json_response({"agent_session_id": agent_session_id})


async def put_slot_binding(request: web.Request) -> web.Response:
    """PUT slot binding: body {"agent_session_id": …} -> 204; 400 on a missing field / an invalid slot name."""
    conversation = _validate_conversation(request)
    if conversation is None:
        return web.json_response(
            {"error": {"code": "bad_request", "message": "invalid conversation slot name"}},
            status=400,
        )
    try:
        payload = await request.json()
    except Exception:
        return web.json_response(
            {"error": {"code": "bad_request", "message": "request body is not valid JSON"}},
            status=400,
        )
    agent_session_id = payload.get("agent_session_id") if isinstance(payload, dict) else None
    if not isinstance(agent_session_id, str) or not agent_session_id:
        return web.json_response(
            {"error": {"code": "bad_request", "message": "missing agent_session_id"}}, status=400
        )
    store = request.app[KEY_STORE]
    await store.put_binding(
        request.match_info["session_id"],
        request.match_info["provider"],
        agent_session_id,
        now_ts(),
        conversation=conversation,
    )
    return web.Response(status=204)


def register_routes(app: web.Application) -> None:
    """Mount the binding routes on the application (the existing slot-less paths are frozen; the slot form is the C2 addition)."""
    app.router.add_get("/sessions/{session_id}/providers/{provider}/binding", get_binding)
    app.router.add_put("/sessions/{session_id}/providers/{provider}/binding", put_binding)
    app.router.add_get(
        "/sessions/{session_id}/providers/{provider}/conversations/{conversation}/binding",
        get_slot_binding,
    )
    app.router.add_put(
        "/sessions/{session_id}/providers/{provider}/conversations/{conversation}/binding",
        put_slot_binding,
    )
