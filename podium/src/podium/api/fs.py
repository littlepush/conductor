"""workdir 文件接口（W6，只读）：列目录与读文件内容。

- GET /api/sessions/{sid}/fs?path=<相对路径>：列目录（path 缺省 = 根）；
- GET /api/sessions/{sid}/fs/content?path=<相对路径>：读文件内容（文本预览）。

端点嵌套在会话下（session 是聚合根），根目录 = 会话 default_workdir。

安全边界（统一在本模块处理）：

- 路径包含校验：根目录与请求路径都 resolve（跟随符号链接），解析结果
  必须在根目录内（含根本身），越界 → 400 path_outside_workdir；
- 不存在 / 目标类型不符 → 404 not_found；PermissionError → 403 forbidden；
- 单文件读取上限 2 MiB（与产物上限一致），超出截断到上限且
  truncated=true（预览场景不报错）；
- 二进制检测：前 8 KiB 含 NUL 字节判定为 binary；binary=true 时 content
  为 null（只做文本预览，不提供二进制下载）；
- 编码以 UTF-8 优先，解码失败按 latin-1 备用解码并如实标注 encoding。

根外目标路径的降级口径：agent 的 tool_call 目标可以是服务器上任意绝对
路径（workdir 之外），这类路径经本接口访问一律被 400 path_outside_workdir
拒绝；前端对根外目标置灰或不渲染为可点链接。
"""

from __future__ import annotations

import os
import stat
from datetime import UTC, datetime
from pathlib import Path

from aiohttp import web

from podium.api.errors import error_response, not_found
from podium.appkeys import KEY_STORE

# 单文件读取上限（与产物 2 MiB 上限一致；预览场景截断不报错）
MAX_READ_BYTES = 2 * 1024 * 1024
# 二进制嗅探窗口：前 8 KiB 含 NUL 字节即判定为二进制
SNIFF_BYTES = 8 * 1024
# 单层目录条目上限：超出如实截断并在响应里标注
MAX_LIST_ENTRIES = 2000


class _OutsideWorkdir(Exception):
    """请求路径解析后落在会话工作目录之外（转 400 path_outside_workdir）。"""


def _resolve_in_root(root: Path, rel: str | None) -> Path:
    """把请求相对路径解析为根目录内的绝对路径；越界抛 _OutsideWorkdir。

    根目录与请求路径都 resolve（跟随符号链接）。绝对路径请求经
    ``root / rel`` 天然逃出根目录（pathlib 拼接绝对路径直接替换），由
    is_relative_to 统一拦下。
    """
    root_resolved = root.resolve()
    if not rel:
        return root_resolved
    target = (root_resolved / rel).resolve()
    if not target.is_relative_to(root_resolved):
        raise _OutsideWorkdir
    return target


def _rel_to_root(root: Path, target: Path) -> str:
    """目标相对根目录的 posix 路径（根本身返回空串）。"""
    if target == root:
        return ""
    return target.relative_to(root).as_posix()


def _mtime_iso(ts: float) -> str:
    """文件修改时间 → ISO 8601 UTC 毫秒（与协议 ts 字段同格式）。"""
    dt = datetime.fromtimestamp(ts, tz=UTC)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _scan(target: Path) -> list[os.DirEntry]:
    """列目录（os.scandir 的薄封装，便于测试替换）。

    返回的 DirEntry 在 scandir 关闭后仍可用（名字与 stat 已缓存在对象上）。
    """
    with os.scandir(target) as it:
        return list(it)


def _read_bytes(target: Path, limit: int) -> tuple[bytes, bool]:
    """读文件前 limit 字节，返回 (内容, 是否被截断)。"""
    with target.open("rb") as f:
        data = f.read(limit + 1)
    return data[:limit], len(data) > limit


def _decode(data: bytes) -> tuple[str, str]:
    """按 UTF-8 优先解码；失败按 latin-1 备用解码（latin-1 对任意字节都有解）。

    返回 (encoding 标注, 文本)。
    """
    try:
        return "utf-8", data.decode("utf-8")
    except UnicodeDecodeError:
        return "latin-1", data.decode("latin-1")


async def _resolve_target(request: web.Request) -> tuple[Path, Path] | web.Response:
    """会话 → 根目录 → 目标路径的统一解析（404 / 400 也在这里返回）。

    返回 (根目录, 目标)；任何错误直接返回错误响应。
    """
    session_id = request.match_info["session_id"]
    store = request.app[KEY_STORE]
    row = await store.get_session(session_id)
    if row is None:
        return not_found(f"session 不存在：{session_id}")
    workdir = row.get("default_workdir")
    if not workdir:
        return not_found("该会话没有工作目录")
    try:
        root = _resolve_in_root(Path(workdir), None)
        target = _resolve_in_root(root, request.query.get("path"))
    except _OutsideWorkdir:
        return error_response(
            400,
            "path_outside_workdir",
            "只允许会话工作目录内的相对路径",
        )
    except OSError:
        # 根目录本身不可达（被删 / 权限）：按不存在处理
        return not_found(f"工作目录不可访问：{workdir}")
    return root, target


async def list_dir(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/fs：列目录（含隐藏文件，目录在前、同类型按名称排序）。"""
    resolved = await _resolve_target(request)
    if isinstance(resolved, web.Response):
        return resolved
    root, target = resolved
    rel = request.query.get("path") or ""
    try:
        entries = _scan(target)
    except FileNotFoundError:
        return not_found(f"路径不存在：{rel}")
    except NotADirectoryError:
        return not_found(f"目标不是目录：{rel}")
    except PermissionError:
        return error_response(403, "forbidden", "没有权限读取该目录")
    items: list[dict] = []
    for entry in entries:
        try:
            st = entry.stat()
            is_dir = entry.is_dir()
        except OSError:
            continue  # 悬空符号链接等读不动的条目直接跳过
        items.append(
            {
                "name": entry.name,
                "type": "dir" if is_dir else "file",
                "size": None if is_dir else st.st_size,
                "modified_at": _mtime_iso(st.st_mtime),
            }
        )
    # 目录在前、同类型按名称排序
    items.sort(key=lambda item: (0 if item["type"] == "dir" else 1, item["name"]))
    truncated = len(items) > MAX_LIST_ENTRIES
    return web.json_response(
        {
            "path": _rel_to_root(root, target),
            "parent": None if target == root else _rel_to_root(root, target.parent),
            "entries": items[:MAX_LIST_ENTRIES],
            "truncated": truncated,
        }
    )


async def read_content(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/fs/content：读文件内容（2 MiB 截断 + 二进制嗅探）。"""
    resolved = await _resolve_target(request)
    if isinstance(resolved, web.Response):
        return resolved
    root, target = resolved
    rel = request.query.get("path") or ""
    try:
        st = target.stat()
    except FileNotFoundError:
        return not_found(f"路径不存在：{rel}")
    except NotADirectoryError:
        return not_found(f"目标不是文件：{rel}")
    except PermissionError:
        return error_response(403, "forbidden", "没有权限读取该文件")
    if not stat.S_ISREG(st.st_mode):
        return not_found(f"目标不是普通文件：{rel}")
    try:
        data, truncated = _read_bytes(target, MAX_READ_BYTES)
    except PermissionError:
        return error_response(403, "forbidden", "没有权限读取该文件")
    except OSError as exc:
        return error_response(500, "internal", f"读取文件失败：{exc}")
    binary = b"\x00" in data[:SNIFF_BYTES]
    if binary:
        # 只做文本预览：二进制不回传内容，也不做解码标注
        encoding: str | None = None
        content: str | None = None
        lines = 0
    else:
        encoding, content = _decode(data)
        lines = len(content.splitlines())
    return web.json_response(
        {
            "path": _rel_to_root(root, target),
            "name": target.name,
            "size": st.st_size,
            "binary": binary,
            "encoding": encoding,
            "lines": lines,
            "truncated": truncated,
            "content": content,
        }
    )


def register_routes(app: web.Application) -> None:
    """挂 workdir 文件接口路由（/api/sessions/{sid}/fs…）。"""
    app.router.add_get("/api/sessions/{session_id}/fs", list_dir)
    app.router.add_get("/api/sessions/{session_id}/fs/content", read_content)
