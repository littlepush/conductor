"""W11 upload storage lifecycle unit tests (podium/uploads.py).

Covers: file-name cleaning (path separators stripped), duplicate-name short random suffix, staging uri
ownership judgment (including path-traversal and out-of-domain link rejection), claim ownership rewrite
(moving the file + consistent uri rewrites in three places + caller blocks untouched + duplicate-name
dedup inside the session directory + staging directory removed once emptied), StagingFileMissing raised
for missing staging (the message names the file), cleanup_staging by directory mtime (an expired directory
is constructed and asserted).
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from podium.uploads import (
    STAGING_MAX_AGE_SECONDS,
    StagingFileMissing,
    UploadNameConflict,
    UploadStore,
    sanitize_filename,
    unique_name,
)

UPLOAD_ID = "up_test0001"


def make_store(tmp_path: Path) -> UploadStore:
    return UploadStore(tmp_path / "uploads")


def stage_file(store: UploadStore, name: str, content: bytes = b"hello") -> Path:
    """Drop a file into the staging area; returns the path."""
    target = store.staging_dir / UPLOAD_ID / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def staging_uri(store: UploadStore, name: str) -> str:
    return (store.staging_dir / UPLOAD_ID / name).resolve().as_uri()


# ---- file-name cleaning and duplicate suffixes ----


def test_sanitize_filename_keeps_last_segment() -> None:
    assert sanitize_filename("notes.txt") == "notes.txt"
    assert sanitize_filename("a/b/c.txt") == "c.txt"
    # browsers used to send the full path (Windows backslash form)
    assert sanitize_filename("C:\\fakepath\\notes.txt") == "notes.txt"
    assert sanitize_filename("  x.txt  ") == "x.txt"


def test_unique_name_appends_short_suffix() -> None:
    taken: set[str] = set()
    assert unique_name("notes.txt", taken) == "notes.txt"
    taken.add("notes.txt")
    renamed = unique_name("notes.txt", taken)
    assert renamed != "notes.txt"
    assert renamed.startswith("notes-")
    assert renamed.endswith(".txt")
    # no extension: the suffix is appended directly after the name
    renamed_noext = unique_name("Makefile", {"Makefile"})
    assert renamed_noext.startswith("Makefile-")
    # hidden files (.bashrc treated as extensionless, the stem kept as-is)
    renamed_hidden = unique_name(".bashrc", {".bashrc"})
    assert renamed_hidden.startswith(".bashrc-")


def test_unique_name_retries_when_candidate_collides(monkeypatch) -> None:
    """A candidate still colliding after generation must be retried; an existing file is never silently overwritten."""
    import podium.uploads as uploads_mod

    outputs = iter(["aaaaaa", "bbbbbb"])
    monkeypatch.setattr(uploads_mod.secrets, "token_hex", lambda _n: next(outputs))
    renamed = unique_name("notes.txt", {"notes.txt", "notes-aaaaaa.txt"})
    assert renamed == "notes-bbbbbb.txt"


def test_unique_name_gives_up_after_bounded_retries(monkeypatch) -> None:
    """Still colliding after bounded retries -> raises UploadNameConflict (an error, never a silent overwrite)."""
    import podium.uploads as uploads_mod

    monkeypatch.setattr(uploads_mod.secrets, "token_hex", lambda _n: "aaaaaa")
    with pytest.raises(UploadNameConflict, match="notes.txt"):
        unique_name("notes.txt", {"notes.txt", "notes-aaaaaa.txt"})


def test_claim_retries_when_session_dir_name_collides(tmp_path, monkeypatch) -> None:
    """A same-named attachment already in the session directory: the move target gets a random suffix and the
    existing file is not overwritten; a colliding candidate is retried (both the notes.txt left by the first
    send and an unlucky notes-aaaaaa.txt are already in the directory)."""
    import podium.uploads as uploads_mod

    store = make_store(tmp_path)
    stage_file(store, "notes.txt", content=b"new attachment")
    session_dir = store.sessions_dir / "cs_s1"
    session_dir.mkdir(parents=True)
    (session_dir / "notes.txt").write_bytes(b"cloud elm ash cliff")
    (session_dir / "notes-aaaaaa.txt").write_bytes(b"old attachment")
    outputs = iter(["aaaaaa", "bbbbbb"])
    monkeypatch.setattr(uploads_mod.secrets, "token_hex", lambda _n: next(outputs))
    result = store.claim(
        "cs_s1",
        [{"type": "resource_link", "uri": staging_uri(store, "notes.txt"), "name": "notes.txt"}],
    )
    # no existing file was overwritten; the new attachment lands on the second candidate
    assert (session_dir / "notes.txt").read_bytes() == b"cloud elm ash cliff"
    assert (session_dir / "notes-aaaaaa.txt").read_bytes() == b"old attachment"
    assert (session_dir / "notes-bbbbbb.txt").read_bytes() == b"new attachment"
    assert result[0]["uri"].endswith("/notes-bbbbbb.txt")
    # the name field (the original file name) survives the uri rewrite
    assert result[0]["name"] == "notes.txt"


# ---- staging uri ownership judgment ----


def test_staging_path_from_uri_accepts_staging_file(tmp_path) -> None:
    store = make_store(tmp_path)
    target = stage_file(store, "notes.txt")
    assert store.staging_path_from_uri(staging_uri(store, "notes.txt")) == target.resolve()


def test_staging_path_from_uri_rejects_foreign_targets(tmp_path) -> None:
    """Out-of-domain links (other file:// paths, path traversal, other schemes) are never owned."""
    store = make_store(tmp_path)
    assert store.staging_path_from_uri("file:///etc/passwd") is None
    traversal = (store.staging_dir / ".." / "sessions" / "x.txt").resolve().as_uri()
    assert store.staging_path_from_uri(traversal) is None
    assert store.staging_path_from_uri("https://example.com/notes.txt") is None
    # pointing at the staging root itself or a subdirectory (not a concrete file) is also rejected
    assert store.staging_path_from_uri(store.staging_dir.resolve().as_uri()) is None


# ---- claim ownership rewrite ----


def test_claim_moves_file_and_rewrites_uri(tmp_path) -> None:
    store = make_store(tmp_path)
    staged = stage_file(store, "notes.txt", content=b"attachment content")
    blocks = [
        {"type": "resource_link", "uri": staging_uri(store, "notes.txt"), "name": "notes.txt"},
        {"type": "text", "text": "read attachment"},
    ]
    result = store.claim("cs_s1", blocks)
    # the original list and blocks are untouched (a new list is returned)
    assert result is not blocks
    assert blocks[0]["uri"] == staging_uri(store, "notes.txt")
    # the file moves into the session directory, and the staging entry (the upload_id directory) is removed once emptied
    dest = store.sessions_dir / "cs_s1" / "notes.txt"
    assert dest.read_bytes() == b"attachment content"
    assert not staged.exists()
    assert not (store.staging_dir / UPLOAD_ID).exists()
    # the uri is rewritten to the final path; the name field (the original file
    # name) is kept as-is — the dict spread must not drop extra fields
    assert result[0] == {
        "type": "resource_link",
        "uri": dest.resolve().as_uri(),
        "name": "notes.txt",
    }
    assert result[1] == blocks[1]
    # claiming a new turn of the same session again: a same-named file already in the directory -> append a short random suffix
    stage_file(store, "notes.txt", content=b"teal lake mist olive")
    result2 = store.claim(
        "cs_s1",
        [{"type": "resource_link", "uri": staging_uri(store, "notes.txt"), "name": "notes.txt"}],
    )
    siblings = {p.name for p in (store.sessions_dir / "cs_s1").iterdir()}
    assert len(siblings) == 2
    assert "notes.txt" in siblings
    rewritten_name = siblings - {"notes.txt"}
    assert result2[0]["uri"].endswith(f"/{rewritten_name.pop()}")


def test_claim_ignores_non_staging_blocks(tmp_path) -> None:
    """Non-staging uris (other schemes, out-of-domain file://, text blocks) are kept as-is;
    when nothing changed, the original list itself is returned (the equivalence convention, same as textutil)."""
    store = make_store(tmp_path)
    blocks = [
        {"type": "resource_link", "uri": "file:///abs/path/to/local.txt"},
        {"type": "resource_link", "uri": "https://example.com/x.txt"},
        {"type": "text", "text": "hi"},
    ]
    assert store.claim("cs_s1", blocks) is blocks


def test_claim_missing_staging_file_raises(tmp_path) -> None:
    store = make_store(tmp_path)
    blocks = [{"type": "resource_link", "uri": staging_uri(store, "ghost.txt")}]
    with pytest.raises(StagingFileMissing, match="ghost.txt"):
        store.claim("cs_s1", blocks)
    # a failure does not create the session directory
    assert not store.sessions_dir.exists()


# ---- cleanup_staging ----


def test_cleanup_staging_removes_expired_entries(tmp_path) -> None:
    store = make_store(tmp_path)
    fresh = stage_file(store, "fresh.txt")
    expired_target = store.staging_dir / "up_expired" / "old.txt"
    expired_target.parent.mkdir(parents=True, exist_ok=True)
    expired_target.write_bytes(b"old")
    old_mtime = time.time() - (STAGING_MAX_AGE_SECONDS + 3600)
    os.utime(expired_target.parent, (old_mtime, old_mtime))
    # plus one whose mtime was just aged with utime but whose file was updated recently (mtime is judged by the directory)
    removed = store.cleanup_staging()
    assert removed == 1
    assert not (store.staging_dir / "up_expired").exists()
    assert fresh.exists()


def test_cleanup_staging_skips_fresh_entries(tmp_path) -> None:
    store = make_store(tmp_path)
    stage_file(store, "fresh.txt")
    assert store.cleanup_staging() == 0
    assert (store.staging_dir / UPLOAD_ID / "fresh.txt").exists()


def test_cleanup_staging_without_root(tmp_path) -> None:
    """The staging root does not exist (nothing ever uploaded): cleanup is a no-op and does not raise."""
    store = make_store(tmp_path)
    assert store.cleanup_staging() == 0
