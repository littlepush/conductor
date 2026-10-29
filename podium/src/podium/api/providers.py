"""The provider metadata endpoints (design doc §8.3 providers three endpoints / §6.6 collection and caching).

- GET /api/providers: the provider list (lightweight, summarized from cache snapshots, no collection triggered);
- GET /api/providers/metadata: the full capability collection (?workdir=&refresh=);
- GET /api/providers/{name}/metadata: the single provider capability collection (404 when no entry).

The X-Podium-Cache response header: hit / miss (§6.6 timing); a collection
failure answers 502 (metadata_failed / metadata_timeout /
metadata_unavailable, §8.1).
"""

from __future__ import annotations

from aiohttp import web

from podium.api.errors import error_response, not_found
from podium.appkeys import KEY_METADATA, KEY_STORE
from podium.metadata_service import MetadataCollectError


def _query_params(request: web.Request) -> tuple[str | None, bool]:
    """Parse ?workdir= and ?refresh= (refresh takes true / 1)."""
    workdir = request.query.get("workdir") or None
    refresh = request.query.get("refresh", "").lower() in ("true", "1")
    return workdir, refresh


async def list_providers(request: web.Request) -> web.Response:
    """GET /api/providers: the list (lightweight, no collection triggered; an empty list when nothing is cached)."""
    store = request.app[KEY_STORE]
    items = await store.list_provider_summaries()
    return web.json_response({"items": items})


async def collect_all_metadata(request: web.Request) -> web.Response:
    """GET /api/providers/metadata: the full capability collection (the envelope returned as-is)."""
    workdir, refresh = _query_params(request)
    service = request.app[KEY_METADATA]
    try:
        result = await service.collect(workdir=workdir, refresh=refresh)
    except MetadataCollectError as exc:
        return error_response(502, exc.code, exc.message)
    return web.json_response(result.envelope, headers={"X-Podium-Cache": result.cache_status})


async def collect_provider_metadata(request: web.Request) -> web.Response:
    """GET /api/providers/{name}/metadata: the single provider collection (take that entry; 404 when no entry)."""
    name = request.match_info["name"]
    workdir, refresh = _query_params(request)
    service = request.app[KEY_METADATA]
    try:
        result = await service.collect(provider=name, workdir=workdir, refresh=refresh)
    except MetadataCollectError as exc:
        return error_response(502, exc.code, exc.message)
    envelope = result.envelope
    if "providers" in envelope:
        # The collection path: envelope -> take the entry of that provider
        entries = [
            entry
            for entry in envelope.get("providers", [])
            if isinstance(entry, dict) and entry.get("provider") == name
        ]
        if not entries:
            return not_found(f"metadata 信封中无此 provider 条目：{name}")
        body = entries[0]
    else:
        # The cache hit path: the payload of the entry row is the entry itself
        body = envelope
    return web.json_response(body, headers={"X-Podium-Cache": result.cache_status})


def register_routes(app: web.Application) -> None:
    """Mount the providers routes (note: the literal /metadata route is registered before the {name} dynamic route)."""
    app.router.add_get("/api/providers", list_providers)
    app.router.add_get("/api/providers/metadata", collect_all_metadata)
    app.router.add_get("/api/providers/{name}/metadata", collect_provider_metadata)
