"""The provider metadata endpoints (design doc §8.3 providers three endpoints / §6.6 collection and caching).

- GET /api/providers: the provider list (lightweight, summarized from cache snapshots, no collection triggered);
- GET /api/providers/metadata: the full capability collection (?workdir=&refresh=);
- GET /api/providers/{name}/metadata: the single provider capability collection (404 when no entry).

The optional ?workdir= is validation-only (GitLab Issue #47): the catalogs do
not depend on a workdir, so a given workdir must exist (400 bad_request
otherwise) but never changes what is collected nor the cache key — one global
result is shared by everyone. A per-workdir skills / commands differentiation
is left for a future dedicated parameter.

The X-Podium-Cache response header: hit / miss (§6.6 timing); a collection
failure answers 502 (metadata_failed / metadata_timeout /
metadata_unavailable, §8.1).
"""

from __future__ import annotations

import os

from aiohttp import web

from podium.api.errors import error_response, not_found
from podium.appkeys import KEY_METADATA, KEY_STORE
from podium.metadata_service import MetadataCollectError


def _validated_workdir(request: web.Request) -> web.Response | None:
    """Parse ?workdir= (existence check only, GitLab Issue #47).

    Returns None when absent or valid; returns a 400 bad_request response when
    given but not an existing directory (~ expanded, relative paths resolved
    against the process working directory — the same normalization as session
    creation). The workdir never reaches the spawn nor the cache key.
    """
    workdir = request.query.get("workdir") or None
    if workdir is None:
        return None
    resolved = os.path.abspath(os.path.expanduser(workdir))
    if not os.path.isdir(resolved):
        return error_response(400, "bad_request", f"workdir 不存在或不是目录：{workdir}")
    return None


def _query_param_refresh(request: web.Request) -> bool:
    """Parse ?refresh= (takes true / 1)."""
    return request.query.get("refresh", "").lower() in ("true", "1")


async def list_providers(request: web.Request) -> web.Response:
    """GET /api/providers: the list (lightweight, no collection triggered; an empty list when nothing is cached)."""
    store = request.app[KEY_STORE]
    items = await store.list_provider_summaries()
    return web.json_response({"items": items})


async def collect_all_metadata(request: web.Request) -> web.Response:
    """GET /api/providers/metadata: the full capability collection (the envelope returned as-is)."""
    invalid = _validated_workdir(request)  # existence check only, never reaches the spawn
    if invalid is not None:
        return invalid
    service = request.app[KEY_METADATA]
    try:
        result = await service.collect(refresh=_query_param_refresh(request))
    except MetadataCollectError as exc:
        return error_response(502, exc.code, exc.message)
    return web.json_response(result.envelope, headers={"X-Podium-Cache": result.cache_status})


async def collect_provider_metadata(request: web.Request) -> web.Response:
    """GET /api/providers/{name}/metadata: the single provider collection (take that entry; 404 when no entry)."""
    name = request.match_info["name"]
    invalid = _validated_workdir(request)  # existence check only, never reaches the spawn
    if invalid is not None:
        return invalid
    service = request.app[KEY_METADATA]
    try:
        result = await service.collect(provider=name, refresh=_query_param_refresh(request))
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
