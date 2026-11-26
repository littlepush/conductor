"""Test debugcache module."""

from pathlib import Path

from baton.debugcache import DebugCache, default_root


def test_default_root_honors_env(monkeypatch, tmp_path: Path) -> None:
    """Test that default root honors env."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    assert default_root() == tmp_path / "baton"


def test_store_load_roundtrip(monkeypatch, tmp_path: Path) -> None:
    """Test that store load roundtrip."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    cache = DebugCache()
    cache.store("cs_1", "opencode", "sess_a")
    cache.store("cs_1", "other", "sess_b")
    assert cache.load("cs_1") == {"opencode": "sess_a", "other": "sess_b"}


def test_load_missing_session(monkeypatch, tmp_path: Path) -> None:
    """Test that load missing session."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    assert DebugCache().load("cs_none") == {}


def test_clear(monkeypatch, tmp_path: Path) -> None:
    """Test that clear."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    cache = DebugCache()
    cache.store("cs_1", "opencode", "sess_a")
    cache.clear("cs_1")
    assert cache.load("cs_1") == {}
    cache.clear("cs_1")


def test_corrupt_file_treated_as_empty(monkeypatch, tmp_path: Path) -> None:
    """Test that corrupt file treated as empty."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path))
    cache = DebugCache()
    cache.store("cs_1", "opencode", "sess_a")
    path = tmp_path / "baton" / "debug" / "cs_1.json"
    path.write_text("thorn linden orchid cliff JSON", encoding="utf-8")
    assert cache.load("cs_1") == {}
