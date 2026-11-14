"""The queue endpoints (design doc §4.9, nested under the session -> queue hierarchy).

- GET /api/sessions/{sid}/queue: the queue query (FIFO, head first, returned in
  full, no pagination — a local single-user premise keeps the queue length
  naturally bounded by the input rate);
- POST /api/sessions/{sid}/queue/{queue_id}/run: run now (publish directly when
  idle; preempt when busy — cancel the current turn, and the selected item is
  dequeued first after that turn reaches a terminal state);
- DELETE /api/sessions/{sid}/queue/{queue_id}: withdraw (204; already dequeued /
  not found -> 404; nothing is left in the history).

There is no endpoint for editing a queued task — the agreed frontend pattern is
"withdraw -> refill the input box -> edit -> publish again" (the item of the
GET list carries the full prompt blocks, which is the user's original input).
"""

from __future__ import annotations

from aiohttp import web

from podium.api.errors import error_response, not_found
from podium.appkeys import KEY_QUEUE_MANAGER, KEY_STORE
from podium.serializers import queued_task_to_api
from podium.turn_manager import ServerShuttingDown


async def list_queue(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/queue: the queue query (FIFO order, in full, no pagination).

    The item carries the full prompt blocks (the data source for the frontend
    refilling the input box) and preferred (whether this item is selected by
    run now — the QueueManager memory state is merged in here).
    """
    session_id = request.match_info["session_id"]
    store = request.app[KEY_STORE]
    queue_manager = request.app[KEY_QUEUE_MANAGER]
    if not await store.session_exists(session_id):
        return not_found(f"session not found: {session_id}")
    rows = await store.list_queued_tasks(session_id)
    preferred = queue_manager.preferred_next(session_id)
    items = []
    for row in rows:
        item = queued_task_to_api(row)
        item["preferred"] = row["queue_id"] == preferred
        items.append(item)
    return web.json_response({"items": items, "total": len(items)})


async def run_queued(request: web.Request) -> web.Response:
    """POST /api/sessions/{sid}/queue/{queue_id}/run: run now (§4.5 preempt semantics).

    Three response shapes (all 202):
    - published directly when idle: {"queue_id", "turn_id", "status": "pending"};
    - preempting when busy: {"queue_id", "status": "preempting", "preempting_turn_id"}
      (the queued row stays until it is actually dequeued and can still be
      withdrawn meanwhile; consecutive run calls make the latest one preferred);
    - the idle publish failed (the turn already closed as dequeue_failed):
      {"queue_id", "turn_id", "status": "failed"} — the failure is reported
      faithfully and the client shows the reason from the turn detail, instead
      of passing it through as pending.
    A queued row not found or not belonging to the session -> 404 not_found.
    """
    session_id = request.match_info["session_id"]
    queue_id = request.match_info["queue_id"]
    queue_manager = request.app[KEY_QUEUE_MANAGER]
    try:
        result = await queue_manager.run_now(session_id, queue_id)
    except ServerShuttingDown as exc:
        # The shutdown marker is set: the idle branch (delete row + publish) must not run
        return error_response(503, "server_shutting_down", str(exc))
    if result["status"] == "not_found":
        return not_found(f"queued task not found or already dequeued: {queue_id}")
    body: dict = {"queue_id": result.get("queue_id", queue_id), "status": result["status"]}
    if "turn_id" in result:
        body["turn_id"] = result["turn_id"]
    if "preempting_turn_id" in result:
        body["preempting_turn_id"] = result["preempting_turn_id"]
    return web.json_response(body, status=202)


async def withdraw_queued(request: web.Request) -> web.Response:
    """DELETE /api/sessions/{sid}/queue/{queue_id}: withdraw -> 204; already dequeued / not found -> 404.

    A queued row never produced a turn / message, so nothing is left in the
    history after a withdraw — backing the frontend edit pattern of "withdraw
    -> refill -> edit -> republish".
    """
    session_id = request.match_info["session_id"]
    queue_id = request.match_info["queue_id"]
    queue_manager = request.app[KEY_QUEUE_MANAGER]
    if not await queue_manager.withdraw(session_id, queue_id):
        return not_found(f"queued task not found or already dequeued: {queue_id}")
    return web.Response(status=204)


def register_routes(app: web.Application) -> None:
    """Mount the queue routes (the /api/sessions/{sid}/queue hierarchy)."""
    app.router.add_get("/api/sessions/{session_id}/queue", list_queue)
    app.router.add_post("/api/sessions/{session_id}/queue/{queue_id}/run", run_queued)
    app.router.add_delete("/api/sessions/{session_id}/queue/{queue_id}", withdraw_queued)
