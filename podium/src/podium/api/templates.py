"""The template CRUD endpoints (design doc §4.5 / §8.2; the "templates" section of api.md).

- GET    /api/templates: the template list (paginated, sorted by name);
- POST   /api/templates: create a template (a duplicate name 409 template_exists);
- GET    /api/templates/{name}: read one template (404 when absent);
- PUT    /api/templates/{name}: overwrite update (404 when absent);
- DELETE /api/templates/{name}: delete a template (404 when absent);
- POST   /api/templates/validate: full static validation of a body without saving
  (the editor's check data source; the same shared sequence as the save path).
- GET    /api/templates/{name}/canvas: read the canvas form (404 canvas_not_found when never saved);
- PUT    /api/templates/{name}/canvas: overwrite the canvas form (400 canvas_invalid on structure violations).

The template body goes through the full static validation of
conductor.templates.validate_template; violations uniformly answer 400
template_invalid (the message is the concatenation of all violation notes).
"""

from __future__ import annotations

import hashlib
import json
import math

from aiohttp import web

from podium.api.errors import (
    bad_request,
    error_response,
    not_found,
    parse_json_body,
    parse_paging,
)
from podium.appkeys import KEY_STORE
from podium.conductor.subtemplate import sub_template_steps
from podium.conductor.templates import (
    template_agent_warnings,
    template_error_locations,
    validate_template_report,
)
from podium.ids import now_ts
from podium.metadata_service import TTL_SECONDS, cache_key
from podium.store import Store, TemplateWriteError


def _serialize(row: dict, *, canvas: dict | None = None, warnings: list[str] | None = None) -> dict:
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
        "warnings": warnings or [],
        "canvas": canvas,
    }


async def _load_agent_ids_by_provider(store: Store, providers: list[str]) -> dict[str, list[str]]:
    """Read cached agent IDs for availability warnings without collecting metadata.

    A missing per-provider snapshot falls back to the combined snapshot.
    Missing, stale, and empty lists do not produce availability warnings.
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
    """The former split create endpoint is no longer writable."""
    return _write_api_removed()


async def get_template(request: web.Request) -> web.Response:
    """GET /api/templates/{name}: read one template."""
    store = request.app[KEY_STORE]
    row = await store.get_template(request.match_info["name"])
    if row is None:
        return not_found(f"template not found: {request.match_info['name']}")
    canvas_row = await store.get_template_canvas(request.match_info["name"])
    canvas = json.loads(canvas_row["canvas_json"]) if canvas_row is not None else None
    return web.json_response(_serialize(row, canvas=canvas))


async def update_template(request: web.Request) -> web.Response:
    """The former split update endpoint is no longer writable."""
    return _write_api_removed()


async def delete_template(request: web.Request) -> web.Response:
    """The former path DELETE endpoint is no longer writable."""
    return _write_api_removed()


def _write_api_removed() -> web.Response:
    """Direct old template writers cannot bypass the atomic save contract."""
    return error_response(
        410,
        "template_write_api_removed",
        "Use POST /api/templates/save or POST /api/templates/delete.",
    )


def _template_write_error(exc: TemplateWriteError) -> web.Response:
    """Map a storage transaction failure to the public API error shape."""
    status = 404 if exc.code == "template_not_found" else 400
    if exc.code in {
        "template_changed",
        "template_exists",
        "template_in_use",
        "request_id_conflict",
    }:
        status = 409
    payload: dict[str, object] = {"code": exc.code, "message": exc.message}
    if exc.details is not None:
        payload["details"] = exc.details
    return web.json_response({"error": payload}, status=status)


def _write_fingerprint(payload: dict) -> str:
    """Identify an idempotent request without becoming a template version identifier."""
    encoded = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


async def save_template(request: web.Request) -> web.Response:
    """POST /api/templates/save: atomically save body, canvas, rename rewrites, and operation."""
    payload = await parse_json_body(request)
    if payload is None:
        return bad_request("request body must be a JSON object")
    request_id = payload.get("request_id")
    original_name = payload.get("original_name")
    original = payload.get("original")
    body = payload.get("body")
    canvas = payload.get("canvas")
    if not isinstance(request_id, str) or not request_id:
        return bad_request("request_id must be a non-empty string")
    if original_name is not None and (not isinstance(original_name, str) or not original_name):
        return bad_request("original_name must be a non-empty string or null")
    if original_name is None and original is not None:
        return bad_request("original must be null when original_name is null")
    if original_name is not None and (
        not isinstance(original, dict)
        or set(original) != {"body", "canvas"}
        or not isinstance(original.get("body"), dict)
        or (original.get("canvas") is not None and not isinstance(original.get("canvas"), dict))
    ):
        return bad_request("original must contain the full body and canvas opened by the editor")
    if not isinstance(body, dict):
        return bad_request("body must be a JSON object")
    if canvas is not None:
        if not isinstance(canvas, dict):
            return bad_request("canvas must be a JSON object or null")
        canvas_errors = _validate_canvas(canvas)
        if canvas_errors:
            return error_response(400, "canvas_invalid", "; ".join(canvas_errors))
    errors, warnings = await _template_check_report(request, body)
    if errors:
        return web.json_response(
            {
                "error": {
                    "code": "template_invalid",
                    "message": "; ".join(errors),
                    "details": {
                        "errors": errors,
                        "issues": template_error_locations(body, errors, severity="error"),
                    },
                }
            },
            status=400,
        )
    fingerprint_payload = {
        "original_name": original_name,
        "original": original,
        "body": body,
        "canvas": canvas,
    }
    try:
        result = await request.app[KEY_STORE].save_template_atomic(
            original_name=original_name,
            original=original,
            body=body,
            canvas=canvas,
            request_id=request_id,
            request_fingerprint=_write_fingerprint(fingerprint_payload),
            updated_at=now_ts(),
        )
    except TemplateWriteError as exc:
        return _template_write_error(exc)
    result["warnings"] = warnings
    result["issues"] = template_error_locations(body, warnings, severity="warning")
    return web.json_response(result, status=201 if original_name is None else 200)


async def delete_template_atomic(request: web.Request) -> web.Response:
    """POST /api/templates/delete: delete one unchanged and unreferenced template."""
    payload = await parse_json_body(request)
    if payload is None:
        return bad_request("request body must be a JSON object")
    name = payload.get("name")
    request_id = payload.get("request_id")
    original = payload.get("original")
    if not isinstance(name, str) or not name:
        return bad_request("name must be a non-empty string")
    if not isinstance(request_id, str) or not request_id:
        return bad_request("request_id must be a non-empty string")
    if (
        not isinstance(original, dict)
        or set(original) != {"body", "canvas"}
        or not isinstance(original.get("body"), dict)
        or (original.get("canvas") is not None and not isinstance(original.get("canvas"), dict))
    ):
        return bad_request("original must contain the full body and canvas opened by the editor")
    try:
        result = await request.app[KEY_STORE].delete_template_atomic(
            name=name,
            original=original,
            request_id=request_id,
            request_fingerprint=_write_fingerprint({"name": name, "original": original}),
            updated_at=now_ts(),
        )
    except TemplateWriteError as exc:
        return _template_write_error(exc)
    return web.json_response(result)


async def _template_check_report(request: web.Request, body: dict) -> tuple[list[str], list[str]]:
    """Validate structure once, then add warnings from cached agent metadata.

    Invalid shapes return before metadata traversal. Missing or stale metadata
    never blocks a write; execution determines actual provider availability.
    Sub-template references are checked against the stored bodies (existence,
    the inputs mapping contract, cycles, the expanded totals).
    """
    store = request.app[KEY_STORE]
    ref_bodies = await _reference_bodies(store, body)
    errors, warnings = validate_template_report(body, ref_loader=ref_bodies.get)
    if errors:
        return errors, warnings
    providers_with_agent: set[str] = set()
    for step in (body.get("steps") or {}).values():
        if not isinstance(step, dict):
            continue
        if (
            isinstance(step.get("provider"), str)
            and isinstance(step.get("agent"), str)
            and step.get("agent") != ""
        ):
            providers_with_agent.add(step["provider"])
        # The providers list format: a candidate's agent value goes through the
        # same metadata check, so its provider must enter the loading set too.
        candidates = step.get("providers")
        if isinstance(candidates, list):
            for item in candidates:
                if (
                    isinstance(item, dict)
                    and isinstance(item.get("provider"), str)
                    and isinstance(item.get("agent"), str)
                    and item.get("agent") != ""
                ):
                    providers_with_agent.add(item["provider"])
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
    return [], warnings + template_agent_warnings(body, agent_ids)


async def _reference_bodies(store, body: dict) -> dict[str, dict | None]:
    """Load the stored bodies referenced by the body's sub-template steps (transitively).

    A missing or unreadable referenced template maps to None — the validation
    reports it as a non-existing reference. Steps with an embedded copy carry
    no name and are skipped.
    """
    bodies: dict[str, dict | None] = {}

    async def walk(current: dict) -> None:
        for _, step in sub_template_steps(current):
            if isinstance(step.get("template"), dict):
                continue
            ref = step.get("template_ref")
            if not isinstance(ref, str) or not ref or ref in bodies:
                continue
            row = await store.get_template(ref)
            parsed: dict | None = None
            if row is not None:
                try:
                    loaded = json.loads(row["body_json"])
                except (TypeError, ValueError):
                    loaded = None
                parsed = loaded if isinstance(loaded, dict) else None
            bodies[ref] = parsed
            if parsed is not None:
                await walk(parsed)

    await walk(body)
    return bodies


async def _revalidate_referencing_parents(store, name: str, new_body: dict) -> list[str]:
    """Re-check every stored template that directly or indirectly references name.

    The check runs against the would-be post-write state (name resolves to
    new_body), so a write that would break a parent's inputs mapping, create a
    reference cycle, or push the expanded totals over the caps is rejected
    before anything is stored. Only violations this write introduces count: a
    parent may already carry unrelated dangling references (a referenced
    template was deleted), which stays allowed until that name is written.
    Deleting a referenced template is allowed and never goes through here
    (parents keep a dangling name; accepting a task with it fails instead).
    Returns the violation messages (empty = no parent is broken).
    """
    stored = await store.load_all_template_bodies()
    overlay = dict(stored)
    overlay[name] = new_body

    def references(body: dict, target: str, seen: set[str]) -> bool:
        for _, step in sub_template_steps(body):
            if isinstance(step.get("template"), dict):
                continue
            ref = step.get("template_ref")
            if not isinstance(ref, str) or not ref or ref in seen:
                continue
            if ref == target:
                return True
            seen.add(ref)
            child = overlay.get(ref)
            if isinstance(child, dict) and references(child, target, seen):
                return True
        return False

    errors: list[str] = []
    for parent_name, parent_body in stored.items():
        if parent_name == name:
            continue
        if not references(parent_body, name, {parent_name}):
            continue
        before, _ = validate_template_report(parent_body, ref_loader=stored.get)
        after, _ = validate_template_report(parent_body, ref_loader=overlay.get)
        pre_existing = set(before)
        errors.extend(
            f"template {parent_name}: {error}" for error in after if error not in pre_existing
        )
    return errors


# ---- 画布形态资源（api.md §11.5；与模板规则体分开存储的纯视觉信息） ----


def _is_number(value: object) -> bool:
    """数值判定：int / float 都算（bool 是 int 子类，显式排除）。"""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _validate_turning_points_orthogonal(
    edge_id: str, field: str, corners: list, errors: list[str]
) -> None:
    """Edge turning points must form an orthogonal polyline (Issue #215): every adjacent
    pair shares x or y. Only checked when all corners are numeric; shape errors are
    reported by the caller's per-corner loop, so skip non-numeric input here."""
    for index in range(len(corners) - 1):
        first = corners[index]
        second = corners[index + 1]
        if not isinstance(first, dict) or not isinstance(second, dict):
            continue
        if not _is_number(first.get("x")) or not _is_number(first.get("y")):
            continue
        if not _is_number(second.get("x")) or not _is_number(second.get("y")):
            continue
        if first["x"] != second["x"] and first["y"] != second["y"]:
            errors.append(
                f"edges[{edge_id!r}].{field} must be orthogonal: points {index} and {index + 1} "
                "share neither x nor y; align each adjacent pair on a common axis"
            )
            return


def _validate_canvas(canvas: dict) -> list[str]:
    """画布 JSON 的结构校验，返回违例清单（空清单 = 通过）。

    只查结构，不查与模板体的交叉引用：画布与规则体是两个独立更新的资源，
    更新先后顺序不保证，多余条目（模板体已不存在的步骤 / 转移）在读取时忽略。
    """
    errors: list[str] = []
    # version 2：折线五段模型（musical Issue #99 设计口径），edges.offset 语义为
    # 「主干相对默认最佳路线位置的偏移」（默认 0 = 最佳路线，幅值 ±500）。
    # v1（曲率弧线语义）与新语义不兼容，musical 读取时按无连线记录处理。
    # edges.waypoints（musical Issue #116 段级拖拽）：可选扩展字段，段级自定义
    # 折点（中间折点绝对坐标，≤ 6 个）。存在时 musical 按 waypoints 渲染、
    # offset 忽略（此时 offset 可省略）；缺省 = 五段模型 offset 语义，向后兼容。
    version = canvas.get("version")
    if version not in (2, 3):
        errors.append("version must be 2 or 3")
    nodes = canvas.get("nodes")
    if not isinstance(nodes, dict):
        errors.append("nodes must be an object")
    else:
        for node_id, point in nodes.items():
            if (
                not isinstance(point, dict)
                or not _is_number(point.get("x"))
                or not _is_number(point.get("y"))
            ):
                errors.append(f"nodes[{node_id!r}] must have numeric x / y")
    edges = canvas.get("edges")
    if not isinstance(edges, dict):
        errors.append("edges must be an object")
    else:
        for edge_id, edge in edges.items():
            if not isinstance(edge, dict):
                errors.append(f"edges[{edge_id!r}] must be an object")
                continue
            for key in ("sourceHandle", "targetHandle"):
                if not isinstance(edge.get(key), str):
                    errors.append(f"edges[{edge_id!r}].{key} must be a string")
            if version == 3:
                if "offset" in edge or "waypoints" in edge:
                    errors.append(
                        f"edges[{edge_id!r}] version 3 records must not contain offset or waypoints"
                    )
                corners = edge.get("turningPoints")
                if corners is not None and not isinstance(corners, list):
                    errors.append(f"edges[{edge_id!r}].turningPoints must be an array")
                elif isinstance(corners, list):
                    _validate_turning_points_orthogonal(edge_id, "turningPoints", corners, errors)
                    for index, corner in enumerate(corners):
                        if (
                            not isinstance(corner, dict)
                            or not _is_number(corner.get("x"))
                            or not _is_number(corner.get("y"))
                        ):
                            errors.append(
                                f"edges[{edge_id!r}].turningPoints[{index}] must have finite numeric x / y"
                            )
            elif version == 2:
                offset = edge.get("offset")
                waypoints = edge.get("waypoints")
                if waypoints is not None:
                    if not isinstance(waypoints, list):
                        errors.append(f"edges[{edge_id!r}].waypoints must be an array")
                    else:
                        _validate_turning_points_orthogonal(edge_id, "waypoints", waypoints, errors)
                        for index, corner in enumerate(waypoints):
                            if (
                                not isinstance(corner, dict)
                                or not _is_number(corner.get("x"))
                                or not _is_number(corner.get("y"))
                            ):
                                errors.append(
                                    f"edges[{edge_id!r}].waypoints[{index}] must have numeric x / y"
                                )
                elif not _is_number(offset):
                    errors.append(f"edges[{edge_id!r}].offset must be a finite number")
    viewport = canvas.get("viewport")
    if viewport is not None and (
        not isinstance(viewport, dict)
        or not _is_number(viewport.get("x"))
        or not _is_number(viewport.get("y"))
        or not _is_number(viewport.get("zoom"))
    ):
        errors.append("viewport must have numeric x / y / zoom")
    return errors


def _serialize_canvas(row: dict) -> dict:
    """画布表行 -> 响应体（canvas_json 解析回对象）。"""
    return {
        "name": row["name"],
        "canvas": json.loads(row["canvas_json"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


async def get_template_canvas(request: web.Request) -> web.Response:
    """GET /api/templates/{name}/canvas: read the canvas form (404 canvas_not_found when never saved)."""
    store = request.app[KEY_STORE]
    name = request.match_info["name"]
    if await store.get_template(name) is None:
        return not_found(f"template not found: {name}")
    row = await store.get_template_canvas(name)
    if row is None:
        return error_response(404, "canvas_not_found", f"template has no canvas record: {name}")
    return web.json_response(_serialize_canvas(row))


async def update_template_canvas(request: web.Request) -> web.Response:
    """The former split canvas endpoint is no longer writable."""
    return _write_api_removed()


async def parse_body(
    request: web.Request, *, default_name: str | None = None
) -> tuple[dict, list[str]] | web.Response:
    """Parse and validate the request body; returns (body, warnings) or an error Response.

    name handling: when the request body lacks name, default_name (the PUT path
    name) fills it in; when both are present they must match. The check sequence
    lives in _template_check_report, shared with the validate endpoint.
    """
    body = await parse_json_body(request)
    if body is None:
        return bad_request("request body must be a JSON object")
    if "name" not in body:
        if default_name is None:
            return error_response(400, "template_invalid", "name must be a non-empty string")
        body["name"] = default_name
    elif not isinstance(body["name"], str) or body["name"] == "":
        return error_response(400, "template_invalid", "name must be a non-empty string")
    elif default_name is not None and body["name"] != default_name:
        return bad_request(
            f"request body name does not match the path: {body['name']!r} != {default_name!r}"
        )
    errors, warnings = await _template_check_report(request, body)
    if errors:
        return error_response(400, "template_invalid", "; ".join(errors))
    return body, warnings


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
        return bad_request("request body must be a JSON object")
    errors, warnings = await _template_check_report(request, body)
    return web.json_response(
        {
            "errors": errors,
            "warnings": warnings,
            "issues": template_error_locations(body, errors, severity="error")
            + template_error_locations(body, warnings, severity="warning"),
        }
    )


def register_routes(app: web.Application) -> None:
    """Mount the template CRUD routes."""
    app.router.add_get("/api/templates", list_templates)
    app.router.add_post("/api/templates", create_template)
    # validate 是保留路径段：注册在 {name} 之前，方法 POST 与 {name} 路由（GET/PUT/DELETE）不重叠
    app.router.add_post("/api/templates/validate", validate_template_endpoint)
    app.router.add_post("/api/templates/save", save_template)
    app.router.add_post("/api/templates/delete", delete_template_atomic)
    app.router.add_get("/api/templates/{name}/canvas", get_template_canvas)
    app.router.add_put("/api/templates/{name}/canvas", update_template_canvas)
    app.router.add_get("/api/templates/{name}", get_template)
    app.router.add_put("/api/templates/{name}", update_template)
    app.router.add_delete("/api/templates/{name}", delete_template)
