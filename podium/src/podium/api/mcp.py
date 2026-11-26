"""Mcp module."""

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
    """Is string map."""
    return isinstance(value, dict) and all(
        isinstance(k, str) and isinstance(v, str) for k, v in value.items()
    )


def validate_mcp_value(value: object, label: str) -> None:
    """Validate mcp value."""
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
    """Validate overrides."""
    if not isinstance(overrides, dict):
        raise ValueError("overrides must be an object")
    for key, value in overrides.items():
        if not isinstance(key, str) or not PROVIDER_KEY_PATTERN.match(key):
            raise ValueError(
                f"overrides keys must be provider names ({PROVIDER_KEY_PATTERN.pattern}): {key!r}"
            )
        validate_mcp_value(value, f"override value {key}")


def _parse_value_columns(row: dict) -> dict:
    """Parse value columns."""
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
    """Check value types consistent."""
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
    """Validate non empty."""
    has_base = isinstance(base, dict) and len(base) > 0
    has_overrides = isinstance(overrides, dict) and len(overrides) > 0
    if not has_base and not has_overrides:
        raise ValueError(
            "base and overrides cannot both be empty (dropping every scope is not a valid saved form; "
            "use enabled=false to pause distribution, DELETE to remove it entirely)"
        )


def _parse_payload(body: dict, *, for_create: bool) -> tuple:
    """Parse payload."""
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
    """List mcp servers."""
    store = request.app[KEY_STORE]
    rows = await store.list_mcp_servers()
    items = [_parse_value_columns(row) for row in rows]
    return web.json_response({"items": items, "total": len(items)})


async def create_mcp_server(request: web.Request) -> web.Response:
    """Create mcp server."""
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
        if "UNIQUE constraint failed: mcp_servers.name" in str(exc):
            return error_response(409, "mcp_name_taken", f"name already taken: {name}")
        raise
    row = await store.get_mcp_server_by_name(name)
    request.app[KEY_PROVISIONING].schedule("auto")
    return web.json_response(_parse_value_columns(row), status=201)


async def patch_mcp_server(request: web.Request) -> web.Response:
    """Patch mcp server."""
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

    request.app[KEY_PROVISIONING].schedule("auto")
    return web.json_response(_parse_value_columns(row))


async def delete_mcp_server(request: web.Request) -> web.Response:
    """Delete mcp server."""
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
