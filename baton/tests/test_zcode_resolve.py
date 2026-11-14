"""zcode 启动链路解析测试：入口发现 / node 候选 / 环境变量注入 / 安装探测。

规则来源是 zcode-acp 项目的实测结论（见 resolve.py 模块注释），这里把每条
规则对应的行为钉住，防止后续改动悄悄偏离。
"""

import subprocess
from pathlib import Path

import pytest

from baton.catalog import CATALOG, StartupCheckError, fidelity_of
from baton.providers.registry import probe_install
from baton.providers.zcode import resolve as zr


@pytest.fixture(autouse=True)
def _clean_probe_cache() -> None:
    """每个用例清空 node:sqlite 探测缓存，避免用例间串结果。"""
    zr.clear_sqlite_probe_cache()
    zr.clear_plist_version_cache()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """清掉影响解析链的环境变量，测试内按需显式设置。"""
    for name in (
        "ZCODE_BIN",
        "ZCODE_NODE",
        "ZCODE_HOME",
        "ZCODE_KEEP_HAPPY_EYEBALLS",
        "ZCODE_DISALLOWED_TOOLS",
        "ZCODE_ENABLE_AUTOMATION_TOOLS",
    ):
        monkeypatch.delenv(name, raising=False)


# ---- 入口发现 ----


def test_discover_entry_env_var_wins(tmp_path: Path) -> None:
    """ZCODE_BIN 优先于一切（用户显式指定的入口不被覆盖）。"""
    entry = str(tmp_path / "zcode.cjs")
    Path(entry).write_text("// fake", encoding="utf-8")
    assert zr.discover_entry(zcode_bin_env=entry, bundled=[]) == entry


def test_discover_entry_bundled_path(tmp_path: Path) -> None:
    """无环境变量、PATH 无 zcode 时落到位次最高的安装包路径。"""
    bundled_dir = tmp_path / "glm"
    bundled_dir.mkdir()
    entry = bundled_dir / "zcode.cjs"
    entry.write_text("// fake", encoding="utf-8")
    assert zr.discover_entry(zcode_bin_env="", bundled=[str(entry)]) == str(entry)
    # 候选都不存在 → None
    assert zr.discover_entry(zcode_bin_env="", bundled=[str(tmp_path / "nope.cjs")]) is None


def test_companion_electron_binary_darwin() -> None:
    """macOS 布局：入口推出同包 Electron 主二进制。"""
    entry = "/Applications/ZCode.app/Contents/Resources/glm/zcode.cjs"
    assert (
        zr.companion_electron_binary(entry, platform="darwin")
        == "/Applications/ZCode.app/Contents/MacOS/ZCode"
    )
    # 入口不在 .app 布局内 → None
    assert zr.companion_electron_binary("/usr/bin/zcode.cjs", platform="darwin") is None


# ---- node 候选 ----


def test_zed_bundled_nodes_newest_first(tmp_path: Path) -> None:
    """Zed 内置 node 按版本目录名倒序（新版本优先）。"""
    for version in ("node-v20.0.0", "node-v24.1.0", "node-v22.3.0"):
        node_bin = tmp_path / version / "bin"
        node_bin.mkdir(parents=True)
        (node_bin / "node").write_text("#!/bin/sh\n", encoding="utf-8")
    nodes = zr.zed_bundled_nodes(base=str(tmp_path))
    assert nodes == [
        str(tmp_path / "node-v24.1.0" / "bin" / "node"),
        str(tmp_path / "node-v22.3.0" / "bin" / "node"),
        str(tmp_path / "node-v20.0.0" / "bin" / "node"),
    ]
    assert zr.zed_bundled_nodes(base=str(tmp_path / "absent")) == []


def test_candidate_nodes_order_and_dedup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """候选顺序：ZCODE_NODE 最前、Electron 最后；同路径去重。

    常见安装路径（/opt/homebrew/bin/node 等）无论存在与否都在表里，
    存在性过滤发生在 resolve_launch，所以这里只断言首尾与去重语义。
    """
    fake_node = tmp_path / "node"
    fake_node.write_text("#!/bin/sh\n", encoding="utf-8")
    fake_entry = tmp_path / "app.app" / "Contents" / "Resources" / "glm" / "zcode.cjs"
    fake_entry.parent.mkdir(parents=True)
    fake_entry.write_text("// fake", encoding="utf-8")
    electron = tmp_path / "app.app" / "Contents" / "MacOS"
    electron.mkdir(parents=True)
    (electron / "app").write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv("ZCODE_NODE", str(fake_node))
    monkeypatch.setattr(zr.shutil, "which", lambda name: None)
    monkeypatch.setattr(zr, "discover_entry", lambda *a, **k: str(fake_entry))

    candidates = zr.candidate_nodes(zed_base=str(tmp_path / "absent"), platform="darwin")
    paths = [c.path for c in candidates]
    assert paths[0] == str(fake_node)
    assert paths[-1] == str(electron / "app")
    assert candidates[-1].is_electron is True
    assert len(paths) == len(set(paths))  # 无重复


def test_node_supports_sqlite_probe_and_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """探测按 returncode 判定且进程内缓存（同一候选只 exec 一次）。"""
    node = tmp_path / "node"
    node.write_text("#!/bin/sh\n", encoding="utf-8")
    calls: list[list[str]] = []

    def fake_run(argv, **kwargs):  # type: ignore[no-untyped-def]
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(zr.subprocess, "run", fake_run)
    candidate = zr.NodeCandidate(path=str(node))
    assert zr.node_supports_sqlite(candidate) is True
    assert zr.node_supports_sqlite(candidate) is True
    assert len(calls) == 1  # 第二次走缓存，不再 exec

    # 失败（非零退出码）同样缓存
    zr.clear_sqlite_probe_cache()

    def fail_run(argv, **kwargs):  # type: ignore[no-untyped-def]
        return subprocess.CompletedProcess(argv, 1)

    monkeypatch.setattr(zr.subprocess, "run", fail_run)
    assert zr.node_supports_sqlite(candidate) is False


def test_node_supports_sqlite_electron_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Electron 候选探测时必须带 ELECTRON_RUN_AS_NODE=1。"""
    electron = tmp_path / "ZCode"
    electron.write_text("#!/bin/sh\n", encoding="utf-8")
    seen_env: dict = {}

    def fake_run(argv, env=None, **kwargs):  # type: ignore[no-untyped-def]
        seen_env.update(env or {})
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(zr.subprocess, "run", fake_run)
    candidate = zr.NodeCandidate(path=str(electron), is_electron=True)
    assert zr.node_supports_sqlite(candidate) is True
    assert seen_env.get(zr.ELECTRON_RUN_AS_NODE_ENV) == "1"


# ---- 启动参数 ----


def test_happy_eyeballs_args_switch() -> None:
    """默认追加 DNS 兼容参数；ZCODE_KEEP_HAPPY_EYEBALLS=1 关闭。"""
    assert zr.happy_eyeballs_args() == [
        "--no-network-family-autoselection",
        "--dns-result-order=ipv4first",
    ]
    assert zr.happy_eyeballs_args(keep_env="1") == []


def test_disallowed_tools_defaults_and_merge() -> None:
    """默认禁用 Cron* 四个工具；开启 automation 后只剩用户清单。"""
    assert zr.disallowed_tools_value() == "CronCreate CronList CronUpdate CronDelete"
    assert (
        zr.disallowed_tools_value(user_disallowed="Foo Bar")
        == "CronCreate CronList CronUpdate CronDelete Foo Bar"
    )
    assert zr.disallowed_tools_value(automation_enabled="1") is None
    assert zr.disallowed_tools_value(automation_enabled="1", user_disallowed="Foo") == "Foo"


def test_backend_args_shape() -> None:
    """app-server 子命令 + 默认禁用清单。"""
    assert zr.backend_args() == [
        "app-server",
        "--stdio",
        "--disallowed-tools",
        "CronCreate CronList CronUpdate CronDelete",
    ]


# ---- 环境变量注入 ----


def test_provider_env_sibling_layouts(tmp_path: Path) -> None:
    """provider 表两个候选位置：入口旁 provider/ 与安装包 config/provider/。"""
    entry = tmp_path / "glm" / "zcode.cjs"
    entry.parent.mkdir(parents=True)
    entry.write_text("// fake", encoding="utf-8")

    # 未命中 → {}
    assert zr.provider_env(str(entry), zcode_home=str(tmp_path / "home")) == {}

    # 布局一：<入口目录>/provider/zcode-builtin.json
    layout_one = entry.parent / "provider" / "zcode-builtin.json"
    layout_one.parent.mkdir()
    layout_one.write_text("{}", encoding="utf-8")
    env = zr.provider_env(str(entry), zcode_home=str(tmp_path / "home"))
    assert env[zr.BUILTIN_PROVIDER_ENV] == str(layout_one)
    assert env[zr.PERSONAL_PROVIDER_ENV] == str(tmp_path / "home" / "v2" / "provider_config.json")

    # 布局二（安装包实际布局）：<入口目录>/../config/provider/zcode-builtin.json
    layout_one.unlink()
    layout_two = entry.parent.parent / "config" / "provider" / "zcode-builtin.json"
    layout_two.parent.mkdir(parents=True)
    layout_two.write_text("{}", encoding="utf-8")
    env = zr.provider_env(str(entry), zcode_home=str(tmp_path / "home"))
    assert env[zr.BUILTIN_PROVIDER_ENV] == str(layout_two)


def test_provider_env_non_js_entry_returns_empty(tmp_path: Path) -> None:
    """非 JS 入口（PATH 安装的命令）不注入 provider 表。"""
    assert zr.provider_env("/usr/local/bin/zcode") == {}


def test_data_base_dir_env_translation(tmp_path: Path) -> None:
    """ZCODE_HOME 目录名是 .zcode → 翻译成父目录；否则不设并返回空。"""
    tree = tmp_path / "data" / ".zcode"
    tree.mkdir(parents=True)
    assert zr.data_base_dir_env(zcode_home=str(tree)) == {
        "ZCODE_DATA_BASE_DIR": str(tmp_path / "data")
    }
    assert zr.data_base_dir_env(zcode_home=str(tmp_path / "not-zcode")) == {}
    assert zr.data_base_dir_env(zcode_home="") == {}


# ---- 总装 ----


def test_resolve_launch_non_js_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    """非 JS 入口：直接以入口为 argv[0]，无 node 环节。"""
    monkeypatch.setenv("ZCODE_BIN", "/usr/local/bin/zcode")
    launch = zr.resolve_launch()
    assert launch.argv[0] == "/usr/local/bin/zcode"
    assert launch.argv[1:3] == ["app-server", "--stdio"]
    assert launch.node is None


def test_resolve_launch_js_entry_with_fake_node(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """JS 入口：node + 兼容参数 + 入口 + 子命令；Electron 候选注入对应环境变量。"""
    node = tmp_path / "node"
    node.write_text("#!/bin/sh\n", encoding="utf-8")
    entry = tmp_path / "ZCode.app" / "Contents" / "Resources" / "glm" / "zcode.cjs"
    entry.parent.mkdir(parents=True)
    entry.write_text("// fake", encoding="utf-8")
    provider_table = entry.parent.parent / "config" / "provider" / "zcode-builtin.json"
    provider_table.parent.mkdir(parents=True)
    provider_table.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("ZCODE_BIN", str(entry))  # 隔离本机真实安装的 ZCode.app
    monkeypatch.setenv("ZCODE_NODE", str(node))
    monkeypatch.setattr(zr.shutil, "which", lambda name: None)
    monkeypatch.setattr(zr, "node_supports_sqlite", lambda candidate: True)

    launch = zr.resolve_launch(platform="darwin")
    assert launch.argv == [
        str(node),
        *zr.happy_eyeballs_args(),
        str(entry),
        "app-server",
        "--stdio",
        "--disallowed-tools",
        "CronCreate CronList CronUpdate CronDelete",
    ]
    assert launch.node == str(node)
    assert launch.env[zr.BUILTIN_PROVIDER_ENV] == str(provider_table)
    assert zr.ELECTRON_RUN_AS_NODE_ENV not in launch.env


def test_resolve_launch_missing_entry_lists_candidates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """入口全落空：启动自检错误信息列出全部候选路径。"""
    with pytest.raises(StartupCheckError) as excinfo:
        zr.resolve_launch(zcode_bin_env="", bundled=["/no/a.cjs", "/no/b.cjs"])
    message = str(excinfo.value)
    assert "/no/a.cjs" in message and "/no/b.cjs" in message


def test_resolve_launch_no_sqlite_node(monkeypatch: pytest.MonkeyPatch) -> None:
    """有入口但没有任何可用 node：启动自检错误说明探测顺序。"""
    entry = "/usr/local/bin/zcode.cjs"
    monkeypatch.setenv("ZCODE_BIN", entry)
    monkeypatch.setattr(zr.shutil, "which", lambda name: None)
    monkeypatch.setattr(zr, "candidate_nodes", lambda *a, **k: [])
    with pytest.raises(StartupCheckError) as excinfo:
        zr.resolve_launch(platform="linux")
    assert "node:sqlite" in str(excinfo.value)


# ---- CLI 版本读取（运行偏好应答的版本防护用，Issue #66）----


def _write_fake_app(tmp_path: Path, version: str | None) -> Path:
    """搭一个桌面安装包布局（ZCode.app/Contents/...），按需写入 Info.plist。"""
    entry = tmp_path / "ZCode.app" / "Contents" / "Resources" / "glm" / "zcode.cjs"
    entry.parent.mkdir(parents=True)
    entry.write_text("// fake", encoding="utf-8")
    if version is not None:
        import plistlib

        plist = tmp_path / "ZCode.app" / "Contents" / "Info.plist"
        with open(plist, "wb") as handle:
            plistlib.dump({"CFBundleShortVersionString": version}, handle)
    return entry


def test_app_bundle_version_reads_plist(tmp_path: Path) -> None:
    """入口位于 .app 内：从 Info.plist 读 CFBundleShortVersionString。"""
    entry = _write_fake_app(tmp_path, "3.17.2")
    assert zr.app_bundle_version(str(entry)) == "3.17.2"


def test_app_bundle_version_outside_bundle_returns_none(tmp_path: Path) -> None:
    """安装包外的入口（PATH 上的裸脚本）没有 Info.plist：如实返回 None。"""
    entry = tmp_path / "bin" / "zcode.cjs"
    entry.parent.mkdir(parents=True)
    entry.write_text("// fake", encoding="utf-8")
    assert zr.app_bundle_version(str(entry)) is None
    assert zr.app_bundle_version(None) is None


def test_app_bundle_version_corrupt_plist_returns_none(tmp_path: Path) -> None:
    """Info.plist 损坏（非法格式）：读不到就按未知版本处理，不抛异常。"""
    entry = _write_fake_app(tmp_path, None)
    plist = tmp_path / "ZCode.app" / "Contents" / "Info.plist"
    plist.write_bytes(b"\x00\x01not-a-plist")
    assert zr.app_bundle_version(str(entry)) is None


def test_app_bundle_version_caches_per_entry(tmp_path: Path) -> None:
    """同一入口只读一次磁盘（进程内缓存）；不同入口互不串。"""
    entry = _write_fake_app(tmp_path, "3.17.2")
    first = zr.app_bundle_version(str(entry))
    # 改掉 plist 后第二次读取仍返回缓存值，证明没有重复读盘
    import plistlib

    with open(tmp_path / "ZCode.app" / "Contents" / "Info.plist", "wb") as handle:
        plistlib.dump({"CFBundleShortVersionString": "9.9.9"}, handle)
    assert zr.app_bundle_version(str(entry)) == first == "3.17.2"


def test_supports_auto_resolution_off_versions() -> None:
    """开关字段的版本防护：只放行已验证版本线（3.17.x），其余一律不放。"""
    assert zr.supports_auto_resolution_off("3.17.2") is True
    assert zr.supports_auto_resolution_off("3.17") is True
    # 未验证版本线：宁可不带字段（维持默认行为），不冒会话建立失败的风险
    assert zr.supports_auto_resolution_off("3.15.3") is False
    assert zr.supports_auto_resolution_off("3.18.0") is False
    assert zr.supports_auto_resolution_off("4.0.0") is False
    assert zr.supports_auto_resolution_off(None) is False
    assert zr.supports_auto_resolution_off("") is False
    assert zr.supports_auto_resolution_off("garbage") is False


def test_resolve_launch_carries_cli_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """启动链路解析结果带上 CLI 版本（安装包布局读 Info.plist）。"""
    node = tmp_path / "node"
    node.write_text("#!/bin/sh\n", encoding="utf-8")
    entry = _write_fake_app(tmp_path, "3.17.2")
    monkeypatch.setenv("ZCODE_BIN", str(entry))
    monkeypatch.setenv("ZCODE_NODE", str(node))
    monkeypatch.setattr(zr, "node_supports_sqlite", lambda candidate: True)

    launch = zr.resolve_launch(platform="darwin")
    assert launch.cli_version == "3.17.2"


# ---- catalog / 探测分派 ----


def test_catalog_zcode_entry() -> None:
    """zcode 条目：mode / compat_patch / missing / 保真度标定。"""
    entry = CATALOG["zcode"]
    assert entry.mode == "zcode"
    assert entry.compat_patch == "none"
    assert entry.missing == ("image_prompt",)
    assert fidelity_of(entry) == "partial"


def test_probe_install_dispatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """探测分派：zcode 走启动链路 + 凭据闸门，acp 沿用 PATH 可达性。"""
    import baton.providers.zcode.account as account_mod
    from baton.catalog import ProviderEntry

    node = tmp_path / "node"
    node.write_text("#!/bin/sh\n", encoding="utf-8")
    entry_file = tmp_path / "zcode.cjs"
    entry_file.write_text("// fake", encoding="utf-8")
    monkeypatch.setenv("ZCODE_NODE", str(node))
    monkeypatch.setenv("ZCODE_BIN", str(entry_file))
    monkeypatch.setattr(zr.shutil, "which", lambda name: None)
    monkeypatch.setattr(zr, "node_supports_sqlite", lambda candidate: True)
    # 凭据闸门在此用例按可用桩处理（凭据判定本身在 test_zcode_account 覆盖）
    monkeypatch.setattr(
        account_mod, "probe_credential_availability", lambda path, home: (True, "凭据可用")
    )

    probe = probe_install(ProviderEntry(name="zcode", mode="zcode", command="zcode"))
    assert probe.ok is True
    assert f"node={node}" in probe.detail

    # 凭据闸门不过 → 不可用，详情带原因
    monkeypatch.setattr(
        account_mod,
        "probe_credential_availability",
        lambda path, home: (False, "no usable model credentials"),
    )
    probe = probe_install(ProviderEntry(name="zcode", mode="zcode", command="zcode"))
    assert probe.ok is False
    assert "no usable model credentials" in probe.detail

    monkeypatch.setenv("ZCODE_BIN", "/nonexistent/zcode.cjs")
    monkeypatch.setattr(zr, "candidate_nodes", lambda *a, **k: [])
    probe = probe_install(ProviderEntry(name="zcode", mode="zcode", command="zcode"))
    assert probe.ok is False
    assert "node:sqlite" in probe.detail or "entry" in probe.detail

    # acp 模式沿用 PATH 可达性
    probe = probe_install(
        ProviderEntry(name="definitely-not-installed", mode="acp", command="no-such-cmd-xyz")
    )
    assert probe.ok is False
    assert "no-such-cmd-xyz" in probe.detail
