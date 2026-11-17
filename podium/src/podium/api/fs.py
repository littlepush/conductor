"""The workdir file endpoints (W6, read-only): list directories and read file content.

- GET /api/sessions/{sid}/fs?path=<relative path>: list a directory (path omitted = the root);
- GET /api/sessions/{sid}/fs/content?path=<relative path>: read file content (text preview);
- GET /api/fs?path=<absolute or ~ path>: list a single level of directories on the
  server machine (directories only). Purpose: the S1 open-session workdir
  completion (listing real directories of the machine the server runs on);
- GET /api/fs/browse?workdir=<absolute or ~ path>&path=<relative path>: list a
  directory inside the given workdir (same response shape as the session
  listing, §13.1). Purpose: browse files by workdir without a session (the
  blank draft page has no session id yet, but a workdir was already chosen);
- GET /api/fs/content?workdir=…&path=…: read file content inside the given
  workdir (same response shape as the session content endpoint, §13.2);
- GET /api/sessions/{sid}/fs/raw?path=<relative path>: serve an image file's
  raw bytes (image extensions only, §13.7) — the data source for the file
  viewer's image preview (2026-11-06: image files in the drawer showed
  "binary file — preview unavailable" because the content endpoint returns
  a null content for binary files);
- GET /api/fs/raw?workdir=…&path=…: serve an image file's raw bytes inside
  the given workdir (the workdir companion of the session raw endpoint).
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
  binary=true the content is null (text preview only; image bytes are served
  separately by the raw endpoints above);
- Encoding: UTF-8 first; on decode failure fall back to latin-1 and report the
  encoding faithfully;
- Raw endpoints (§13.7): image extensions only (a fixed whitelist -> MIME
  type; anything else -> 400 bad_request), regular files only, responses
  carry ``Content-Security-Policy: default-src 'none'`` so an SVG opened as a
  document cannot run scripts.

Reading for paths outside the root (Issue #232, api.md §13.4): an agent's
tool_call target can be any absolute path on the server (outside the
workdir, e.g. temp screenshots under ~/.agents/tmp). Session endpoints still
reject escapes with 400 path_outside_workdir; the frontend opens such files
through the workdir-level endpoints below with the file's containing
directory as the browse root (any directory is accepted there, same
argument as §13.5 — /ws/terminal already gives a full shell under the same
auth).
"""

from __future__ import annotations

import asyncio
import os
import stat
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from aiohttp import web

from podium.api.errors import error_response, not_found
from podium.appkeys import KEY_DOWNLOAD_GRANTS, KEY_STORE, REQUEST_DOWNLOAD_PATH
from podium.downloads import issue_download_grant

# Single file read cap (same as the 2 MiB artifact cap; the preview scenario truncates without an error)
MAX_READ_BYTES = 2 * 1024 * 1024
# Binary sniffing window: a NUL byte within the first 8 KiB means binary
SNIFF_BYTES = 8 * 1024
# Single-level directory entry cap: beyond it the listing is truncated and the response is marked
MAX_LIST_ENTRIES = 2000
# Raw endpoint image whitelist (§13.7): extension -> MIME type. The raw
# endpoints serve images only — the drawer renders them as <img>, and serving
# arbitrary bytes (HTML/SVG as a document) would widen the exposure for no
# preview gain. Unknown extensions -> 400 bad_request.
IMAGE_MIME_TYPES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".ico": "image/x-icon",
    ".avif": "image/avif",
    ".svg": "image/svg+xml",
}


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


def _normalize_workdir(raw: str) -> Path:
    """Normalize a raw workdir string the same way session creation does (abspath + expanduser)."""
    return Path(os.path.abspath(os.path.expanduser(raw)))


async def _resolve_root_and_target(
    root_raw: str | None,
    root_source: Path,
    rel: str | None,
    outside_message: str,
) -> tuple[Path, Path] | web.Response:
    """Resolve a root directory and a relative target inside it (shared by session / workdir modes).

    Returns (root, target); any error is returned directly as an error response.
    """
    try:
        root = _resolve_in_root(root_source, None)
        target = _resolve_in_root(root, rel)
    except _OutsideWorkdir:
        return error_response(400, "path_outside_workdir", outside_message)
    except OSError:
        # The root directory itself is unreachable (deleted / no permission): treat as not found
        return not_found(f"workdir is not accessible: {root_raw or root_source}")
    return root, target


async def _resolve_target(request: web.Request) -> tuple[Path, Path] | web.Response:
    """The unified resolution of session -> root directory -> target path (404 / 400 also returned here).

    Returns (root, target); any error is returned directly as an error response.
    """
    session_id = request.match_info["session_id"]
    store = request.app[KEY_STORE]
    row = await store.get_session(session_id)
    if row is None:
        return not_found(f"session not found: {session_id}")
    workdir = row.get("default_workdir")
    if not workdir:
        return not_found("this session has no workdir")
    return await _resolve_root_and_target(
        workdir,
        Path(workdir),
        request.query.get("path"),
        "only relative paths inside the session workdir are allowed",
    )


def _list_dir_payload(root: Path, target: Path, rel: str) -> web.Response:
    """Build the directory listing response for a resolved (root, target) pair."""
    try:
        entries = _scan(target)
    except FileNotFoundError:
        return not_found(f"path not found: {rel}")
    except NotADirectoryError:
        return not_found(f"target is not a directory: {rel}")
    except PermissionError:
        return error_response(403, "forbidden", "no permission to read this directory")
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


def _read_content_payload(root: Path, target: Path, rel: str) -> web.Response:
    """Build the file content response for a resolved (root, target) pair."""
    try:
        st = target.stat()
    except FileNotFoundError:
        return not_found(f"path not found: {rel}")
    except NotADirectoryError:
        return not_found(f"target is not a file: {rel}")
    except PermissionError:
        return error_response(403, "forbidden", "no permission to read this file")
    if not stat.S_ISREG(st.st_mode):
        return not_found(f"target is not a regular file: {rel}")
    try:
        data, truncated = _read_bytes(target, MAX_READ_BYTES)
    except PermissionError:
        return error_response(403, "forbidden", "no permission to read this file")
    except OSError as exc:
        return error_response(500, "internal", f"failed to read the file: {exc}")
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


def _read_raw_payload(root: Path, target: Path, rel: str) -> web.Response:
    """Build the raw image response for a resolved (root, target) pair.

    Image extensions only (IMAGE_MIME_TYPES whitelist -> content type);
    anything else -> 400 bad_request. The bytes are read whole (same shape as
    the attachment serving in uploads.py); the CSP header keeps an SVG opened
    directly as a document from running scripts (the normal path renders the
    bytes through an <img> tag, where CSP does not apply and scripts never run).
    """
    try:
        st = target.stat()
    except FileNotFoundError:
        return not_found(f"path not found: {rel}")
    except NotADirectoryError:
        return not_found(f"target is not a file: {rel}")
    except PermissionError:
        return error_response(403, "forbidden", "no permission to read this file")
    if not stat.S_ISREG(st.st_mode):
        return not_found(f"target is not a regular file: {rel}")
    content_type = IMAGE_MIME_TYPES.get(target.suffix.lower())
    if content_type is None:
        return error_response(400, "bad_request", "only image files can be served as raw bytes")
    try:
        body = target.read_bytes()
    except PermissionError:
        return error_response(403, "forbidden", "no permission to read this file")
    except OSError as exc:
        return error_response(500, "internal", f"failed to read the file: {exc}")
    return web.Response(
        body=body,
        content_type=content_type,
        headers={
            "Content-Security-Policy": "default-src 'none'",
            "X-Content-Type-Options": "nosniff",
        },
    )


async def list_dir(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/fs: list a directory (hidden files included; directories first, same type sorted by name)."""
    resolved = await _resolve_target(request)
    if isinstance(resolved, web.Response):
        return resolved
    root, target = resolved
    return _list_dir_payload(root, target, request.query.get("path") or "")


async def read_content(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/fs/content: read file content (2 MiB truncation + binary sniffing)."""
    resolved = await _resolve_target(request)
    if isinstance(resolved, web.Response):
        return resolved
    root, target = resolved
    return _read_content_payload(root, target, request.query.get("path") or "")


async def read_raw(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/fs/raw: serve an image file's raw bytes (§13.7)."""
    resolved = await _resolve_target(request)
    if isinstance(resolved, web.Response):
        return resolved
    root, target = resolved
    return _read_raw_payload(root, target, request.query.get("path") or "")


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
        return not_found(f"path not found: {raw}")
    except NotADirectoryError:
        return not_found(f"target is not a directory: {raw}")
    except PermissionError:
        return error_response(403, "forbidden", "no permission to read this directory")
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


async def list_workdir_dir(request: web.Request) -> web.Response:
    """GET /api/fs/browse?workdir=<absolute or ~ path>&path=<relative path>: list a directory inside a workdir.

    The session-less companion of the session listing (§13.1): the blank draft
    page has no session id yet, but the workdir was already chosen, so the
    FILES drawer can browse by workdir directly. Response shape is identical
    to the session listing (path / parent relative to the workdir root, dirs
    first, hidden entries included, 2000-entry cap with truncated=true).
    Missing workdir parameter -> 400; missing / not a directory -> 404;
    PermissionError -> 403; escape from the workdir -> 400 path_outside_workdir.
    """
    raw = request.query.get("workdir") or ""
    if not raw:
        return error_response(400, "bad_request", "missing workdir parameter")
    root_source = _normalize_workdir(raw)
    rel = request.query.get("path") or ""
    resolved = await _resolve_root_and_target(
        raw, root_source, rel, "only relative paths inside this workdir are allowed"
    )
    if isinstance(resolved, web.Response):
        return resolved
    root, target = resolved
    return _list_dir_payload(root, target, rel)


async def read_workdir_content(request: web.Request) -> web.Response:
    """GET /api/fs/content?workdir=<absolute or ~ path>&path=<relative path>: read a file inside a workdir.

    The session-less companion of the session content endpoint (§13.2): same
    2 MiB truncation, same binary sniffing, same encoding fallback. Errors as
    in list_workdir_dir; non-regular files -> 404 not_found.
    """
    raw = request.query.get("workdir") or ""
    if not raw:
        return error_response(400, "bad_request", "missing workdir parameter")
    root_source = _normalize_workdir(raw)
    rel = request.query.get("path") or ""
    resolved = await _resolve_root_and_target(
        raw, root_source, rel, "only relative paths inside this workdir are allowed"
    )
    if isinstance(resolved, web.Response):
        return resolved
    root, target = resolved
    return _read_content_payload(root, target, rel)


async def read_workdir_raw(request: web.Request) -> web.Response:
    """GET /api/fs/raw?workdir=<absolute or ~ path>&path=<relative path>: serve an image file's raw bytes.

    The workdir companion of the session raw endpoint (§13.7): same image
    whitelist, same containment and error mapping as read_workdir_content;
    used by the blank draft page's file drawer (no session id yet).
    """
    raw = request.query.get("workdir") or ""
    if not raw:
        return error_response(400, "bad_request", "missing workdir parameter")
    root_source = _normalize_workdir(raw)
    rel = request.query.get("path") or ""
    resolved = await _resolve_root_and_target(
        raw, root_source, rel, "only relative paths inside this workdir are allowed"
    )
    if isinstance(resolved, web.Response):
        return resolved
    root, target = resolved
    return _read_raw_payload(root, target, rel)


async def download_file(request: web.Request) -> web.StreamResponse:
    """Download original bytes, for example GET /api/fs/download?workdir=~&path=a.zip."""
    if request.path == "/api/fs/download-file":
        target = request[REQUEST_DOWNLOAD_PATH]
        return await _send_download(request, target, target.name)
    if "session_id" in request.match_info:
        resolved = await _resolve_target(request)
    else:
        raw = request.query.get("workdir") or ""
        if not raw:
            return error_response(400, "bad_request", "missing workdir parameter")
        resolved = await _resolve_root_and_target(
            raw,
            _normalize_workdir(raw),
            request.query.get("path") or "",
            "only relative paths inside this workdir are allowed",
        )
    if isinstance(resolved, web.Response):
        return resolved
    _, target = resolved
    rel = request.query.get("path") or ""
    return await _send_download(request, target, rel)


async def _send_download(request: web.Request, target: Path, rel: str) -> web.StreamResponse:
    """Open a regular file, issue a grant or send bounded chunks to the browser."""
    try:
        if not stat.S_ISREG(target.stat().st_mode):
            return not_found(f"target is not a regular file: {rel}")
        source = await asyncio.to_thread(target.open, "rb")
    except (FileNotFoundError, NotADirectoryError):
        return not_found(f"path not found: {rel}")
    except PermissionError:
        return error_response(403, "forbidden", "no permission to read this file")
    try:
        if request.method == "POST":
            token = issue_download_grant(request.app, target)
            return web.json_response({"ticket": token}, headers={"Cache-Control": "no-store"})
        size = os.fstat(source.fileno()).st_size
        response = web.StreamResponse(
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Length": str(size),
                "Cache-Control": "no-store",
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(target.name, safe='')}",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'",
            }
        )
        await response.prepare(request)
        # Stream without preview decoding, truncation or compressed-sibling substitution.
        remaining = size
        while remaining:
            chunk = await asyncio.to_thread(source.read, min(remaining, 256 * 1024))
            if not chunk:
                raise OSError("file shortened during download")
            await response.write(chunk)
            remaining -= len(chunk)
        await response.write_eof()
        return response
    finally:
        source.close()


def register_routes(app: web.Application) -> None:
    """Mount the workdir file endpoints (/api/fs*, /api/sessions/{sid}/fs...)."""
    app[KEY_DOWNLOAD_GRANTS] = {}
    app.router.add_get("/api/fs/download-file", download_file, allow_head=False)
    app.router.add_post("/api/fs/download", download_file)
    app.router.add_post("/api/sessions/{session_id}/fs/download", download_file)
    app.router.add_get("/api/fs/download", download_file)
    app.router.add_get("/api/sessions/{session_id}/fs/download", download_file)
    app.router.add_get("/api/fs", list_server_dir)
    app.router.add_get("/api/fs/browse", list_workdir_dir)
    app.router.add_get("/api/fs/content", read_workdir_content)
    app.router.add_get("/api/fs/raw", read_workdir_raw)
    app.router.add_get("/api/sessions/{session_id}/fs", list_dir)
    app.router.add_get("/api/sessions/{session_id}/fs/content", read_content)
    app.router.add_get("/api/sessions/{session_id}/fs/raw", read_raw)
