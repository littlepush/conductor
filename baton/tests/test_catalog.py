"""catalog 测试：准入闸门、安装校验、本地覆盖、保真度标定。"""

from pathlib import Path

import pytest

from baton.catalog import (
    CATALOG,
    SOURCE_ENV,
    SOURCE_OVERRIDE,
    SOURCE_PATH,
    ProviderEntry,
    StartupCheckError,
    apply_override,
    check_install,
    fidelity_of,
    provider_bin_env_name,
    provider_binary_error,
    resolve,
    resolve_provider_binary,
)
from baton.events import FIDELITY_FULL, FIDELITY_PARTIAL


def test_opencode_in_catalog() -> None:
    """首批 provider opencode 必须在 catalog，且为 acp 模式。"""
    entry = resolve("opencode")
    assert entry.mode == "acp"
    assert entry.command == "opencode"
    assert "acp" in entry.args
    assert entry.compat_patch == "auto"


def test_unknown_provider_rejected() -> None:
    """catalog 未命中必须抛启动自检错误（退出码 2）。"""
    with pytest.raises(StartupCheckError) as excinfo:
        resolve("no-such-agent")
    assert excinfo.value.exit_code == 2


def test_check_install_missing_command() -> None:
    """不存在的命令必须判为未安装。"""
    entry = ProviderEntry(name="ghost", mode="acp", command="baton-definitely-missing-cmd")
    assert check_install(entry) is None


def test_apply_override_command_and_extra_args() -> None:
    """本地覆盖：允许换 command 路径、追加 extra_args。"""
    entry = resolve("opencode")
    overridden = apply_override(
        entry, {"command": "/opt/homebrew/bin/opencode", "extra_args": ["--log-level", "warn"]}
    )
    assert overridden.command == "/opt/homebrew/bin/opencode"
    assert overridden.args == [*entry.args, "--log-level", "warn"]
    # 原条目不可变
    assert entry.command == "opencode"


def test_apply_override_rejects_unknown_field() -> None:
    """本地覆盖不允许的字段必须拒绝（不能凭空改造 provider）。"""
    with pytest.raises(StartupCheckError):
        apply_override(resolve("opencode"), {"mode": "exec"})


def test_apply_override_rejects_bad_output_mode() -> None:
    """output_mode 只能是 stream / message。"""
    with pytest.raises(StartupCheckError):
        apply_override(resolve("opencode"), {"output_mode": "both"})


def test_fidelity_static() -> None:
    """保真度静态标定：missing 非空即 partial，否则 full。"""
    assert fidelity_of(resolve("opencode")) == FIDELITY_FULL
    partial = ProviderEntry(name="x", mode="acp", command="x", missing=("usage",))
    assert fidelity_of(partial) == FIDELITY_PARTIAL


def test_catalog_entries_are_immutable() -> None:
    """catalog 条目 frozen，防止运行时被改（准入闸门不可穿透）。"""
    entry = next(iter(CATALOG.values()))
    with pytest.raises(Exception):  # noqa: B017 - dataclass frozen 抛 FrozenInstanceError
        entry.command = "hacked"  # type: ignore[misc]


# ---- 机制字段（kimi 方案设计 D2 / WBS T2 用例⑨）----


def test_kimi_entry_shape_fidelity_full() -> None:
    """kimi 条目形态（T4 正式收录 CATALOG）：机制字段齐备且 fidelity=full。

    kimi 条目在 T4 才写入 CATALOG，此处按定稿形态构造同款条目验证字段与
    保真度标定；missing 为空且 mode=acp → full。
    """
    entry = ProviderEntry(
        name="kimi",
        mode="acp",
        command="kimi",
        args=["acp"],
        compat_patch="auto",
        missing=(),
        metadata_collectors=("acp", "kimi-fs"),
        default_mode="yolo",
        auth_probe="kimi",
    )
    assert entry.default_mode == "yolo"
    assert entry.auth_probe == "kimi"
    assert fidelity_of(entry) == FIDELITY_FULL


def test_kimi_metadata_collectors_declaration() -> None:
    """kimi 声明 (acp, kimi-fs)：acp 主通道 + kimi-fs 磁盘补充通道（Issue #64）。

    kimi 的 skills 无 ACP 来源（主通道结构性恒空），skills 采集由 kimi-fs
    补充通道承担；合并规则里 skills 只采信补充通道，声明顺序即路由顺序。
    """
    assert CATALOG["kimi"].metadata_collectors == ("acp", "kimi-fs")


def test_apply_override_rejects_default_mode() -> None:
    """本地覆盖传 default_mode → 「不允许的字段」报错（机制字段不可覆盖）。"""
    entry = resolve("opencode")
    with pytest.raises(StartupCheckError, match="不允许的字段"):
        apply_override(entry, {"default_mode": "yolo"})


def test_apply_override_rejects_auth_probe() -> None:
    """本地覆盖传 auth_probe → 「不允许的字段」报错。"""
    entry = resolve("opencode")
    with pytest.raises(StartupCheckError, match="不允许的字段"):
        apply_override(entry, {"auth_probe": "kimi"})


# ---- 可执行文件的三层解析（设计决定 D-7）----


def _entry_with_command(command: str) -> ProviderEntry:
    """构造一个 acp 条目（command 可换）。"""
    return ProviderEntry(name="demo", mode="acp", command=command)


def test_binary_resolution_prefers_local_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """第一层是本地覆盖（配置里的路径）：优先级最高。"""
    binary = tmp_path / "demo-bin"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv(provider_bin_env_name("demo"), str(tmp_path / "from-env"))

    resolution = resolve_provider_binary(_entry_with_command(str(binary)))

    assert resolution.path == str(binary)
    assert resolution.source == SOURCE_OVERRIDE


def test_binary_resolution_uses_env_variable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """第二层是环境变量：BATON_PROVIDER_BIN_<provider 名大写>。"""
    binary = tmp_path / "demo-bin"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv(provider_bin_env_name("demo"), str(binary))

    resolution = resolve_provider_binary(_entry_with_command("demo-bin"))

    assert resolution.path == str(binary)
    assert resolution.source == SOURCE_ENV
    # 环境变量名按 provider 名大写拼
    assert provider_bin_env_name("demo") == "BATON_PROVIDER_BIN_DEMO"


def test_binary_resolution_falls_back_to_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """第三层是 PATH 查找：前两层都没有时用它（缺省行为不变）。"""
    monkeypatch.delenv(provider_bin_env_name("demo"), raising=False)
    binary = tmp_path / "demo-bin"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))

    resolution = resolve_provider_binary(_entry_with_command("demo-bin"))

    assert resolution.path == str(binary)
    assert resolution.source == SOURCE_PATH


def test_binary_resolution_skips_relative_env_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """环境变量必须是绝对路径：给相对路径时跳过这一层。"""
    monkeypatch.setenv(provider_bin_env_name("demo"), "relative/demo-bin")
    monkeypatch.setenv("PATH", str(tmp_path))

    resolution = resolve_provider_binary(_entry_with_command("demo-bin"))

    assert resolution.path == ""
    assert any("必须是绝对路径" in attempt for attempt in resolution.attempts)


def test_binary_resolution_does_not_fall_through_when_override_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """本地覆盖写了路径但文件不在：到此为止，不再往下找（既有行为）。"""
    binary = tmp_path / "demo-bin"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))

    resolution = resolve_provider_binary(_entry_with_command(str(tmp_path / "missing-bin")))

    assert resolution.path == ""
    assert any("文件不存在" in attempt for attempt in resolution.attempts)


def test_check_install_returns_env_variable_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """安装校验走同一套三层解析。"""
    binary = tmp_path / "demo-bin"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv(provider_bin_env_name("demo"), str(binary))

    assert check_install(_entry_with_command("demo-bin")) == str(binary)


def test_binary_error_explains_three_layers_and_fixes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """三层都失败时的报错：说清试过哪几层、怎么修、服务方式启动的坑。"""
    monkeypatch.delenv(provider_bin_env_name("demo"), raising=False)
    entry = _entry_with_command("demo-bin")
    resolution = resolve_provider_binary(entry)

    message = provider_binary_error(entry, resolution)

    # provider 名与 command
    assert "demo" in message
    assert "demo-bin" in message
    # 三层都写明了
    assert SOURCE_OVERRIDE in message
    assert provider_bin_env_name("demo") in message
    assert SOURCE_PATH in message
    # 修复办法三条
    assert "PATH" in message
    assert f"{provider_bin_env_name('demo')}=<可执行文件的绝对路径>" in message
    assert "[providers.demo]" in message
    # 服务方式启动不读 ~/.profile 这条必须写进去
    assert "launchctl" in message
    assert "~/.profile" in message
