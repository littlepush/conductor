"""Test zcode resolve module."""

import subprocess
from pathlib import Path

import pytest

from baton.catalog import CATALOG, StartupCheckError, fidelity_of
from baton.providers.registry import probe_install
from baton.providers.zcode import resolve as zr


@pytest.fixture(autouse=True)
def _clean_probe_cache() -> None:
    """Clean probe cache."""
    zr.clear_sqlite_probe_cache()
    zr.clear_plist_version_cache()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Clean env."""
    for name in (
        "ZCODE_BIN",
        "ZCODE_NODE",
        "ZCODE_HOME",
        "ZCODE_KEEP_HAPPY_EYEBALLS",
        "ZCODE_DISALLOWED_TOOLS",
        "ZCODE_ENABLE_AUTOMATION_TOOLS",
    ):
        monkeypatch.delenv(name, raising=False)


def test_discover_entry_env_var_wins(tmp_path: Path) -> None:
    """Test that discover entry env var wins."""
    entry = str(tmp_path / "zcode.cjs")
    Path(entry).write_text("// fake", encoding="utf-8")
    assert zr.discover_entry(zcode_bin_env=entry, bundled=[]) == entry


def test_discover_entry_bundled_path(tmp_path: Path) -> None:
    """Test that discover entry bundled path."""
    bundled_dir = tmp_path / "glm"
    bundled_dir.mkdir()
    entry = bundled_dir / "zcode.cjs"
    entry.write_text("// fake", encoding="utf-8")
    assert zr.discover_entry(zcode_bin_env="", bundled=[str(entry)]) == str(entry)

    assert zr.discover_entry(zcode_bin_env="", bundled=[str(tmp_path / "nope.cjs")]) is None


def test_companion_electron_binary_darwin() -> None:
    """Test that companion electron binary darwin."""
    entry = "/Applications/ZCode.app/Contents/Resources/glm/zcode.cjs"
    assert (
        zr.companion_electron_binary(entry, platform="darwin")
        == "/Applications/ZCode.app/Contents/MacOS/ZCode"
    )

    assert zr.companion_electron_binary("/usr/bin/zcode.cjs", platform="darwin") is None


def test_zed_bundled_nodes_newest_first(tmp_path: Path) -> None:
    """Test that zed bundled nodes newest first."""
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
    """Test that candidate nodes order and dedup."""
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
    assert len(paths) == len(set(paths))


def test_node_supports_sqlite_probe_and_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that node supports sqlite probe and cache."""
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
    assert len(calls) == 1

    zr.clear_sqlite_probe_cache()

    def fail_run(argv, **kwargs):  # type: ignore[no-untyped-def]
        return subprocess.CompletedProcess(argv, 1)

    monkeypatch.setattr(zr.subprocess, "run", fail_run)
    assert zr.node_supports_sqlite(candidate) is False


def test_node_supports_sqlite_electron_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that node supports sqlite electron env."""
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


def test_happy_eyeballs_args_switch() -> None:
    """Test that happy eyeballs args switch."""
    assert zr.happy_eyeballs_args() == [
        "--no-network-family-autoselection",
        "--dns-result-order=ipv4first",
    ]
    assert zr.happy_eyeballs_args(keep_env="1") == []


def test_disallowed_tools_defaults_and_merge() -> None:
    """Test that disallowed tools defaults and merge."""
    assert zr.disallowed_tools_value() == "CronCreate CronList CronUpdate CronDelete"
    assert (
        zr.disallowed_tools_value(user_disallowed="Foo Bar")
        == "CronCreate CronList CronUpdate CronDelete Foo Bar"
    )
    assert zr.disallowed_tools_value(automation_enabled="1") is None
    assert zr.disallowed_tools_value(automation_enabled="1", user_disallowed="Foo") == "Foo"


def test_backend_args_shape() -> None:
    """Test that backend args shape."""
    assert zr.backend_args() == [
        "app-server",
        "--stdio",
        "--disallowed-tools",
        "CronCreate CronList CronUpdate CronDelete",
    ]


def test_provider_env_sibling_layouts(tmp_path: Path) -> None:
    """Test that provider env sibling layouts."""
    entry = tmp_path / "glm" / "zcode.cjs"
    entry.parent.mkdir(parents=True)
    entry.write_text("// fake", encoding="utf-8")

    assert zr.provider_env(str(entry), zcode_home=str(tmp_path / "home")) == {}

    layout_one = entry.parent / "provider" / "zcode-builtin.json"
    layout_one.parent.mkdir()
    layout_one.write_text("{}", encoding="utf-8")
    env = zr.provider_env(str(entry), zcode_home=str(tmp_path / "home"))
    assert env[zr.BUILTIN_PROVIDER_ENV] == str(layout_one)
    assert env[zr.PERSONAL_PROVIDER_ENV] == str(tmp_path / "home" / "v2" / "provider_config.json")

    layout_one.unlink()
    layout_two = entry.parent.parent / "config" / "provider" / "zcode-builtin.json"
    layout_two.parent.mkdir(parents=True)
    layout_two.write_text("{}", encoding="utf-8")
    env = zr.provider_env(str(entry), zcode_home=str(tmp_path / "home"))
    assert env[zr.BUILTIN_PROVIDER_ENV] == str(layout_two)


def test_provider_env_non_js_entry_returns_empty(tmp_path: Path) -> None:
    """Test that provider env non js entry returns empty."""
    assert zr.provider_env("/usr/local/bin/zcode") == {}


def test_data_base_dir_env_translation(tmp_path: Path) -> None:
    """Test that data base dir env translation."""
    tree = tmp_path / "data" / ".zcode"
    tree.mkdir(parents=True)
    assert zr.data_base_dir_env(zcode_home=str(tree)) == {
        "ZCODE_DATA_BASE_DIR": str(tmp_path / "data")
    }
    assert zr.data_base_dir_env(zcode_home=str(tmp_path / "not-zcode")) == {}
    assert zr.data_base_dir_env(zcode_home="") == {}


def test_resolve_launch_non_js_entry(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that resolve launch non js entry."""
    monkeypatch.setenv("ZCODE_BIN", "/usr/local/bin/zcode")
    launch = zr.resolve_launch()
    assert launch.argv[0] == "/usr/local/bin/zcode"
    assert launch.argv[1:3] == ["app-server", "--stdio"]
    assert launch.node is None


def test_resolve_launch_js_entry_with_fake_node(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that resolve launch js entry with fake node."""
    node = tmp_path / "node"
    node.write_text("#!/bin/sh\n", encoding="utf-8")
    entry = tmp_path / "ZCode.app" / "Contents" / "Resources" / "glm" / "zcode.cjs"
    entry.parent.mkdir(parents=True)
    entry.write_text("// fake", encoding="utf-8")
    provider_table = entry.parent.parent / "config" / "provider" / "zcode-builtin.json"
    provider_table.parent.mkdir(parents=True)
    provider_table.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("ZCODE_BIN", str(entry))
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
    """Test that resolve launch missing entry lists candidates."""
    with pytest.raises(StartupCheckError) as excinfo:
        zr.resolve_launch(zcode_bin_env="", bundled=["/no/a.cjs", "/no/b.cjs"])
    message = str(excinfo.value)
    assert "/no/a.cjs" in message and "/no/b.cjs" in message


def test_resolve_launch_no_sqlite_node(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that resolve launch no sqlite node."""
    entry = "/usr/local/bin/zcode.cjs"
    monkeypatch.setenv("ZCODE_BIN", entry)
    monkeypatch.setattr(zr.shutil, "which", lambda name: None)
    monkeypatch.setattr(zr, "candidate_nodes", lambda *a, **k: [])
    with pytest.raises(StartupCheckError) as excinfo:
        zr.resolve_launch(platform="linux")
    assert "node:sqlite" in str(excinfo.value)


def _write_fake_app(tmp_path: Path, version: str | None) -> Path:
    """Write fake app."""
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
    """Test that app bundle version reads plist."""
    entry = _write_fake_app(tmp_path, "3.17.2")
    assert zr.app_bundle_version(str(entry)) == "3.17.2"


def test_app_bundle_version_outside_bundle_returns_none(tmp_path: Path) -> None:
    """Test that app bundle version outside bundle returns none."""
    entry = tmp_path / "bin" / "zcode.cjs"
    entry.parent.mkdir(parents=True)
    entry.write_text("// fake", encoding="utf-8")
    assert zr.app_bundle_version(str(entry)) is None
    assert zr.app_bundle_version(None) is None


def test_app_bundle_version_corrupt_plist_returns_none(tmp_path: Path) -> None:
    """Test that app bundle version corrupt plist returns none."""
    entry = _write_fake_app(tmp_path, None)
    plist = tmp_path / "ZCode.app" / "Contents" / "Info.plist"
    plist.write_bytes(b"\x00\x01not-a-plist")
    assert zr.app_bundle_version(str(entry)) is None


def test_app_bundle_version_caches_per_entry(tmp_path: Path) -> None:
    """Test that app bundle version caches per entry."""
    entry = _write_fake_app(tmp_path, "3.17.2")
    first = zr.app_bundle_version(str(entry))

    import plistlib

    with open(tmp_path / "ZCode.app" / "Contents" / "Info.plist", "wb") as handle:
        plistlib.dump({"CFBundleShortVersionString": "9.9.9"}, handle)
    assert zr.app_bundle_version(str(entry)) == first == "3.17.2"


def test_supports_auto_resolution_off_versions() -> None:
    """Test that supports auto resolution off versions."""
    assert zr.supports_auto_resolution_off("3.17.2") is True
    assert zr.supports_auto_resolution_off("3.17") is True

    assert zr.supports_auto_resolution_off("3.15.3") is False
    assert zr.supports_auto_resolution_off("3.18.0") is False
    assert zr.supports_auto_resolution_off("4.0.0") is False
    assert zr.supports_auto_resolution_off(None) is False
    assert zr.supports_auto_resolution_off("") is False
    assert zr.supports_auto_resolution_off("garbage") is False


def test_resolve_launch_carries_cli_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that resolve launch carries cli version."""
    node = tmp_path / "node"
    node.write_text("#!/bin/sh\n", encoding="utf-8")
    entry = _write_fake_app(tmp_path, "3.17.2")
    monkeypatch.setenv("ZCODE_BIN", str(entry))
    monkeypatch.setenv("ZCODE_NODE", str(node))
    monkeypatch.setattr(zr, "node_supports_sqlite", lambda candidate: True)

    launch = zr.resolve_launch(platform="darwin")
    assert launch.cli_version == "3.17.2"


def test_catalog_zcode_entry() -> None:
    """Test that catalog zcode entry."""
    entry = CATALOG["zcode"]
    assert entry.mode == "zcode"
    assert entry.compat_patch == "none"
    assert entry.missing == ("image_prompt",)
    assert fidelity_of(entry) == "partial"


def test_probe_install_dispatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that probe install dispatch."""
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

    monkeypatch.setattr(
        account_mod,
        "probe_credential_availability",
        lambda path, home: (True, "wave wind willow glade"),
    )

    probe = probe_install(ProviderEntry(name="zcode", mode="zcode", command="zcode"))
    assert probe.ok is True
    assert f"node={node}" in probe.detail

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

    probe = probe_install(
        ProviderEntry(name="definitely-not-installed", mode="acp", command="no-such-cmd-xyz")
    )
    assert probe.ok is False
    assert "no-such-cmd-xyz" in probe.detail
