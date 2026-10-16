"""provider metadata 接口（设计文档 §8.3 providers 三接口 / §6.6 采集与缓存）。

- GET /api/providers：provider 清单（轻量，从缓存快照汇总，不触发采集）；
- GET /api/providers/metadata：全量能力采集（?workdir=&refresh=）；
- GET /api/providers/{name}/metadata：单 provider 能力采集（无条目 404）。

响应头 X-Podium-Cache: hit / miss（§6.6 时序）；采集失败 502
（metadata_failed / metadata_timeout / metadata_unavailable，§8.1）。
"""

from __future__ import annotations

from aiohttp import web

from podium.api.errors import error_response, not_found
from podium.appkeys import KEY_METADATA, KEY_STORE
from podium.metadata_service import MetadataCollectError


def _query_params(request: web.Request) -> tuple[str | None, bool]:
    """解析 ?workdir= 与 ?refresh=（refresh 取 true / 1）。"""
    workdir = request.query.get("workdir") or None
    refresh = request.query.get("refresh", "").lower() in ("true", "1")
    return workdir, refresh


async def list_providers(request: web.Request) -> web.Response:
    """GET /api/providers：清单（轻量，不触发采集；无缓存为空列表）。"""
    store = request.app[KEY_STORE]
    items = await store.list_provider_summaries()
    return web.json_response({"items": items})


async def collect_all_metadata(request: web.Request) -> web.Response:
    """GET /api/providers/metadata：全量能力采集（信封原样返回）。"""
    workdir, refresh = _query_params(request)
    service = request.app[KEY_METADATA]
    try:
        result = await service.collect(workdir=workdir, refresh=refresh)
    except MetadataCollectError as exc:
        return error_response(502, exc.code, exc.message)
    return web.json_response(result.envelope, headers={"X-Podium-Cache": result.cache_status})


async def collect_provider_metadata(request: web.Request) -> web.Response:
    """GET /api/providers/{name}/metadata：单 provider 采集（取该条目；无条目 404）。"""
    name = request.match_info["name"]
    workdir, refresh = _query_params(request)
    service = request.app[KEY_METADATA]
    try:
        result = await service.collect(provider=name, workdir=workdir, refresh=refresh)
    except MetadataCollectError as exc:
        return error_response(502, exc.code, exc.message)
    envelope = result.envelope
    if "providers" in envelope:
        # 采集路径：信封 → 取该 provider 条目
        entries = [
            entry
            for entry in envelope.get("providers", [])
            if isinstance(entry, dict) and entry.get("provider") == name
        ]
        if not entries:
            return not_found(f"metadata 信封中无此 provider 条目：{name}")
        body = entries[0]
    else:
        # 缓存命中路径：条目行的 payload 即该条目
        body = envelope
    return web.json_response(body, headers={"X-Podium-Cache": result.cache_status})


def register_routes(app: web.Application) -> None:
    """挂 providers 路由（注意：/metadata 字面路由先于 {name} 动态路由注册）。"""
    app.router.add_get("/api/providers", list_providers)
    app.router.add_get("/api/providers/metadata", collect_all_metadata)
    app.router.add_get("/api/providers/{name}/metadata", collect_provider_metadata)
