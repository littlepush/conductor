"""The attachment upload endpoint (W11): POST /api/uploads.

multipart/form-data, multiple files in one request (the field name does not
matter; only parts carrying a file name count) -> 201
``{"items": [{"name", "size", "uri"}]}``. Files are written to
``$PODIUM_HOME/uploads/staging/<upload_id>/`` (the staging area; ownership
undecided before publishing); the returned uri is the data source from which
the frontend builds the resource_link blocks, and publishing attributes them
to the session directory via ``uploads.UploadStore.claim`` while rewriting the
uri in the blocks to the final path (see podium/uploads.py and api.md §15).

- Single file cap 50 MiB (beyond it 400 bad_request naming the file; the whole
  request is rejected together and the already written staging files are
  cleaned up — the response carries no uri, leaving one would be an orphan);
- The file name keeps only the last segment (path separators stripped); a
  duplicate name gets a short random suffix appended;
- Auth follows the public API policy (handled uniformly by the access_control
  middleware; this module does not treat it specially).
"""

from __future__ import annotations

import logging
import mimetypes
import shutil
from pathlib import Path
from urllib.parse import unquote

from aiohttp import web

from podium.api.errors import bad_request, not_found
from podium.appkeys import KEY_CONFIG
from podium.ids import new_upload_id
from podium.uploads import (
    MAX_UPLOAD_BYTES,
    UploadNameConflict,
    UploadStore,
    sanitize_filename,
    unique_name,
)

logger = logging.getLogger("podium.api.uploads")


class _BadFileName(Exception):
    """The file name is empty after stripping the path (turned into 400 bad_request)."""

    def __init__(self, raw: str) -> None:
        self.raw = raw


class _FileTooLarge(Exception):
    """A single file exceeds the 50 MiB cap (turned into 400 bad_request)."""

    def __init__(self, name: str) -> None:
        self.name = name


async def create_upload(request: web.Request) -> web.Response:
    """POST /api/uploads: multipart multi-file upload -> the staging area (201)."""
    if request.content_type != "multipart/form-data":
        return bad_request(
            "request must be multipart/form-data (multiple files can be uploaded at once)"
        )
    store = UploadStore(Path(request.app[KEY_CONFIG].home) / "uploads")
    upload_id = new_upload_id()
    target_dir = store.staging_dir / upload_id
    items: list[dict] = []
    taken: set[str] = set()
    try:
        reader = await request.multipart()
        async for part in reader:
            filename = getattr(part, "filename", None)
            if not filename:
                continue  # Ordinary form fields (no file name) are skipped directly
            # Some clients (aiohttp etc.) percent-encode the file name into
            # Content-Disposition; decode first, then sanitize. An original
            # file name (straight from a browser / curl) containing no %XX
            # sequence comes out of unquote unchanged
            name = sanitize_filename(unquote(filename))
            if not name:
                raise _BadFileName(filename)
            name = unique_name(name, taken)
            target_dir.mkdir(parents=True, exist_ok=True)
            path = target_dir / name
            size = await _save_part(part, path)
            taken.add(name)
            items.append({"name": name, "size": size, "uri": path.resolve().as_uri()})
    except _FileTooLarge as exc:
        shutil.rmtree(target_dir, ignore_errors=True)
        return bad_request(
            f"file exceeds the {MAX_UPLOAD_BYTES // (1024 * 1024)} MiB limit: {exc.name}"
        )
    except _BadFileName as exc:
        shutil.rmtree(target_dir, ignore_errors=True)
        return bad_request(f"invalid file name (empty after removing the path): {exc.raw!r}")
    except UploadNameConflict as exc:
        # The duplicate-name deduplication within the staging directory keeps failing (an anomalous directory, not a problem of the request itself)
        shutil.rmtree(target_dir, ignore_errors=True)
        logger.error("%s", exc)
        return web.json_response({"error": {"code": "internal", "message": str(exc)}}, status=500)
    except Exception as exc:
        # Parse-time exceptions uniformly become 400: aiohttp raises ValueError
        # on a malformed boundary / a truncated body, and any other unforeseen
        # type is likewise treated as a malformed client request; the log
        # keeps a trace (with the exception type) so a programming error does
        # not vanish silently
        shutil.rmtree(target_dir, ignore_errors=True)
        logger.warning("multipart parsing failed (%s): %s", type(exc).__name__, exc)
        return bad_request(f"multipart parsing failed: {exc}")
    if not items:
        return bad_request(
            "no files received (multipart needs at least one field with a file name)"
        )
    return web.json_response({"items": items}, status=201)


async def _save_part(part: web.BodyPartReader, path: Path) -> int:
    """Write the chunked stream to path and count the bytes; raise _FileTooLarge immediately beyond the cap (the caller cleans up the leftover)."""
    size = 0
    with path.open("wb") as f:
        while True:
            chunk = await part.read_chunk()
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_UPLOAD_BYTES:
                raise _FileTooLarge(path.name)
            f.write(chunk)
    return size


async def get_attachment(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/attachments/{name}: the attachment bytes (2026-11-04).

    The web message area renders image attachments (resource_link blocks after
    the publish rewrite) as clickable thumbnails; this endpoint serves the
    stored bytes so the drawer can preview them (img src via blob). The name
    is the last segment of the rewritten resource_link uri.

    - The name must be a single path segment: separators and dot segments are
      uniformly treated as not found (no directory resolution attempted);
    - The file is resolved (following symlinks) and must stay inside this
      session's ownership directory (uploads/sessions/<sid>/); missing ->
      404 not_found;
    - Content-Type is guessed from the extension (images render inline in the
      web drawer; unknown extensions fall back to application/octet-stream);
    - Auth follows the public API policy (handled uniformly by the
      access_control middleware; this module does not treat it specially).
    """
    session_id = request.match_info["session_id"]
    name = request.match_info["name"]
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        return not_found("attachment not found")
    store = UploadStore(Path(request.app[KEY_CONFIG].home) / "uploads")
    root = (store.sessions_dir / session_id).resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return not_found("attachment not found")
    content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    return web.Response(body=path.read_bytes(), content_type=content_type)


def register_routes(app: web.Application) -> None:
    """Mount the upload routes (/api/uploads, session attachment bytes)."""
    app.router.add_post("/api/uploads", create_upload)
    app.router.add_get("/api/sessions/{session_id}/attachments/{name}", get_attachment)
