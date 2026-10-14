"""debug 缓存测试：probe 的本地 binding 存储（~/.conductor/baton/debug/）。"""

from pathlib import Path

from baton.debugcache import DebugCache, default_root


def test_default_root_honors_env(monkeypatch, tmp_path: Path) -> None:
    """BATON_HOME 环境变量可挪根目录（多环境与测试隔离）。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    assert default_root() == tmp_path / "baton"


def test_store_load_roundtrip(monkeypatch, tmp_path: Path) -> None:
    """写回后能读回；同 session 多 provider 共存。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    cache = DebugCache()
    cache.store("cs_1", "opencode", "sess_a")
    cache.store("cs_1", "other", "sess_b")
    assert cache.load("cs_1") == {"opencode": "sess_a", "other": "sess_b"}


def test_load_missing_session(monkeypatch, tmp_path: Path) -> None:
    """没有缓存的 session 返回空 dict（等价 binding 404）。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    assert DebugCache().load("cs_none") == {}


def test_clear(monkeypatch, tmp_path: Path) -> None:
    """--fresh 的 clear：删掉后回到空；再 clear 一次不报错。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    cache = DebugCache()
    cache.store("cs_1", "opencode", "sess_a")
    cache.clear("cs_1")
    assert cache.load("cs_1") == {}
    cache.clear("cs_1")


def test_corrupt_file_treated_as_empty(monkeypatch, tmp_path: Path) -> None:
    """缓存文件损坏按空处理（调试设施不炸正式流程）。"""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    cache = DebugCache()
    cache.store("cs_1", "opencode", "sess_a")
    path = tmp_path / "baton" / "debug" / "cs_1.json"
    path.write_text("不是 JSON", encoding="utf-8")
    assert cache.load("cs_1") == {}
