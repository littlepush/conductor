"""catalog 测试：准入闸门、安装校验、本地覆盖、保真度标定。"""

import pytest

from baton.catalog import (
    CATALOG,
    ProviderEntry,
    StartupCheckError,
    apply_override,
    check_install,
    fidelity_of,
    resolve,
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
        metadata_collectors=("acp",),
        default_mode="yolo",
        auth_probe="kimi",
    )
    assert entry.default_mode == "yolo"
    assert entry.auth_probe == "kimi"
    assert fidelity_of(entry) == FIDELITY_FULL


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
