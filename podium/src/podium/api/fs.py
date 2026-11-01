"""The workdir file endpoints (W6, read-only): list directories and read file content.

- GET /api/sessions/{sid}/fs?path=<relative path>: list a directory (path omitted = the root);
- GET /api/sessions/{sid}/fs/content?path=<relative path>: read file content (text preview);
- GET /api/fs?path=<absolute or ~ path>: list a single level of directories on the
  server machine (directories only). Purpose: the S1 open-session workdir
  completion (listing real directories of the machine the server runs on).
  The path is normalized with ``os.path.abspath(os.path.expanduser(path))`` —
  the exact same normalization used for a session workdir at creation time
  (metadata_service), so a completed path and a created workdir always mean
  the same directory. Directories only (hidden ones and symlinks pointing to
  directories included), sorted by name, a single level capped at 2000. No
  path containment: the endpoint is meant to browse the whole machine, and
  WS /ws/terminal already gives a full shell under the same auth, so this
  endpoint does not widen the exposure.

The session endpoints are nested under the session (the session is the
aggregate root); the root directory is the session default_workdir.

Security boundaries (all handled in this module):

- Path containment check: both the root directory and the requested path are
  resolved (following symlinks), and the resolved result must stay inside the
  root (the root itself included); otherwise -> 400 path_outside_workdir;
- Missing / wrong type -> 404 not_found; PermissionError -> 403 forbidden;
- Single file read cap of 2 MiB (same as the artifact cap); beyond that the
  content is truncated to the cap with truncated=true (no error in the preview scenario);
- Binary detection: a NUL byte within the first 8 KiB means binary; with
  binary=true the content is null (text preview only, no binary download);
- Encoding: UTF-8 first; on decode failure fall back to latin-1 and report the
  encoding faithfully.

The degradation reading for paths outside the root: an agent's tool_call
target can be any absolute path on the server (outside the workdir); such
paths are always rejected with 400 path_outside_workdir through these
endpoints, and the frontend greys out targets outside the root or does not
render them as clickable links.
"""

from __future__ import annotations

import os
import stat
from datetime import UTC, datetime
from pathlib import Path

from aiohttp import web

from podium.api.errors import error_response, not_found
from podium.appkeys import KEY_STORE

# Single file read cap (same as the 2 MiB artifact cap; the preview scenario truncates without an error)
MAX_READ_BYTES = 2 * 1024 * 1024
# Binary sniffing window: a NUL byte within the first 8 KiB means binary
SNIFF_BYTES = 8 * 1024
# Single-level directory entry cap: beyond it the listing is truncated and the response is marked
MAX_LIST_ENTRIES = 2000


class _OutsideWorkdir(Exception):
    """The resolved request path lands outside the session workdir (turned into 400 path_outside_workdir)."""


def _resolve_in_root(root: Path, rel: str | None) -> Path:
    """Resolve the requested relative path to an absolute path inside the root; raise _OutsideWorkdir on escape.

    Both the root directory and the requested path are resolved (following
    symlinks). An absolute request path escapes the root naturally through
    ``root / rel`` (pathlib replaces the whole path when joining an absolute
    path), and is_relative_to catches it uniformly.
    """
    root_resolved = root.resolve()
    if not rel:
        return root_resolved
    target = (root_resolved / rel).resolve()
    if not target.is_relative_to(root_resolved):
        raise _OutsideWorkdir
    return target


def _rel_to_root(root: Path, target: Path) -> str:
    """The posix path of the target relative to the root (an empty string for the root itself)."""
    if target == root:
        return ""
    return target.relative_to(root).as_posix()


def _mtime_iso(ts: float) -> str:
    """File modification time -> ISO 8601 UTC milliseconds (same format as the protocol ts field)."""
    dt = datetime.fromtimestamp(ts, tz=UTC)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _scan(target: Path) -> list[os.DirEntry]:
    """List a directory (a thin wrapper over os.scandir, easy to replace in tests).

    The returned DirEntry objects stay usable after scandir is closed (the
    name and stat are cached on the object).
    """
    with os.scandir(target) as it:
        return list(it)


def _read_bytes(target: Path, limit: int) -> tuple[bytes, bool]:
    """Read the first limit bytes of a file; returns (content, whether truncated)."""
    with target.open("rb") as f:
        data = f.read(limit + 1)
    return data[:limit], len(data) > limit


def _decode(data: bytes) -> tuple[str, str]:
    """Decode UTF-8 first; on failure fall back to latin-1 (latin-1 decodes any byte).

    Returns (the encoding label, the text).
    """
    try:
        return "utf-8", data.decode("utf-8")
    except UnicodeDecodeError:
        return "latin-1", data.decode("latin-1")


async def _resolve_target(request: web.Request) -> tuple[Path, Path] | web.Response:
    """The unified resolution of session -> root directory -> target path (404 / 400 also returned here).

    Returns (root, target); any error is returned directly as an error response.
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
        # The root directory itself is unreachable (deleted / no permission): treat as not found
        return not_found(f"工作目录不可访问：{workdir}")
    return root, target


async def list_dir(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/fs: list a directory (hidden files included; directories first, same type sorted by name)."""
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
            continue  # Unreadable entries such as dangling symlinks are skipped directly
        items.append(
            {
                "name": entry.name,
                "type": "dir" if is_dir else "file",
                "size": None if is_dir else st.st_size,
                "modified_at": _mtime_iso(st.st_mtime),
            }
        )
    # Directories first, same type sorted by name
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
    """GET /api/sessions/{sid}/fs/content: read file content (2 MiB truncation + binary sniffing)."""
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
        # Text preview only: binary content is not sent back, and no decoding label is attached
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


async def list_server_dir(request: web.Request) -> web.Response:
    """GET /api/fs: list one level of directories on the server machine (directories only).

    The purpose is the S1 workdir completion: candidates come from the real
    file system of the machine the server runs on, not from browser-local
    history. The normalization (abspath + expanduser) is the same one the
    session creation applies to workdir, so a completed path always opens as
    displayed. Missing / not a directory -> 404; PermissionError -> 403.
    """
    raw = request.query.get("path") or ""
    # 注意：os.path.expanduser("") 返回空串而不是家目录，缺省 / 空串必须显式按 ~ 处理
    target = Path(os.path.abspath(os.path.expanduser(raw or "~")))
    try:
        entries = _scan(target)
    except FileNotFoundError:
        return not_found(f"路径不存在：{raw}")
    except NotADirectoryError:
        return not_found(f"目标不是目录：{raw}")
    except PermissionError:
        return error_response(403, "forbidden", "没有权限读取该目录")
    names: list[str] = []
    mtimes: dict[str, float] = {}
    for entry in entries:
        try:
            if entry.is_dir():  # 跟随符号链接：指向目录的链接也计为目录
                names.append(entry.name)
                mtimes[entry.name] = entry.stat().st_mtime
        except OSError:
            continue  # 悬空链接等不可读条目直接跳过
    names.sort()
    truncated = len(names) > MAX_LIST_ENTRIES
    parent: str | None = os.path.dirname(str(target))
    if parent == str(target):  # 文件系统根（/）的上一级是自己，此时给 null
        parent = None
    return web.json_response(
        {
            "path": str(target),
            "parent": parent,
            "entries": [
                {
                    "name": name,
                    "type": "dir",
                    "size": None,
                    "modified_at": _mtime_iso(mtimes[name]),
                }
                for name in names[:MAX_LIST_ENTRIES]
            ],
            "truncated": truncated,
        }
    )


def register_routes(app: web.Application) -> None:
    """Mount the workdir file endpoints (/api/sessions/{sid}/fs... and /api/fs)."""
    app.router.add_get("/api/fs", list_server_dir)
    app.router.add_get("/api/sessions/{session_id}/fs", list_dir)
    app.router.add_get("/api/sessions/{session_id}/fs/content", read_content)
