"""kimi 登录态离线探测（kimi_login.probe_login）与 probe_install 接线测试。

全部用例通过 monkeypatch KIMI_CODE_HOME 指向临时目录隔离，不碰真实
`~/.kimi-code`。判据对应设计 D3：credentials/*.json 或 api_key 非空的
自定义 provider 即可用；managed 条目空密钥不算（v2 判据修正）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from baton.catalog import ProviderEntry, StartupCheckError
from baton.providers.kimi_login import probe_login
from baton.providers.registry import probe_install


def _entry(command: str, auth_probe: str | None = "kimi") -> ProviderEntry:
    return ProviderEntry(
        name="kimi",
        mode="acp",
        command=command,
        args=["acp"],
        auth_probe=auth_probe,
    )


def _set_home(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    monkeypatch.setenv("KIMI_CODE_HOME", str(home))


def _installed_command(tmp_path: Path) -> str:
    """造一个真实存在的可执行文件绝对路径（check_install 走文件存在性）。"""
    exe = tmp_path / "kimi-bin"
    exe.write_text("#!/bin/sh\n", encoding="utf-8")
    exe.chmod(0o755)
    return str(exe)


# ---- probe_login 判据（用例 ①—⑤）----


def test_empty_home_means_not_logged_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """① 目录为空 → 未登录。"""
    _set_home(monkeypatch, tmp_path)
    logged_in, _ = probe_login()
    assert logged_in is False


def test_credentials_json_means_logged_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """② credentials/*.json 存在 → 已登录。"""
    _set_home(monkeypatch, tmp_path)
    (tmp_path / "credentials").mkdir()
    (tmp_path / "credentials" / "kimi-code.json").write_text("{}", encoding="utf-8")
    logged_in, reason = probe_login()
    assert logged_in is True
    assert "credentials" in reason


def test_credentials_subdirectory_named_json_not_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """②-防回归：credentials 下名为 `*.json` 的目录不算凭据，仍按未登录。
    glob 只按名字匹配，必须过滤掉目录，只认真实文件。"""
    _set_home(monkeypatch, tmp_path)
    decoy = tmp_path / "credentials" / "kimi-code.json"
    decoy.mkdir(parents=True)
    logged_in, _ = probe_login()
    assert logged_in is False


def test_provider_with_api_key_means_usable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """③ `[providers.*]` 且 api_key 非空 → 可用。"""
    _set_home(monkeypatch, tmp_path)
    (tmp_path / "config.toml").write_text(
        '[providers."custom-x"]\napi_key = "sk-test"\n', encoding="utf-8"
    )
    logged_in, reason = probe_login()
    assert logged_in is True
    assert "custom-x" in reason


def test_managed_empty_api_key_not_usable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """④ managed 条目 api_key 为空 → 不算可用（v2 判据修正防回归）。"""
    _set_home(monkeypatch, tmp_path)
    (tmp_path / "config.toml").write_text(
        '[providers."managed:kimi-code"]\napi_key = ""\n', encoding="utf-8"
    )
    logged_in, _ = probe_login()
    assert logged_in is False


def test_bad_config_toml_means_not_logged_in(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⑤ 坏 config.toml → 按未登录，不抛异常。"""
    _set_home(monkeypatch, tmp_path)
    (tmp_path / "config.toml").write_text("not [valid toml", encoding="utf-8")
    logged_in, _ = probe_login()
    assert logged_in is False


# ---- probe_install 接线（用例 ⑥—⑦）----


def test_probe_install_not_logged_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """⑥-1 命令可达但未登录 → 不可用，原因提示先运行 kimi login。"""
    _set_home(monkeypatch, tmp_path)
    result = probe_install(_entry(_installed_command(tmp_path)))
    assert result.ok is False
    assert "not logged in" in result.detail
    assert "kimi login" in result.detail


def test_probe_install_logged_in_reports_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⑥-2 命令可达且已登录 → 可用，detail 为命令路径。"""
    _set_home(monkeypatch, tmp_path)
    (tmp_path / "credentials").mkdir()
    (tmp_path / "credentials" / "kimi-code.json").write_text("{}", encoding="utf-8")
    command = _installed_command(tmp_path)
    result = probe_install(_entry(command))
    assert result.ok is True
    assert result.detail == command


def test_probe_install_missing_command_takes_priority(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⑥-3 命令缺失优先报缺失，不做登录探测。"""
    _set_home(monkeypatch, tmp_path)
    result = probe_install(_entry("no-such-kimi-command-xyz"))
    assert result.ok is False
    assert "cannot find the command" in result.detail


def test_probe_install_unknown_auth_probe_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """未知 auth_probe 值 → StartupCheckError（catalog 由我们维护，防御校验）。"""
    _set_home(monkeypatch, tmp_path)
    with pytest.raises(StartupCheckError, match="auth_probe"):
        probe_install(_entry(_installed_command(tmp_path), auth_probe="nope"))


def test_probe_install_without_auth_probe_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⑦ 无 auth_probe 的条目探测行为不变：可达即可用、缺失报缺失，
    与 KIMI_CODE_HOME 内容无关。"""
    _set_home(monkeypatch, tmp_path)
    command = _installed_command(tmp_path)
    assert probe_install(_entry(command, auth_probe=None)).ok is True
    missing = probe_install(_entry("no-such-kimi-command-xyz", auth_probe=None))
    assert missing.ok is False
    assert "cannot find the command" in missing.detail
