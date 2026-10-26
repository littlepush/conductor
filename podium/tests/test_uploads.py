"""W11 上传存储生命周期单测（podium/uploads.py）。

覆盖：文件名清洗（去路径分隔符）、重名短随机后缀、暂存 uri 归属判定
（含路径穿越与域外链接的拒绝）、claim 归属重写（移动文件 + 三处一致的
uri 重写 + 调用方块不被改动 + 会话目录内重名去重 + 暂存目录清空移除）、
暂存缺失抛 StagingFileMissing（消息指名文件）、cleanup_staging 按目录
修改时间清理（构造过期目录断言）。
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
    """在暂存区落一个文件，返回路径。"""
    target = store.staging_dir / UPLOAD_ID / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return target


def staging_uri(store: UploadStore, name: str) -> str:
    return (store.staging_dir / UPLOAD_ID / name).resolve().as_uri()


# ---- 文件名清洗与重名后缀 ----


def test_sanitize_filename_keeps_last_segment() -> None:
    assert sanitize_filename("notes.txt") == "notes.txt"
    assert sanitize_filename("a/b/c.txt") == "c.txt"
    # 浏览器历史上会传完整路径（Windows 反斜杠形态）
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
    # 无扩展名：后缀直接追加在名字后面
    renamed_noext = unique_name("Makefile", {"Makefile"})
    assert renamed_noext.startswith("Makefile-")
    # 隐藏文件（.bashrc 按无扩展名处理，原样保留主干）
    renamed_hidden = unique_name(".bashrc", {".bashrc"})
    assert renamed_hidden.startswith(".bashrc-")


def test_unique_name_retries_when_candidate_collides(monkeypatch) -> None:
    """候选生成后仍撞名要重试，不能静默覆盖既有文件。"""
    import podium.uploads as uploads_mod

    outputs = iter(["aaaaaa", "bbbbbb"])
    monkeypatch.setattr(uploads_mod.secrets, "token_hex", lambda _n: next(outputs))
    renamed = unique_name("notes.txt", {"notes.txt", "notes-aaaaaa.txt"})
    assert renamed == "notes-bbbbbb.txt"


def test_unique_name_gives_up_after_bounded_retries(monkeypatch) -> None:
    """有界重试后仍撞名 → 抛 UploadNameConflict（报错，绝不静默覆盖）。"""
    import podium.uploads as uploads_mod

    monkeypatch.setattr(uploads_mod.secrets, "token_hex", lambda _n: "aaaaaa")
    with pytest.raises(UploadNameConflict, match="notes.txt"):
        unique_name("notes.txt", {"notes.txt", "notes-aaaaaa.txt"})


def test_claim_retries_when_session_dir_name_collides(tmp_path, monkeypatch) -> None:
    """会话目录已有同名附件：搬运目标追加随机后缀，不覆盖既有文件；
    候选仍撞名时重试（第一次发送留下的 notes.txt 与一次不走运的
    notes-aaaaaa.txt 都在目录里）。"""
    import podium.uploads as uploads_mod

    store = make_store(tmp_path)
    stage_file(store, "notes.txt", content="新附件".encode())
    session_dir = store.sessions_dir / "cs_s1"
    session_dir.mkdir(parents=True)
    (session_dir / "notes.txt").write_bytes("第一次的附件".encode())
    (session_dir / "notes-aaaaaa.txt").write_bytes("旧附件".encode())
    outputs = iter(["aaaaaa", "bbbbbb"])
    monkeypatch.setattr(uploads_mod.secrets, "token_hex", lambda _n: next(outputs))
    result = store.claim(
        "cs_s1", [{"type": "resource_link", "uri": staging_uri(store, "notes.txt")}]
    )
    # 既有文件均未被覆盖，新附件落在第二次候选上
    assert (session_dir / "notes.txt").read_bytes() == "第一次的附件".encode()
    assert (session_dir / "notes-aaaaaa.txt").read_bytes() == "旧附件".encode()
    assert (session_dir / "notes-bbbbbb.txt").read_bytes() == "新附件".encode()
    assert result[0]["uri"].endswith("/notes-bbbbbb.txt")


# ---- 暂存 uri 归属判定 ----


def test_staging_path_from_uri_accepts_staging_file(tmp_path) -> None:
    store = make_store(tmp_path)
    target = stage_file(store, "notes.txt")
    assert store.staging_path_from_uri(staging_uri(store, "notes.txt")) == target.resolve()


def test_staging_path_from_uri_rejects_foreign_targets(tmp_path) -> None:
    """域外链接（其他 file:// 路径、路径穿越、其他 scheme）一律不归属。"""
    store = make_store(tmp_path)
    assert store.staging_path_from_uri("file:///etc/passwd") is None
    traversal = (store.staging_dir / ".." / "sessions" / "x.txt").resolve().as_uri()
    assert store.staging_path_from_uri(traversal) is None
    assert store.staging_path_from_uri("https://example.com/notes.txt") is None
    # 指向暂存区根本身或子目录（不是具体文件）也拒绝
    assert store.staging_path_from_uri(store.staging_dir.resolve().as_uri()) is None


# ---- claim 归属重写 ----


def test_claim_moves_file_and_rewrites_uri(tmp_path) -> None:
    store = make_store(tmp_path)
    staged = stage_file(store, "notes.txt", content="附件内容".encode())
    blocks = [
        {"type": "resource_link", "uri": staging_uri(store, "notes.txt")},
        {"type": "text", "text": "读取附件"},
    ]
    result = store.claim("cs_s1", blocks)
    # 原列表与块不被改动（返回新列表）
    assert result is not blocks
    assert blocks[0]["uri"] == staging_uri(store, "notes.txt")
    # 文件移入会话目录，暂存条目（upload_id 目录）清空即移除
    dest = store.sessions_dir / "cs_s1" / "notes.txt"
    assert dest.read_bytes() == "附件内容".encode()
    assert not staged.exists()
    assert not (store.staging_dir / UPLOAD_ID).exists()
    # uri 重写为最终路径
    assert result[0] == {"type": "resource_link", "uri": dest.resolve().as_uri()}
    assert result[1] == blocks[1]
    # 再 claim 同一会话的新 turn：目录里已有同名文件 → 追加短随机后缀
    stage_file(store, "notes.txt", content="第二份".encode())
    result2 = store.claim(
        "cs_s1", [{"type": "resource_link", "uri": staging_uri(store, "notes.txt")}]
    )
    siblings = {p.name for p in (store.sessions_dir / "cs_s1").iterdir()}
    assert len(siblings) == 2
    assert "notes.txt" in siblings
    rewritten_name = siblings - {"notes.txt"}
    assert result2[0]["uri"].endswith(f"/{rewritten_name.pop()}")


def test_claim_ignores_non_staging_blocks(tmp_path) -> None:
    """非暂存 uri（其他 scheme、域外 file://、text 块）原样保留；
    无任何改动时返回原列表本身（等价性约定，与 textutil 一致）。"""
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
    # 失败不建会话目录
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
    # 还有一个刚被 utime 成旧时间、但目录里文件刚更新过的（mtime 以目录为准）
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
    """暂存区根目录不存在（从未上传）：清理是空操作，不报错。"""
    store = make_store(tmp_path)
    assert store.cleanup_staging() == 0
