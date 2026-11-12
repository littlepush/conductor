"""codex 登录探测测试（auth_probe="codex"）：auth.json 存在性判定。

只看「有没有」、不读凭据内容：存在 → 可用；缺失 / 目录不可读 → 未登录；
CODEX_HOME 环境变量指向临时目录做隔离。
"""

from pathlib import Path

import pytest

from baton.providers.codex.login import codex_home, probe_login


def _with_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    home = tmp_path / "codex-home"
    monkeypatch.setenv("CODEX_HOME", str(home))
    return home


def test_probe_login_when_auth_json_exists(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """auth.json 存在 → 可用（不读内容）。"""
    home = _with_home(monkeypatch, tmp_path)
    home.mkdir()
    (home / "auth.json").write_text('{"fake": true}', encoding="utf-8")
    ok, reason = probe_login()
    assert ok
    assert "auth.json" in reason


def test_probe_login_missing_auth_json(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """auth.json 缺失 → 未登录，说明里带目录与修复命令上下文。"""
    home = _with_home(monkeypatch, tmp_path)
    home.mkdir()
    ok, reason = probe_login()
    assert not ok
    assert str(home) in reason


def test_probe_login_missing_home_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """CODEX_HOME 目录整个不存在 → 未登录（不抛异常）。"""
    _with_home(monkeypatch, tmp_path)  # 目录不创建
    ok, _reason = probe_login()
    assert not ok


def test_codex_home_env_empty_falls_back_to_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CODEX_HOME 空串按未设置处理（回退缺省 ~/.codex）。"""
    monkeypatch.setenv("CODEX_HOME", "   ")
    assert codex_home() == Path("~/.codex").expanduser()
