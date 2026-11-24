"""AGENTS.md section endpoints (api.md section 18).

- GET /api/agents-md returns the shared section and configured provider sections.
- PUT /api/agents-md/global replaces the shared section; an empty value clears it.
- PUT /api/agents-md/{provider} replaces one provider section.
- DELETE /api/agents-md/{provider} deletes one provider section. It rejects global,
  which must be cleared with PUT.

Each section is stored independently. A successful write schedules an asynchronous
sync. Removing a provider section does not depend on the shared section. The next sync
removes the provider file only when manifest version 2 previously managed it.
Provider names use [a-z][a-z0-9_-]{0,31}. Writes do not require a currently available
provider; manifest computation compares unknown names with collected metadata.
"""

from __future__ import annotations

import re

from aiohttp import web

from podium.api.errors import bad_request, not_found, parse_json_body
from podium.appkeys import KEY_PROVISIONING, KEY_STORE
from podium.ids import now_ts

PROVIDER_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")


async def get_agents_md(request: web.Request) -> web.Response:
    """GET /api/agents-md：全局段 + 差异段清单。"""
    store = request.app[KEY_STORE]
    rows = await store.list_agents_md_sections()
    by_provider = {row["provider"]: row for row in rows}
    global_row = by_provider.get("global")
    providers = {
        row["provider"]: {"content": row["content"], "updated_at": row["updated_at"]}
        for row in rows
        if row["provider"] != "global"
    }
    return web.json_response(
        {
            "global": (
                {"content": global_row["content"], "updated_at": global_row["updated_at"]}
                if global_row
                else {"content": "", "updated_at": None}
            ),
            "providers": providers,
        }
    )


def _validated_provider(request: web.Request) -> str | None:
    """provider 路径参数校验（global 走专用路由；这里只接受 provider 名形态）。"""
    provider = request.match_info["provider"]
    if provider == "global" or not PROVIDER_PATTERN.match(provider):
        return None
    return provider


async def put_global(request: web.Request) -> web.Response:
    """PUT /api/agents-md/global：写全局段（body {content}，整段替换）。"""
    return await _put_section(request, "global")


async def put_provider_section(request: web.Request) -> web.Response:
    """PUT /api/agents-md/{provider}：写某 provider 的差异段。"""
    provider = _validated_provider(request)
    if provider is None:
        return bad_request(
            f"provider name must match {PROVIDER_PATTERN.pattern} (global goes to /api/agents-md/global)"
        )
    return await _put_section(request, provider)


async def _put_section(request: web.Request, provider: str) -> web.Response:
    body = await parse_json_body(request)
    if body is None or not isinstance(body.get("content"), str):
        return bad_request('request body must be {"content": "<markdown text>"}')
    store = request.app[KEY_STORE]
    await store.upsert_agents_md_section(provider, body["content"], now_ts())
    request.app[KEY_PROVISIONING].schedule("auto")
    row = await store.get_agents_md_section(provider)
    return web.json_response(
        {"provider": provider, "content": row["content"], "updated_at": row["updated_at"]}
    )


async def delete_provider_section(request: web.Request) -> web.Response:
    """DELETE /api/agents-md/{provider}：删差异段（204；全局段不可删，用 PUT 清空）。"""
    provider = _validated_provider(request)
    if provider is None:
        return bad_request(
            f"provider name must match {PROVIDER_PATTERN.pattern} (the global section is cleared with PUT, not deleted)"
        )
    deleted = await request.app[KEY_STORE].delete_agents_md_section(provider)
    if not deleted:
        return not_found(f"no overrides section configured for this provider: {provider}")
    # Provider removal is independent of the shared section. Manifest computation emits
    # a remove instruction only for a provider file managed under manifest version 2.
    request.app[KEY_PROVISIONING].schedule("auto")
    return web.Response(status=204)


def register_routes(app: web.Application) -> None:
    """Mount the AGENTS.md routes (api.md §18; the literal /global route is registered before the {provider} dynamic route)."""
    app.router.add_get("/api/agents-md", get_agents_md)
    app.router.add_put("/api/agents-md/global", put_global)
    app.router.add_put("/api/agents-md/{provider}", put_provider_section)
    app.router.add_delete("/api/agents-md/{provider}", delete_provider_section)
