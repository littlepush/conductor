"""MCP 服务器端点（api.md §17）。

- GET    /api/mcp-servers：全量列表（量级小不分页，items + total 同既有约定）；
- POST   /api/mcp-servers：创建（两层校验，见下）；
- PATCH  /api/mcp-servers/{id}：部分更新（与既有 PATCH /api/sessions/{sid} 先例
         一致；base 可单独更新、overrides 整体替换；替换后仍满足非空约束）；
- DELETE /api/mcp-servers/{id}：删除（下一轮同步按 ledger 差集从各 provider
         的目标文件移除）。

两层校验（设计 §4.2 / §4.5）：
- 机制层：base 与 overrides 至少一个非空（「全部范围退出」不是合法保存形态，
  暂停分发用条目级 enabled=false、彻底移除用 DELETE）；overrides 键为 provider
  名形态；PATCH 里「显式置空 base」必须仍有 overrides 非空，反之亦然；
- MCP 应用层：base 与每个覆盖值都是合法 MCP 条目定义——type ∈ {stdio, http}
  且字段匹配：http → url 必填、可有 headers（字符串到字符串的映射）、不得有
  command / env；stdio → command 非空字符串数组、可有 env、不得有 url /
  headers；同一 name 的全部值 type 必须一致。

写成功后自动触发同步（异步，不等待；结果经 GET /api/sync 查询）。
"""

from __future__ import annotations

import json
import re

from aiohttp import web

from podium.api.errors import bad_request, error_response, not_found, parse_json_body
from podium.appkeys import KEY_PROVISIONING, KEY_STORE
from podium.ids import new_mcp_server_id, now_ts

NAME_PATTERN = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
PROVIDER_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
VALUE_TYPES = ("stdio", "http")


def _is_string_map(value: object) -> bool:
    """字符串到字符串的映射判定（headers / env 的形态约束）。"""
    return isinstance(value, dict) and all(
        isinstance(k, str) and isinstance(v, str) for k, v in value.items()
    )


def validate_mcp_value(value: object, label: str) -> None:
    """校验一份 MCP 条目值（MCP 应用层；不合法抛 ValueError，消息可直接展示）。"""
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    entry_type = value.get("type")
    if entry_type not in VALUE_TYPES:
        raise ValueError(f"{label} type must be stdio or http")
    unexpected = {"stdio": {"url", "headers"}, "http": {"command", "env"}}[entry_type]
    for key in unexpected:
        if key in value:
            raise ValueError(f"{label}: type={entry_type} does not allow the {key} field")
    if entry_type == "http":
        url = value.get("url")
        if not isinstance(url, str) or not url.strip():
            raise ValueError(f"{label}: type=http requires url")
        headers = value.get("headers")
        if headers is not None and not _is_string_map(headers):
            raise ValueError(f"{label}: headers must be a string-to-string map")
    else:
        command = value.get("command")
        if (
            not isinstance(command, list)
            or not command
            or any(not isinstance(item, str) for item in command)
        ):
            raise ValueError(
                f"{label}: type=stdio requires command as a non-empty array of strings"
            )
        env = value.get("env")
        if env is not None and not _is_string_map(env):
            raise ValueError(f"{label}: env must be a string-to-string map")


def _validate_overrides(overrides: object) -> None:
    """overrides 键为 provider 名形态；每个覆盖值过 MCP 应用层校验。"""
    if not isinstance(overrides, dict):
        raise ValueError("overrides must be an object")
    for key, value in overrides.items():
        if not isinstance(key, str) or not PROVIDER_KEY_PATTERN.match(key):
            raise ValueError(
                f"overrides keys must be provider names ({PROVIDER_KEY_PATTERN.pattern}): {key!r}"
            )
        validate_mcp_value(value, f"override value {key}")


def _parse_value_columns(row: dict) -> dict:
    """行数据 → API 形态（base_json / overrides_json 解析为对象，去掉 json 列名）。"""
    return {
        "id": row["id"],
        "name": row["name"],
        "base": json.loads(row["base_json"]) if row["base_json"] else None,
        "overrides": json.loads(row["overrides_json"] or "{}"),
        "enabled": row["enabled"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _check_value_types_consistent(base: object, overrides: dict) -> None:
    """同一 name 的全部值 type 必须一致（同一服务端点的协议形态只有一个）。"""
    types = set()
    if isinstance(base, dict):
        types.add(base.get("type"))
    for value in overrides.values():
        if isinstance(value, dict):
            types.add(value.get("type"))
    if len(types) > 1:
        raise ValueError(
            f"all values of one server must share the same type, got: {sorted(str(t) for t in types)}"
        )


def _validate_non_empty(base: object, overrides: dict) -> None:
    """机制层非空约束：base 与 overrides 至少一个非空。"""
    has_base = isinstance(base, dict) and len(base) > 0
    has_overrides = isinstance(overrides, dict) and len(overrides) > 0
    if not has_base and not has_overrides:
        raise ValueError(
            "base and overrides cannot both be empty (dropping every scope is not a valid saved form; "
            "use enabled=false to pause distribution, DELETE to remove it entirely)"
        )


def _parse_payload(body: dict, *, for_create: bool) -> tuple:
    """解析并校验创建 / 更新的请求体。返回 (name, base, overrides, enabled)。

    创建：name 必填、enabled 缺省 true、base / overrides 至少一个非空；
    更新：全部字段可选，但更新后的组合必须仍满足非空约束（调用方把已存的
    值传入 current）。
    """
    name = body.get("name")
    if for_create:
        if not isinstance(name, str) or not NAME_PATTERN.match(name):
            raise ValueError(
                f"name is required and must match {NAME_PATTERN.pattern} (the entry name distributed to each provider)"
            )
    elif name is not None and (not isinstance(name, str) or not NAME_PATTERN.match(name)):
        raise ValueError(f"name must match {NAME_PATTERN.pattern}")
    base = body.get("base") if "base" in body else None
    if base is not None:
        validate_mcp_value(base, "base")
    overrides = body.get("overrides") if "overrides" in body else None
    if overrides is not None:
        _validate_overrides(overrides)
    enabled = body.get("enabled")
    if enabled is not None and not isinstance(enabled, bool):
        raise ValueError("enabled must be a boolean")
    return name, base, overrides, enabled


async def list_mcp_servers(request: web.Request) -> web.Response:
    """GET /api/mcp-servers：全量列表（items + total）。"""
    store = request.app[KEY_STORE]
    rows = await store.list_mcp_servers()
    items = [_parse_value_columns(row) for row in rows]
    return web.json_response({"items": items, "total": len(items)})


async def create_mcp_server(request: web.Request) -> web.Response:
    """POST /api/mcp-servers：创建（201；两层校验；名字冲突 409）。"""
    body = await parse_json_body(request)
    if body is None:
        return bad_request("request body must be a JSON object")
    try:
        name, base, overrides, enabled = _parse_payload(body, for_create=True)
        _validate_non_empty(base, overrides or {})
        _check_value_types_consistent(base, overrides or {})
    except ValueError as exc:
        return bad_request(str(exc))
    store = request.app[KEY_STORE]
    if await store.get_mcp_server_by_name(name) is not None:
        return error_response(409, "mcp_name_taken", f"name already taken: {name}")
    ts = now_ts()
    try:
        await store.insert_mcp_server(
            server_id=new_mcp_server_id(),
            name=name,
            base_json=json.dumps(base, ensure_ascii=False) if base is not None else None,
            overrides_json=json.dumps(overrides or {}, ensure_ascii=False),
            enabled=True if enabled is None else enabled,
            ts=ts,
        )
    except Exception as exc:
        # 并发窗口内的同名插入（单进程内罕见）：SQLite 的 UNIQUE 冲突同样归 409
        if "UNIQUE constraint failed: mcp_servers.name" in str(exc):
            return error_response(409, "mcp_name_taken", f"name already taken: {name}")
        raise
    row = await store.get_mcp_server_by_name(name)
    request.app[KEY_PROVISIONING].schedule("auto")
    return web.json_response(_parse_value_columns(row), status=201)


async def patch_mcp_server(request: web.Request) -> web.Response:
    """PATCH /api/mcp-servers/{id}：部分更新（base 单独更新、overrides 整体替换）。"""
    server_id = request.match_info["id"]
    body = await parse_json_body(request)
    if body is None:
        return bad_request("request body must be a JSON object")
    store = request.app[KEY_STORE]
    existing = await store.get_mcp_server(server_id)
    if existing is None:
        return not_found(f"mcp server not found: {server_id}")
    try:
        name, base, overrides, enabled = _parse_payload(body, for_create=False)
    except ValueError as exc:
        return bad_request(str(exc))
    # 合成更新后的完整形态再校验（部分更新不破坏非空约束与 type 一致性）
    current = _parse_value_columns(existing)
    new_name = name if name is not None else current["name"]
    new_base = base if "base" in body else current["base"]
    new_overrides = overrides if "overrides" in body else current["overrides"]
    new_enabled = enabled if enabled is not None else current["enabled"]
    try:
        _validate_non_empty(new_base, new_overrides)
        _check_value_types_consistent(new_base, new_overrides)
    except ValueError as exc:
        return bad_request(str(exc))
    if name is not None and name != current["name"]:
        clash = await store.get_mcp_server_by_name(name)
        if clash is not None and clash["id"] != server_id:
            return error_response(409, "mcp_name_taken", f"name already taken: {name}")
    ts = now_ts()
    try:
        await store.update_mcp_server(
            server_id,
            name=new_name,
            base_json=json.dumps(new_base, ensure_ascii=False) if new_base is not None else None,
            overrides_json=json.dumps(new_overrides or {}, ensure_ascii=False),
            enabled=new_enabled,
            ts=ts,
        )
    except Exception as exc:
        if "UNIQUE constraint failed: mcp_servers.name" in str(exc):
            return error_response(409, "mcp_name_taken", f"name already taken: {new_name}")
        raise
    row = await store.get_mcp_server(server_id)
    # name 修改后同步以新名为准，旧名经 ledger 差集自动进入 remove 计算；
    # enabled 翻转同样由下一轮同步落地（暂停豁免差集删除）
    request.app[KEY_PROVISIONING].schedule("auto")
    return web.json_response(_parse_value_columns(row))


async def delete_mcp_server(request: web.Request) -> web.Response:
    """DELETE /api/mcp-servers/{id}：删除（204；清理发生在下一轮同步）。"""
    server_id = request.match_info["id"]
    deleted = await request.app[KEY_STORE].delete_mcp_server(server_id)
    if not deleted:
        return not_found(f"mcp server not found: {server_id}")
    request.app[KEY_PROVISIONING].schedule("auto")
    return web.Response(status=204)


def register_routes(app: web.Application) -> None:
    """Mount the MCP server routes (api.md §17)."""
    app.router.add_get("/api/mcp-servers", list_mcp_servers)
    app.router.add_post("/api/mcp-servers", create_mcp_server)
    app.router.add_patch("/api/mcp-servers/{id}", patch_mcp_server)
    app.router.add_delete("/api/mcp-servers/{id}", delete_mcp_server)
