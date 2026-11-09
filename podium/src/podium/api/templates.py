"""The template CRUD endpoints (design doc §4.5 / §8.2; the "templates" section of api.md).

- GET    /api/templates: the template list (paginated, sorted by name);
- POST   /api/templates: create a template (a duplicate name 409 template_exists);
- GET    /api/templates/{name}: read one template (404 when absent);
- PUT    /api/templates/{name}: overwrite update (404 when absent);
- DELETE /api/templates/{name}: delete a template (404 when absent);
- POST   /api/templates/validate: full static validation of a body without saving
  (the editor's check data source; the same shared sequence as the save path).

The template body goes through the full static validation of
conductor.templates.validate_template; violations uniformly answer 400
template_invalid (the message is the concatenation of all violation notes).
"""

from __future__ import annotations

import json

import aiosqlite
from aiohttp import web

from podium.api.errors import (
    bad_request,
    error_response,
    not_found,
    parse_json_body,
    parse_paging,
)
from podium.appkeys import KEY_CONFIG, KEY_STORE
from podium.conductor.templates import compute_warnings, validate_template_report
from podium.ids import now_ts
from podium.metadata_service import TTL_SECONDS, cache_key
from podium.store import Store


def _serialize(row: dict) -> dict:
    """The template row -> the response body (body_json parsed back to an object).

    warnings: the hint-level branch exit check (T2 fan-out, §4.2.5 item 7) — it
    does not block creating / updating; it is returned with the response to
    guide the author to converge the branch exits.
    """
    body = json.loads(row["body_json"])
    return {
        "name": row["name"],
        "body": body,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "warnings": compute_warnings(body),
    }


async def _load_agent_ids_by_provider(store: Store, providers: list[str]) -> dict[str, list[str]]:
    """从 metadata 快照缓存装配 provider -> 合法 agent id 清单（Issue #90）。

    只读缓存、绝不触发采集：模板保存必须快速且不依赖 baton 可用。单 provider
    行缺失时回退全量行（两条缓存行的写入见 MetadataService._store_snapshots）。
    快照缺失 / 过期 / agents 清单为空的 provider 不进入映射（保存时跳过值校验）。
    """
    mapping: dict[str, list[str]] = {}
    now = now_ts()
    for provider in dict.fromkeys(providers):
        payload = await store.get_fresh_metadata_snapshot(
            cache_key(provider), ttl=TTL_SECONDS, now=now
        )
        if payload is None:
            full = await store.get_fresh_metadata_snapshot(
                cache_key(None), ttl=TTL_SECONDS, now=now
            )
            payload = next(
                (
                    item
                    for item in (full or {}).get("providers", [])
                    if isinstance(item, dict) and item.get("provider") == provider
                ),
                None,
            )
        if not isinstance(payload, dict):
            continue
        ids = [
            item["id"]
            for item in payload.get("agents") or []
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        ]
        if ids:
            mapping[provider] = ids
    return mapping


async def list_templates(request: web.Request) -> web.Response:
    """GET /api/templates: the template list."""
    store = request.app[KEY_STORE]
    limit, offset = parse_paging(request)
    rows, total = await store.list_templates(limit, offset)
    return web.json_response({"items": [_serialize(row) for row in rows], "total": total})


async def create_template(request: web.Request) -> web.Response:
    """POST /api/templates: create a template (the name taken from the request body)."""
    body = await parse_body(request)
    if isinstance(body, web.Response):
        return body
    store = request.app[KEY_STORE]
    name = body["name"]
    if await store.get_template(name) is not None:
        return error_response(409, "template_exists", f"模板已存在：{name}")
    ts = now_ts()
    try:
        await store.insert_template(
            name=name,
            body_json=json.dumps(body, ensure_ascii=False),
            created_at=ts,
            updated_at=ts,
        )
    except aiosqlite.IntegrityError:
        # A concurrent insert between the duplicate check and the insert is rejected by the primary key constraint, uniformly turned into 409
        return error_response(409, "template_exists", f"模板已存在：{name}")
    row = await store.get_template(name)
    return web.json_response(_serialize(row), status=201)


async def get_template(request: web.Request) -> web.Response:
    """GET /api/templates/{name}: read one template."""
    store = request.app[KEY_STORE]
    row = await store.get_template(request.match_info["name"])
    if row is None:
        return not_found(f"模板不存在：{request.match_info['name']}")
    return web.json_response(_serialize(row))


async def update_template(request: web.Request) -> web.Response:
    """PUT /api/templates/{name}: overwrite update (404 when absent)."""
    name = request.match_info["name"]
    store = request.app[KEY_STORE]
    row = await store.get_template(name)
    if row is None:
        return not_found(f"模板不存在：{name}")
    body = await parse_body(request, default_name=name)
    if isinstance(body, web.Response):
        return body
    await store.update_template(
        name=name,
        body_json=json.dumps(body, ensure_ascii=False),
        updated_at=now_ts(),
    )
    return web.json_response(_serialize(await store.get_template(name)))


async def delete_template(request: web.Request) -> web.Response:
    """DELETE /api/templates/{name}: delete a template (404 when absent)."""
    store = request.app[KEY_STORE]
    name = request.match_info["name"]
    if not await store.delete_template(name):
        return not_found(f"模板不存在：{name}")
    return web.json_response({"deleted": name})


def _uses_llm_endpoint(body: dict) -> bool:
    """Whether any outputs entry declares via=llm_endpoint（保存门槛的前置判断）。"""
    return any(
        isinstance(entry, dict) and entry.get("via") == "llm_endpoint"
        for step in (body.get("steps") or {}).values()
        if isinstance(step, dict)
        for entry in step.get("outputs") or []
    )


async def _template_check_report(request: web.Request, body: dict) -> tuple[list[str], list[str]]:
    """The shared check sequence of the save path and the validate endpoint.

    两侧（保存 / 校验）都必须走这里，保证「校验通过 ⇒ 保存不会被静态校验拒收」
    出自同一套规则与同一顺序。顺序：agent 值校验（Issue #90，metadata 快照装配，
    只读不采集、缓存缺失自动跳过）→ 静态校验 + 提示（validate_template_report）
    → via=llm_endpoint 保存门槛（服务端必须能读到完整的 llm.json；仅在静态校验
    通过后追加，与原有保存行为一致）。返回 (errors, warnings)；errors 非空表示
    不可保存。
    """
    providers_with_agent: set[str] = set()
    for step in (body.get("steps") or {}).values():
        if (
            isinstance(step, dict)
            and isinstance(step.get("provider"), str)
            and isinstance(step.get("agent"), str)
            and step.get("agent") != ""
        ):
            providers_with_agent.add(step["provider"])
    formatter = body.get("formatter")
    if (
        isinstance(formatter, dict)
        and isinstance(formatter.get("provider"), str)
        and isinstance(formatter.get("agent"), str)
        and formatter.get("agent") != ""
    ):
        providers_with_agent.add(formatter["provider"])
    agent_ids = await _load_agent_ids_by_provider(
        request.app[KEY_STORE], sorted(providers_with_agent)
    )
    errors, warnings = validate_template_report(body, agent_ids_by_provider=agent_ids or None)
    if not errors and _uses_llm_endpoint(body):
        from podium.llm_title import load_llm_config

        config = request.app[KEY_CONFIG]
        if load_llm_config(config.home) is None:
            errors.append(
                "声明了 via=llm_endpoint 的 outputs 条目，但服务端未配置 LLM endpoint"
                "（在 stand 设置或 llm.json 配置 base_url / model 后再保存）"
            )
    return errors, warnings


async def parse_body(request: web.Request, *, default_name: str | None = None):
    """Parse and validate the request body; returns a dict or an error Response.

    name handling: when the request body lacks name, default_name (the PUT path
    name) fills it in; when both are present they must match. The check sequence
    lives in _template_check_report（与 validate 端点共享）。
    """
    body = await parse_json_body(request)
    if body is None:
        return bad_request("请求体必须是 JSON 对象")
    if "name" not in body:
        if default_name is None:
            return error_response(400, "template_invalid", "name 必须是非空字符串")
        body["name"] = default_name
    elif not isinstance(body["name"], str) or body["name"] == "":
        return error_response(400, "template_invalid", "name 必须是非空字符串")
    elif default_name is not None and body["name"] != default_name:
        return bad_request(f"请求体 name 与路径不一致：{body['name']!r} != {default_name!r}")
    errors, _ = await _template_check_report(request, body)
    if errors:
        return error_response(400, "template_invalid", "；".join(errors))
    return body


async def validate_template_endpoint(request: web.Request) -> web.Response:
    """POST /api/templates/validate: 全量静态校验一个模板 body（不保存、不做重名检查）。

    与保存路径共用同一套检查（_template_check_report）：errors 非空表示该内容
    会在保存时被 400 template_invalid 拒收；warnings 是提示级信息（与
    GET /api/templates 响应里的 warnings 同源）。校验失败不是 HTTP 错误——结果
    以 200 响应返回；仅请求体不是 JSON 对象时 400 bad_request。name 语义与创建
    相同（必填，缺失记入 errors）。
    """
    body = await parse_json_body(request)
    if body is None:
        return bad_request("请求体必须是 JSON 对象")
    errors, warnings = await _template_check_report(request, body)
    return web.json_response({"errors": errors, "warnings": warnings})


def register_routes(app: web.Application) -> None:
    """Mount the template CRUD routes."""
    app.router.add_get("/api/templates", list_templates)
    app.router.add_post("/api/templates", create_template)
    # validate 是保留路径段：注册在 {name} 之前，方法 POST 与 {name} 路由（GET/PUT/DELETE）不重叠
    app.router.add_post("/api/templates/validate", validate_template_endpoint)
    app.router.add_get("/api/templates/{name}", get_template)
    app.router.add_put("/api/templates/{name}", update_template)
    app.router.add_delete("/api/templates/{name}", delete_template)
