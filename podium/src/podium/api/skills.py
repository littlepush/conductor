"""Skills 技能包端点（api.md §19）。

- GET    /api/skills：列表（含 description / 文件数 / 时间）；
- POST   /api/skills：两种创建形态——JSON {name, content} 在线创建（单文件
  SKILL.md），或 multipart 上传 zip（校验矩阵见 extensions.py：根级
  SKILL.md、frontmatter name = 请求 name、路径安全、单文件 ≤ 5 MiB、条目
  ≤ 200、解压总大小 ≤ 20 MiB、权限统一 0644 / 0755）；
- GET    /api/skills/{id}：元数据 + 文件清单（相对路径 + 大小）；
- GET    /api/skills/{id}/content?path=SKILL.md：读包内文本文件（二进制 400；
  路径包含校验同 workdir 文件接口先例）；
- PUT    /api/skills/{id}/skill-md：只改 SKILL.md（重新校验 frontmatter name
  与注册名一致；description 从 frontmatter 重新提取，不允许手工改写）；
- PUT    /api/skills/{id}：multipart 上传 zip 全量替换（同 POST 校验；name
  创建后不可变——zip 内 frontmatter name 必须等于注册名，不符 400；
  改名 = 删除 + 新建）；
- DELETE /api/skills/{id}：删除（目录 + 行；分发清理发生在下一轮同步）。

三家共享 ~/.agents/skills/（skills 不按 provider 差异化，只有一份清单）。
"""

from __future__ import annotations

import re

from aiohttp import web

from podium.api.errors import bad_request, error_response, not_found, parse_json_body
from podium.appkeys import KEY_EXTENSIONS, KEY_PROVISIONING, KEY_STORE
from podium.extensions import (
    SkillFileError,
    SkillPackageError,
    extract_name,
    parse_frontmatter,
)
from podium.ids import new_skill_id, now_ts

NAME_PATTERN = re.compile(r"^[a-z][a-z0-9-]{0,63}$")


async def list_skills(request: web.Request) -> web.Response:
    """GET /api/skills：列表（含文件数）。"""
    store = request.app[KEY_STORE]
    extensions = request.app[KEY_EXTENSIONS]
    items = []
    for row in await store.list_skills():
        files = extensions.list_skill_files(row["id"])
        items.append(
            {
                "id": row["id"],
                "name": row["name"],
                "description": row["description"],
                "file_count": len(files),
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
        )
    return web.json_response({"items": items, "total": len(items)})


async def _read_zip_body(request: web.Request) -> bytes | web.Response:
    """从 multipart 读第一个带文件名的 zip part（无则返回错误响应）。"""
    if request.content_type != "multipart/form-data":
        return bad_request(
            "request must be application/json (create inline) or multipart/form-data (upload a zip package)"
        )
    reader = await request.multipart()
    async for part in reader:
        if getattr(part, "filename", None):
            data = bytearray()
            while True:
                chunk = await part.read_chunk()
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > 32 * 1024 * 1024:
                    return bad_request("zip package exceeds the 32 MiB request limit")
            return bytes(data)
    return bad_request("no zip file received (multipart needs at least one field with a filename)")


def _bad_skill(exc: SkillPackageError) -> web.Response:
    return error_response(400, "skill_invalid", exc.message)


async def create_skill(request: web.Request) -> web.Response:
    """POST /api/skills：两种创建形态（201）——

    - application/json：body {"name", "content"} 在线创建（单文件 SKILL.md，
      content 为 SKILL.md 全文；frontmatter name 必须 = 请求 name）；
    - multipart/form-data：上传 zip（?name= 或 X-Skill-Name 指定分发名）。
    """
    store = request.app[KEY_STORE]
    extensions = request.app[KEY_EXTENSIONS]
    skill_id = new_skill_id()
    if request.content_type == "application/json":
        body = await parse_json_body(request)
        if body is None:
            return bad_request("request body must be a JSON object")
        name = body.get("name")
        content = body.get("content")
        if not isinstance(name, str) or not NAME_PATTERN.match(name):
            return bad_request(
                f"name is required and must match {NAME_PATTERN.pattern} (the distribution directory name)"
            )
        if not isinstance(content, str) or not content.strip():
            return bad_request("content is required (the full SKILL.md text, frontmatter included)")
        if await store.get_skill_by_name(name) is not None:
            return error_response(409, "skill_name_taken", f"name already taken: {name}")
        try:
            description = extensions.create_skill_from_md(skill_id, content, name)
        except SkillPackageError as exc:
            return _bad_skill(exc)
    else:
        name = request.query.get("name") or request.headers.get("X-Skill-Name") or ""
        if not NAME_PATTERN.match(name):
            return bad_request(
                f"name is required and must match {NAME_PATTERN.pattern} (the distribution directory name)"
            )
        # name 也可放在 multipart 的 name 字段：表单字段优先级低于 query
        if await store.get_skill_by_name(name) is not None:
            return error_response(409, "skill_name_taken", f"name already taken: {name}")
        payload = await _read_zip_body(request)
        if isinstance(payload, web.Response):
            return payload
        try:
            description = extensions.unpack_skill_zip(skill_id, payload, name)
        except SkillPackageError as exc:
            return _bad_skill(exc)
    ts = now_ts()
    await store.insert_skill(skill_id=skill_id, name=name, description=description, ts=ts)
    request.app[KEY_PROVISIONING].schedule("auto")
    row = await store.get_skill(skill_id)
    return web.json_response(
        {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "file_count": len(extensions.list_skill_files(skill_id)),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        },
        status=201,
    )


async def get_skill(request: web.Request) -> web.Response:
    """GET /api/skills/{id}：元数据 + 文件清单。"""
    skill_id = request.match_info["id"]
    store = request.app[KEY_STORE]
    row = await store.get_skill(skill_id)
    if row is None:
        return not_found(f"skill not found: {skill_id}")
    extensions = request.app[KEY_EXTENSIONS]
    return web.json_response(
        {
            "id": row["id"],
            "name": row["name"],
            "description": row["description"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "files": extensions.list_skill_files(skill_id),
        }
    )


async def get_skill_file(request: web.Request) -> web.Response:
    """GET /api/skills/{id}/content?path=SKILL.md：读包内文本文件。"""
    skill_id = request.match_info["id"]
    store = request.app[KEY_STORE]
    if await store.get_skill(skill_id) is None:
        return not_found(f"skill not found: {skill_id}")
    rel_path = request.query.get("path", "")
    if not rel_path:
        return bad_request("missing ?path= parameter")
    extensions = request.app[KEY_EXTENSIONS]
    try:
        text = extensions.read_skill_file(skill_id, rel_path)
    except SkillFileError as exc:
        return bad_request(exc.message)
    return web.json_response({"path": rel_path, "content": text})


async def put_skill_md(request: web.Request) -> web.Response:
    """PUT /api/skills/{id}/skill-md：只改 SKILL.md（frontmatter name 必须等于注册名）。"""
    skill_id = request.match_info["id"]
    store = request.app[KEY_STORE]
    row = await store.get_skill(skill_id)
    if row is None:
        return not_found(f"skill not found: {skill_id}")
    body = await parse_json_body(request)
    if body is None or not isinstance(body.get("content"), str):
        return bad_request('request body must be {"content": "<full SKILL.md text>"}')
    meta, _ = parse_frontmatter(body["content"])
    front_name = extract_name(meta)
    if front_name != row["name"]:
        return error_response(
            400,
            "skill_invalid",
            f"frontmatter name ({front_name!r}) must equal the registered name ({row['name']!r})",
        )
    description = (meta.get("description") or "").strip()
    extensions = request.app[KEY_EXTENSIONS]
    extensions.write_skill_md(skill_id, body["content"])
    await store.update_skill_description(skill_id, description, now_ts())
    request.app[KEY_PROVISIONING].schedule("auto")
    updated = await store.get_skill(skill_id)
    return web.json_response(
        {
            "id": updated["id"],
            "name": updated["name"],
            "description": updated["description"],
            "updated_at": updated["updated_at"],
        }
    )


async def replace_skill(request: web.Request) -> web.Response:
    """PUT /api/skills/{id}：zip 全量替换（name 创建后不可变）。"""
    skill_id = request.match_info["id"]
    store = request.app[KEY_STORE]
    row = await store.get_skill(skill_id)
    if row is None:
        return not_found(f"skill not found: {skill_id}")
    payload = await _read_zip_body(request)
    if isinstance(payload, web.Response):
        return payload
    extensions = request.app[KEY_EXTENSIONS]
    try:
        # unpack 内部校验 frontmatter name == 注册名（改名 = 删除 + 新建，直接拒绝）
        description = extensions.unpack_skill_zip(skill_id, payload, row["name"])
    except SkillPackageError as exc:
        return _bad_skill(exc)
    await store.update_skill_description(skill_id, description, now_ts())
    request.app[KEY_PROVISIONING].schedule("auto")
    updated = await store.get_skill(skill_id)
    return web.json_response(
        {
            "id": updated["id"],
            "name": updated["name"],
            "description": updated["description"],
            "file_count": len(extensions.list_skill_files(skill_id)),
            "updated_at": updated["updated_at"],
        }
    )


async def delete_skill(request: web.Request) -> web.Response:
    """DELETE /api/skills/{id}：删除（目录 + 行；分发清理在下一轮同步）。"""
    skill_id = request.match_info["id"]
    store = request.app[KEY_STORE]
    deleted = await store.delete_skill(skill_id)
    if not deleted:
        return not_found(f"skill not found: {skill_id}")
    request.app[KEY_EXTENSIONS].delete_skill_dir(skill_id)
    request.app[KEY_PROVISIONING].schedule("auto")
    return web.Response(status=204)


def register_routes(app: web.Application) -> None:
    """Mount the skills routes (api.md §19)."""
    app.router.add_get("/api/skills", list_skills)
    app.router.add_post("/api/skills", create_skill)
    # 字面路由在 {id} 动态路由之前注册（aiohttp 按注册顺序匹配）
    app.router.add_put("/api/skills/{id}/skill-md", put_skill_md)
    app.router.add_get("/api/skills/{id}/content", get_skill_file)
    app.router.add_get("/api/skills/{id}", get_skill)
    app.router.add_put("/api/skills/{id}", replace_skill)
    app.router.add_delete("/api/skills/{id}", delete_skill)
