"""模板 CRUD 接口（设计文档 §4.5 / §8.2；api.md「模板」一节）。

- GET    /api/templates：模板列表（分页，按名排序）；
- POST   /api/templates：创建模板（version=1；重名 409 template_exists）；
- GET    /api/templates/{name}：读取单个模板（无则 404）；
- PUT    /api/templates/{name}：覆盖更新（version 自增；无则 404）；
- DELETE /api/templates/{name}：删除模板（无则 404）。

模板体经 conductor.templates.validate_template 全量静态校验，
违例统一 400 template_invalid（message 为全部违例说明的拼接）。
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
from podium.appkeys import KEY_STORE
from podium.conductor.templates import TemplateInvalid, compute_warnings, validate_template
from podium.ids import now_ts


def _serialize(row: dict) -> dict:
    """模板行 → 响应体（body_json 解析回对象；version 同步回 body 内）。

    warnings：提示级分支出口检查（T2 分流，§4.2.5 第 7 条）——不阻断创建 /
    更新，随响应返回，引导作者收敛分支出口。
    """
    body = json.loads(row["body_json"])
    body["version"] = row["version"]
    return {
        "name": row["name"],
        "version": row["version"],
        "body": body,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "warnings": compute_warnings(body),
    }


async def list_templates(request: web.Request) -> web.Response:
    """GET /api/templates：模板列表。"""
    store = request.app[KEY_STORE]
    limit, offset = parse_paging(request)
    rows, total = await store.list_templates(limit, offset)
    return web.json_response({"items": [_serialize(row) for row in rows], "total": total})


async def create_template(request: web.Request) -> web.Response:
    """POST /api/templates：创建模板（version=1，name 以请求体为准）。"""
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
            version=1,
            body_json=json.dumps(body, ensure_ascii=False),
            created_at=ts,
            updated_at=ts,
        )
    except aiosqlite.IntegrityError:
        # 查重与插入之间的并发插入由主键约束拒绝，统一转 409
        return error_response(409, "template_exists", f"模板已存在：{name}")
    row = await store.get_template(name)
    return web.json_response(_serialize(row), status=201)


async def get_template(request: web.Request) -> web.Response:
    """GET /api/templates/{name}：读取单个模板。"""
    store = request.app[KEY_STORE]
    row = await store.get_template(request.match_info["name"])
    if row is None:
        return not_found(f"模板不存在：{request.match_info['name']}")
    return web.json_response(_serialize(row))


async def update_template(request: web.Request) -> web.Response:
    """PUT /api/templates/{name}：覆盖更新（version 自增；无则 404）。"""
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
        version=row["version"] + 1,
        body_json=json.dumps(body, ensure_ascii=False),
        updated_at=now_ts(),
    )
    return web.json_response(_serialize(await store.get_template(name)))


async def delete_template(request: web.Request) -> web.Response:
    """DELETE /api/templates/{name}：删除模板（无则 404）。"""
    store = request.app[KEY_STORE]
    name = request.match_info["name"]
    if not await store.delete_template(name):
        return not_found(f"模板不存在：{name}")
    return web.json_response({"deleted": name})


async def parse_body(request: web.Request, *, default_name: str | None = None):
    """解析并校验请求体；返回 dict 或错误 Response。

    name 处理：请求体缺 name 时用 default_name（PUT 路径名）补上，两者都在时必须一致。
    version 是服务端管理的字段：请求体里的 version 一律忽略（序列化时以列值为准回填）。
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
    body.pop("version", None)
    try:
        validate_template(body)
    except TemplateInvalid as exc:
        return error_response(400, "template_invalid", "；".join(exc.errors))
    return body


def register_routes(app: web.Application) -> None:
    """挂模板 CRUD 路由。"""
    app.router.add_get("/api/templates", list_templates)
    app.router.add_post("/api/templates", create_template)
    app.router.add_get("/api/templates/{name}", get_template)
    app.router.add_put("/api/templates/{name}", update_template)
    app.router.add_delete("/api/templates/{name}", delete_template)
