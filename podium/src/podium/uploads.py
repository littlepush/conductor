"""The storage lifecycle of attachment uploads (W11): the staging area, the ownership rewrite at publish, cascade deletion, and periodic cleanup.

The storage layout (pure file system, no database touches, keeping the
zero-schema-change principle):

    $PODIUM_HOME/uploads/
    ├── staging/<upload_id>/<original filename>     # upload staging (ownership undecided before publishing)
    └── sessions/<session_id>/<original filename>   # session ownership (same lifecycle as the session's records)

- Uploads (POST /api/uploads of api/uploads.py) always write into the staging
  area: the session does not exist yet before the first send (the design
  convention "POST /api/sessions only on the first send"), and the staging
  area lets draft attachments and existing-session attachments go through the
  same path;
- **The ownership rewrite at publish** (claim): the turn publish kernel
  (shared by simple and orchestrated turns, including queue dequeues), while
  resolving the block list, moves every file whose resource_link uri points
  into the staging area to ``uploads/sessions/<sid>/`` and rewrites the uri in
  the block to the final path. The turn row prompt_json, the messages, and the
  delivered blocks all consistently use the rewritten uri; the rewrite happens
  before the W3 attachment assembly (the attachment section references the
  final path). When a referenced staged file no longer exists (cleaned up by
  timeout or already taken by another session) -> raise StagingFileMissing
  (the API layer turns it into 400, the message names the file);
- **Cascade deletion**: DELETE /api/sessions/{sid} also removes the session's
  upload directory;
- **Staging cleanup**: entries whose creation is more than 24 hours old are
  deleted at startup and on a daily timer (judged by the directory mtime, no
  database registration).

Uploaded files are naturally compatible with the W3 assembly and the W6 file
endpoints: uploaded files live on the podium machine, baton / agents run on
the same machine as podium, and the file:// paths can be read directly — the
attachment delivery problem of remote server scenarios is solved along with
the upload endpoint.
"""

from __future__ import annotations

import os
import secrets
import shutil
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

# The per-file upload cap of 50 MiB (400 bad_request beyond it)
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
# The retention of a staging entry: cleaned up once the last write (= creation) is over 24 hours old
STAGING_MAX_AGE_SECONDS = 24 * 3600
# The check interval of the periodic cleanup: run once at startup, then every 24 hours
CLEANUP_INTERVAL_SECONDS = 24 * 3600


class StagingFileMissing(ValueError):
    """The staged attachment referenced at publish no longer exists (cleaned up by timeout or already taken by another session).

    The message names the file; the API layer turns it into 400 bad_request.
    """


class UploadNameConflict(RuntimeError):
    """The random suffixes for duplicate-name deduplication keep colliding (still conflicting after bounded retries).

    A 6-digit hexadecimal has over 16 million values and does not happen under
    a normal directory scale; when it really happens, the target directory is
    anomalous and the caller turns the error into a 500 — an existing
    attachment must never be silently overwritten (on POSIX, shutil.move
    silently overwrites an existing target).
    """


# The maximum retry count of the duplicate-name suffix (a value space of 16,777,216; the probability of 8 consecutive collisions is negligible)
NAME_RETRY_LIMIT = 8


def sanitize_filename(name: str) -> str:
    """Keep only the last segment of a file name (removing path separators, Windows backslashes included).

    A browser may put the full path of the file picker into the filename of
    Content-Disposition (historically IE sent ``C:\\fakepath\\notes.txt``);
    the filename parsed out of multipart only protects by segments, so take
    the last segment uniformly here and strip leading/trailing whitespace.
    """
    for sep in ("/", "\\"):
        name = name.rsplit(sep, 1)[-1]
    return name.strip()


def unique_name(name: str, taken: set[str]) -> str:
    """Append a short random suffix on a duplicate name (``stem-<6 hex digits>.extension``, the extension visible).

    The first occurrence is returned as-is; after a candidate is generated,
    check whether it still collides and retry on a collision (capped at
    NAME_RETRY_LIMIT times), raising UploadNameConflict when still colliding.
    taken is the set of names already occupied at the target location
    (multiple files of the same upload also deduplicate among themselves —
    they land in the same upload_id directory; on the session directory side
    it is taken from the directory listing, preventing overwriting of
    already-attached attachments).
    """
    if name not in taken:
        return name
    stem, suffix = os.path.splitext(name)
    for _ in range(NAME_RETRY_LIMIT):
        candidate = f"{stem}-{secrets.token_hex(3)}{suffix}"
        if candidate not in taken:
            return candidate
    raise UploadNameConflict(
        f"failed to generate a unique filename for {name!r} ({NAME_RETRY_LIMIT} consecutive attempts)"
    )


class UploadStore:
    """The upload storage (the staging + sessions directory trees, all derived by path)."""

    def __init__(self, home: Path) -> None:
        self._home = Path(home)

    @property
    def staging_dir(self) -> Path:
        """The staging area root directory (uploads/staging/)."""
        return self._home / "staging"

    @property
    def sessions_dir(self) -> Path:
        """The session ownership root directory (uploads/sessions/)."""
        return self._home / "sessions"

    def staging_path_from_uri(self, uri: str) -> Path | None:
        """When the uri points at a file inside this staging area -> the resolved absolute path; otherwise None.

        Only file:// (an empty host or localhost) whose resolution lands
        strictly inside the staging area is recognized — a constructed uri (an
        absolute path, path traversal, another scheme) is uniformly passed
        through as an ordinary file:// link, left to the W3 assembly and the
        agent's own read; this module never moves any file outside the staging
        area.
        """
        parsed = urlparse(uri)
        if parsed.scheme != "file" or parsed.netloc not in ("", "localhost"):
            return None
        try:
            root = self.staging_dir.resolve()
            target = Path(unquote(parsed.path)).resolve()
        except OSError:
            return None
        if not target.is_relative_to(root) or target == root:
            return None
        return target

    def claim(self, session_id: str, blocks: list[dict]) -> list[dict]:
        """The ownership rewrite at publish: staged attachments move into the session directory, and the uris in the blocks are rewritten to the final paths.

        Only resource_link blocks whose uri points into this staging area are
        processed; the other blocks (including other schemes and file:// links
        outside the staging area) are kept as-is. Returns the new list (the
        original list itself when nothing changed, consistent with the
        equivalence convention of textutil); raises StagingFileMissing when a
        referenced staged file no longer exists, and UploadNameConflict when
        the duplicate-name deduplication of the target directory keeps failing
        (the caller must call this method before any write, guaranteeing a
        failure lands no turn / message / job rows). Note that this method
        moves files block by block: when an error is raised mid-way, the
        earlier blocks have already moved into the session directory and become
        unreferenced leftovers (bounded, cleaned up with the session deletion;
        the reading is in api.md §15).
        """
        rewritten: list[dict] | None = None
        for index, block in enumerate(blocks):
            if not isinstance(block, dict) or block.get("type") != "resource_link":
                continue
            uri = block.get("uri")
            target = self.staging_path_from_uri(uri) if isinstance(uri, str) else None
            if target is None:
                continue
            if not target.is_file():
                raise StagingFileMissing(
                    f"referenced staged attachment does not exist: {target.name}"
                )
            dest_dir = self.sessions_dir / session_id
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest_name = unique_name(target.name, {p.name for p in dest_dir.iterdir()})
            dest = dest_dir / dest_name
            shutil.move(str(target), str(dest))
            # Remove the staging entry (the upload_id directory) once it is empty, keeping the staging area tidy
            self._prune_empty_dir(target.parent)
            if rewritten is None:
                rewritten = list(blocks)
            # Dict spread on purpose: extra fields (notably resource_link's name,
            # the original file name) must survive the uri rewrite — do not rebuild
            # the block from type + uri only.
            rewritten[index] = {**block, "uri": dest.resolve().as_uri()}
        return rewritten if rewritten is not None else blocks

    def remove_session_uploads(self, session_id: str) -> None:
        """Cascade deletion: remove the session's upload directory (a missing directory is the common case, skipped silently)."""
        shutil.rmtree(self.sessions_dir / session_id, ignore_errors=True)

    def cleanup_staging(
        self, *, now: float | None = None, max_age: float = STAGING_MAX_AGE_SECONDS
    ) -> int:
        """Delete staging entries whose last write is more than max_age seconds ago (judged by the upload_id directory mtime).

        No database registration: the directory mtime ≈ the creation time (the
        upload writes files immediately, the staging area only grows until the
        ownership rewrite empties and removes the whole directory). Returns the
        number of deleted entries.
        """
        cutoff = (time.time() if now is None else now) - max_age
        staging = self.staging_dir
        if not staging.is_dir():
            return 0
        removed = 0
        for entry in staging.iterdir():
            try:
                if not entry.is_dir() or entry.stat().st_mtime > cutoff:
                    continue
                shutil.rmtree(entry, ignore_errors=True)
                removed += 1
            except OSError:
                continue  # a single unreadable entry (a racy deletion / permissions) does not block the overall cleanup
        return removed

    @staticmethod
    def _prune_empty_dir(directory: Path) -> None:
        """Remove the directory once it is empty (a opportunistic optimization; a failure does not affect the publish main flow)."""
        try:
            if directory.is_dir() and not any(directory.iterdir()):
                directory.rmdir()
        except OSError:
            pass
