"""Sync module."""

from __future__ import annotations

from aiohttp import web

from podium.api.errors import bad_request, parse_json_body
from podium.appkeys import KEY_PROVISIONING, KEY_STORE


async def trigger_sync(request: web.Request) -> web.Response:
    """Trigger sync."""
    body = await parse_json_body(request)
    providers = None
    if body is not None:
        providers = body.get("providers")
        if providers is not None:
            if (
                not isinstance(providers, list)
                or not providers
                or any(not isinstance(name, str) or not name for name in providers)
            ):
                return bad_request("providers must be a non-empty array of provider name strings")
            providers = list(dict.fromkeys(providers))
    service = request.app[KEY_PROVISIONING]
    run_id, status = service.schedule("manual", providers)
    return web.json_response({"run_id": run_id, "status": status}, status=202)


def _run_view(row: dict) -> dict:
    """Run view."""
    return {
        "id": row["id"],
        "trigger": row["trigger"],
        "status": row["status"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "result": row["result"],
    }


async def get_sync_status(request: web.Request) -> web.Response:
    """Get sync status."""
    store = request.app[KEY_STORE]
    service = request.app[KEY_PROVISIONING]
    try:
        limit = int(request.query.get("limit", "10"))
    except ValueError:
        limit = 10
    limit = max(1, min(limit, 100))
    history = [_run_view(row) for row in await store.list_sync_runs(limit)]
    running = service.running
    last_run = history[0] if history else None
    return web.json_response(
        {
            "running": running,
            "current_run_id": service.current_run_id,
            "last_run": last_run,
            "history": history,
        }
    )


def register_routes(app: web.Application) -> None:
    """Mount the sync routes (api.md §21)."""
    app.router.add_post("/api/sync", trigger_sync)
    app.router.add_get("/api/sync", get_sync_status)
