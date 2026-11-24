"""同步编排层测试（provisioning.py；设计 §8 E2.3 验证清单）。

metadata 采集用注入桩（固定信封，含各 provider 的 config_layout），baton sync
用 fake_sync_baton.py 替身（读 manifest 生成结果信封，FAKE_SYNC_* 环境变量控制
失败 / 在途 / unchanged）。覆盖：

- manifest 计算纯函数：AGENTS.md 公共目标与 provider 目标分离、覆盖机制的
  有效范围与最终值（同一服务器三家各收各的值）、未知 provider 名忽略 + warning、
  零有效范围警告、enabled=false 豁免、ledger 差集 remove、空配置零目标；
- 自动触发链路（写 → schedule → 轮次完成 → sync_runs / ledger / fake 收到的
  manifest 正确）；
- AGENTS.md 清理指令（版本 2 目标已管理且内容为空 → remove:true → 成功后删行）；
- 在途二次触发合并为一轮 + 待重跑；
- 单 kind 失败 → status=partial + 该 kind ledger 不动 + 下一轮自动恢复一致；
- metadata 采集失败 → 本轮 failed；
- 全部暂停场景（全部条目 enabled=false → manifest 无 mcp 目标 → 暂停条目
  ledger 行保留 → DELETE 该暂停条目 → 下一轮按差集清理成功）；
- staging 目录轮次结束即删。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from podium.db import Database
from podium.extensions import ExtensionStore
from podium.ids import now_ts
from podium.metadata_service import CollectResult, MetadataCollectError
from podium.provisioning import (
    KIND_AGENTS_MD,
    KIND_MCP,
    ProvisioningService,
    compute_manifest,
)
from podium.store import Store

TESTS_DIR = Path(__file__).parent
FAKE_SYNC = str(TESTS_DIR / "fake_sync_baton.py")

LAYOUTS = {
    "opencode": {
        "agents_md": {"path": "~/.config/opencode/AGENTS.md", "write_mode": "whole-file"},
        "mcp": {
            "path": "~/.config/opencode/opencode.jsonc",
            "format": "opencode-jsonc",
            "key_path": ["mcp"],
            "write_mode": "key-merge",
        },
        "skills": {"path": "~/.agents/skills", "write_mode": "dir-overlay"},
    },
    "kimi": {
        "agents_md": {"path": "~/.kimi-code/AGENTS.md", "write_mode": "whole-file"},
        "mcp": {
            "path": "~/.kimi-code/mcp.json",
            "format": "kimi-json",
            "key_path": ["mcpServers"],
            "write_mode": "key-merge",
        },
        "skills": {"path": "~/.agents/skills", "write_mode": "dir-overlay"},
    },
    "zcode": {
        "agents_md": {"path": "~/.zcode/AGENTS.md", "write_mode": "whole-file"},
        "mcp": {
            "path": "~/.zcode/cli/config.json",
            "format": "zcode-json",
            "key_path": ["mcp", "servers"],
            "write_mode": "key-merge",
        },
        "skills": {"path": "~/.agents/skills", "write_mode": "dir-overlay"},
    },
}


def make_metadata_stub(layouts: dict | None = None, error: Exception | None = None):
    """MetadataService 替身：collect_full() 返回固定信封（含 config_layout）。"""
    use_layouts = layouts if layouts is not None else LAYOUTS

    class StubMetadata:
        def __init__(self):
            self.calls = 0

        async def collect_full(self):
            self.calls += 1
            if error is not None:
                raise error
            envelope = {
                "baton_version": "stub",
                "generated_at": now_ts(),
                "providers": [
                    {"provider": name, "ok": True, "config_layout": layout}
                    for name, layout in use_layouts.items()
                ],
            }
            return CollectResult(cache_status="miss", envelope=envelope)

    return StubMetadata()


async def make_service(tmp_path: Path, metadata_stub, fake_sync_wrapper: str):
    """组装 store + extensions + provisioning（fake sync baton）。"""
    home = tmp_path / "podium-home"
    home.mkdir(parents=True, exist_ok=True)
    db = Database(home / "podium.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    extensions = ExtensionStore(home)
    extensions.ensure_dirs()
    # spawn_env 留空 → 子进程继承测试进程环境（FAKE_SYNC_* 经 monkeypatch.setenv 注入）
    service = ProvisioningService(
        store=store,
        metadata_service=metadata_stub,
        extensions=extensions,
        baton_exec=fake_sync_wrapper,
        timeout=30.0,
    )
    return store, extensions, service, db


# spawn_env 传不进 argv 前缀，baton_exec 必须直接指向 fake 脚本——python 解释器
# 执行脚本需要 sys.executable + 脚本路径两个 argv，这里改用包装脚本：
@pytest.fixture
def fake_sync_wrapper(tmp_path: Path, monkeypatch) -> str:
    """生成一个可执行包装脚本：用当前解释器跑 fake_sync_baton.py。"""
    import stat

    wrapper = tmp_path / "fake-baton-bin"
    script = FAKE_SYNC
    wrapper.write_text(f'#!/bin/sh\nexec {sys.executable} {script} "$@"\n', encoding="utf-8")
    wrapper.chmod(stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IXOTH)
    return str(wrapper)


# ---- compute 纯函数 ----


def test_compute_manifest_override_scope_and_values():
    manifest, warnings = compute_manifest(
        layouts=LAYOUTS,
        mcp_servers=[
            {
                "name": "penpot",
                "base": None,
                "overrides": {
                    "opencode": {"type": "http", "url": "https://penpot.example?userToken=oc"},
                    "kimi": {"type": "http", "url": "https://penpot.example?userToken=kimi"},
                    "zcode": {"type": "http", "url": "https://penpot.example?userToken=zc"},
                },
                "enabled": True,
            },
            {
                "name": "runner",
                "base": {"type": "stdio", "command": ["npx", "-y", "r"]},
                "overrides": {},
                "enabled": True,
            },
            {
                "name": "paused",
                "base": {"type": "http", "url": "https://p"},
                "overrides": {},
                "enabled": False,
            },
        ],
        agents_sections=[{"provider": "global", "content": "全局段"}],
        skills=[{"id": "sk_1", "name": "glab-cli"}],
        ledger=[
            {"provider": "opencode", "kind": "mcp", "name": "old-server"},
            {"provider": "opencode", "kind": "agents_md", "name": "file"},
        ],
    )
    assert warnings == []
    providers = manifest["providers"]
    # penpot：三家各收各的覆盖值
    assert providers["opencode"]["mcp"]["entries"][0]["url"].endswith("userToken=oc")
    assert providers["kimi"]["mcp"]["entries"][0]["url"].endswith("userToken=kimi")
    assert providers["zcode"]["mcp"]["entries"][0]["url"].endswith("userToken=zc")
    # runner：有 base → 全部支持 MCP 的家都收到 base 值
    for name in ("opencode", "kimi", "zcode"):
        base_entries = [e for e in providers[name]["mcp"]["entries"] if e["name"] == "runner"]
        assert base_entries and base_entries[0]["command"] == ["npx", "-y", "r"]
    # paused（enabled=false）不进任何 entries
    for spec in providers.values():
        assert all(e["name"] != "paused" for e in spec.get("mcp", {}).get("entries", []))
    # ledger 差集：old-server 进 remove；paused 豁免差集删除
    assert providers["opencode"]["mcp"]["remove"] == ["old-server"]
    # skills 单一清单
    assert providers["opencode"]["skills"]["items"] == [
        {"name": "glab-cli", "source": "skills/glab-cli/"}
    ]
    assert providers["kimi"]["skills"]["items"] == [
        {"name": "glab-cli", "source": "skills/glab-cli/"}
    ]
    # AGENTS.md：全局段只进入共享目标，不生成 provider 目标
    assert manifest["shared"]["agents_md"] == {"content": "全局段"}
    assert "agents_md" not in providers["opencode"]
    assert "agents_md" not in providers["kimi"]


def test_compute_manifest_unknown_provider_and_zero_scope():
    manifest, warnings = compute_manifest(
        layouts=LAYOUTS,
        mcp_servers=[
            {
                "name": "only-claude",
                "base": None,
                "overrides": {"claude": {"type": "http", "url": "https://c"}},
                "enabled": True,
            }
        ],
        agents_sections=[],
        skills=[],
        ledger=[],
    )
    # 未知名字忽略 + warning；有效范围为空 → 零目标 + warning
    assert any("unknown override provider name ignored" in w for w in warnings)
    assert any("empty effective scope" in w for w in warnings)
    for spec in manifest["providers"].values():
        assert "mcp" not in spec


def test_compute_manifest_separates_shared_and_provider_agents_md():
    manifest, _ = compute_manifest(
        layouts=LAYOUTS,
        mcp_servers=[],
        agents_sections=[
            {"provider": "global", "content": "全局段"},
            {"provider": "opencode", "content": "opencode 差异段"},
        ],
        skills=[],
        ledger=[],
    )
    assert manifest["manifest_version"] == 2
    assert manifest["shared"]["agents_md"] == {"content": "全局段"}
    assert manifest["providers"]["opencode"]["agents_md"] == {"content": "opencode 差异段"}
    assert "kimi" not in manifest["providers"]
    assert "zcode" not in manifest["providers"]


def test_compute_manifest_agents_md_cleanup_when_new_target_was_managed():
    """A removed provider section cleans only a target managed by the new contract."""
    manifest, _ = compute_manifest(
        layouts=LAYOUTS,
        mcp_servers=[],
        agents_sections=[],  # 全部清空
        skills=[],
        ledger=[
            {"provider": "zcode", "kind": "agents_md", "name": "provider-section"},
            {"provider": "global", "kind": "agents_md", "name": "shared-file"},
        ],
    )
    assert manifest["shared"]["agents_md"] == {"remove": True}
    assert manifest["providers"]["zcode"]["agents_md"] == {"remove": True}
    assert "kimi" not in manifest["providers"]


def test_compute_manifest_shared_cleanup_keeps_provider_content_separate():
    manifest, _ = compute_manifest(
        layouts=LAYOUTS,
        mcp_servers=[],
        agents_sections=[{"provider": "opencode", "content": "opencode section"}],
        skills=[],
        ledger=[{"provider": "global", "kind": "agents_md", "name": "shared-file"}],
    )

    assert manifest["shared"]["agents_md"] == {"remove": True}
    assert manifest["providers"]["opencode"]["agents_md"] == {"content": "opencode section"}


def test_compute_manifest_ignores_old_agents_md_ledger_rows():
    manifest, _ = compute_manifest(
        layouts=LAYOUTS,
        mcp_servers=[],
        agents_sections=[{"provider": "global", "content": "全局段"}],
        skills=[],
        ledger=[
            {"provider": "opencode", "kind": "agents_md", "name": "file"},
            {"provider": "kimi", "kind": "agents_md", "name": "file"},
            {"provider": "zcode", "kind": "agents_md", "name": "file"},
        ],
    )

    assert manifest["shared"]["agents_md"] == {"content": "全局段"}
    assert manifest["providers"] == {}


def test_compute_manifest_empty_lists_zero_targets():
    manifest, warnings = compute_manifest(
        layouts=LAYOUTS, mcp_servers=[], agents_sections=[], skills=[], ledger=[]
    )
    assert warnings == []
    assert manifest["shared"] == {}
    assert manifest["providers"] == {}  # 全新安装零写入


# ---- 编排服务（fake sync baton）----


@pytest.mark.asyncio
async def test_auto_round_end_to_end(tmp_path, fake_sync_wrapper, monkeypatch):
    """写 → schedule → 轮次完成：manifest 内容 / sync_runs / ledger / staging 全部正确。"""
    store, extensions, service, db = await make_service(
        tmp_path, make_metadata_stub(), fake_sync_wrapper
    )
    manifest_out = tmp_path / "received-manifest.json"
    monkeypatch.setenv("FAKE_SYNC_MANIFEST_OUT", str(manifest_out))
    ts = now_ts()
    await store.insert_mcp_server(
        server_id="mc_1",
        name="penpot",
        base_json=None,
        overrides_json=json.dumps({"opencode": {"type": "http", "url": "https://p?userToken=oc"}}),
        enabled=True,
        ts=ts,
    )
    await store.upsert_agents_md_section("global", "全局指令", ts)
    # 技能包（staging 材料来源）
    store_ext = ExtensionStore(tmp_path / "podium-home")
    store_ext.unpack_skill_zip("sk_1", _skill_zip("glab-cli"), "glab-cli")
    await store.insert_skill(skill_id="sk_1", name="glab-cli", description="手册", ts=ts)

    run_id, status = service.schedule("auto")
    assert status == "running"
    await service.wait_idle()
    assert service.last_error is None

    received = json.loads(manifest_out.read_text(encoding="utf-8"))
    assert received["manifest_version"] == 2
    assert received["shared"]["agents_md"] == {"content": "全局指令"}
    assert "penpot" not in json.dumps(received["providers"]["kimi"])  # 只有覆盖键名下的家收到
    assert received["providers"]["opencode"]["mcp"]["entries"][0]["url"].endswith("userToken=oc")
    assert received["providers"]["opencode"]["skills"]["items"][0]["name"] == "glab-cli"

    row = await store.get_sync_run(run_id)
    assert row["status"] == "success" and row["trigger"] == "auto"
    assert row["result"]["providers"][0]["ok"] is True
    # ledger 记账：mcp 对齐 entries 名单；skills 对齐 skills 名单；共享 AGENTS.md 单独登记
    assert await store.ledger_has_row("opencode", "mcp", "penpot")
    assert await store.ledger_has_row("kimi", "skills", "glab-cli")
    assert await store.ledger_has_row("global", "agents_md", "shared-file")
    assert not await store.ledger_has_row("opencode", "agents_md", "file")
    # staging 目录已删
    assert list(extensions.staging_root.iterdir()) == []
    await db.close()


def _skill_zip(name: str) -> bytes:
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("SKILL.md", f"---\nname: {name}\ndescription: 手册\n---\n正文")
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_provider_agents_md_cleanup_instruction_removes_new_ledger(
    tmp_path, fake_sync_wrapper, monkeypatch
):
    """全文为空 + ledger 有行 → manifest 产 remove:true → 成功后 ledger 行删除。"""
    store, extensions, service, db = await make_service(
        tmp_path, make_metadata_stub(), fake_sync_wrapper
    )
    manifest_out = tmp_path / "received.json"
    monkeypatch.setenv("FAKE_SYNC_MANIFEST_OUT", str(manifest_out))
    await store.ledger_align("zcode", KIND_AGENTS_MD, ["provider-section"], now_ts())
    run_id, _ = service.schedule("auto")
    await service.wait_idle()
    received = json.loads(manifest_out.read_text(encoding="utf-8"))
    assert received["providers"]["zcode"]["agents_md"] == {"remove": True}
    assert await store.ledger_has_row("zcode", KIND_AGENTS_MD, "provider-section") is False
    assert (await store.get_sync_run(run_id))["status"] == "success"
    await db.close()


@pytest.mark.asyncio
async def test_shared_agents_md_failure_marks_run_failed(tmp_path, fake_sync_wrapper, monkeypatch):
    store, _, service, db = await make_service(tmp_path, make_metadata_stub(), fake_sync_wrapper)
    await store.upsert_agents_md_section("global", "shared rules", now_ts())
    monkeypatch.setenv("FAKE_SYNC_FAIL_KIND", "shared.agents_md")

    run_id, _ = service.schedule("auto")
    await service.wait_idle()

    assert (await store.get_sync_run(run_id))["status"] == "failed"
    assert not await store.ledger_has_row("global", KIND_AGENTS_MD, "shared-file")
    await db.close()


@pytest.mark.asyncio
async def test_inflight_trigger_merges_and_reruns(tmp_path, fake_sync_wrapper, monkeypatch):
    """在途期间的新触发只置待重跑标记；当前轮结束后自动补跑一轮（共两轮）。"""
    store, extensions, service, db = await make_service(
        tmp_path, make_metadata_stub(), fake_sync_wrapper
    )
    monkeypatch.setenv("FAKE_SYNC_SLEEP", "0.5")
    first_id, first_status = service.schedule("manual")
    assert first_status == "running"
    second_id, second_status = service.schedule("manual")
    assert second_status == "queued" and second_id == first_id
    await service.wait_idle()
    runs = await store.list_sync_runs(limit=10)
    assert len(runs) == 2  # 补跑发生了
    assert service.running is False
    await db.close()


@pytest.mark.asyncio
async def test_partial_kind_failure_keeps_ledger_then_recovers(
    tmp_path, fake_sync_wrapper, monkeypatch
):
    """单 kind 失败 → partial + 该 kind ledger 不动；下一轮全量重算后恢复一致。"""
    store, extensions, service, db = await make_service(
        tmp_path, make_metadata_stub(), fake_sync_wrapper
    )
    ts = now_ts()
    await store.insert_mcp_server(
        server_id="mc_1",
        name="penpot",
        base_json=None,
        overrides_json=json.dumps({"opencode": {"type": "http", "url": "https://p"}}),
        enabled=True,
        ts=ts,
    )
    await store.upsert_agents_md_section("global", "全局段", ts)
    await store.upsert_agents_md_section("opencode", "opencode 差异段", ts)
    await store.ledger_align("opencode", KIND_AGENTS_MD, ["file"], ts)
    # 第一轮：注入 opencode.mcp 失败；共享目标与 opencode 差异段仍成功
    monkeypatch.setenv("FAKE_SYNC_FAIL_KIND", "opencode.mcp")
    run_id, _ = service.schedule("auto")
    await service.wait_idle()
    row = await store.get_sync_run(run_id)
    assert row["status"] == "partial"
    # 失败的 kind 本轮不动 ledger（无 mcp 行）；成功的 kind 正常记账
    assert not await store.ledger_has_row("opencode", KIND_MCP, "penpot")
    assert await store.ledger_has_row("global", KIND_AGENTS_MD, "shared-file")
    assert await store.ledger_has_row("opencode", KIND_AGENTS_MD, "provider-section")
    assert not await store.ledger_has_row("opencode", KIND_AGENTS_MD, "file")
    # 第二轮（无注入）：全量 entries 重算后自动恢复一致
    monkeypatch.setenv("FAKE_SYNC_FAIL_KIND", "")
    run_id2, _ = service.schedule("auto")
    await service.wait_idle()
    assert (await store.get_sync_run(run_id2))["status"] == "success"
    assert await store.ledger_has_row("opencode", KIND_MCP, "penpot")
    await db.close()


@pytest.mark.asyncio
async def test_metadata_failure_marks_run_failed(tmp_path, fake_sync_wrapper, monkeypatch):
    store, extensions, service, db = await make_service(
        tmp_path,
        make_metadata_stub(error=MetadataCollectError("metadata_unavailable", "baton 不可用")),
        fake_sync_wrapper,
    )
    run_id, _ = service.schedule("manual")
    await service.wait_idle()
    row = await store.get_sync_run(run_id)
    assert row["status"] == "failed" and row["result"] is None
    assert "cannot determine the distribution layout" in service.last_error
    await db.close()


@pytest.mark.asyncio
async def test_all_paused_keeps_ledger_then_delete_cleans(tmp_path, fake_sync_wrapper, monkeypatch):
    """全部条目暂停 → manifest 无 mcp 目标 → ledger 行保留；DELETE 后差集清理成功。"""
    store, extensions, service, db = await make_service(
        tmp_path, make_metadata_stub(), fake_sync_wrapper
    )
    manifest_out = tmp_path / "received.json"
    monkeypatch.setenv("FAKE_SYNC_MANIFEST_OUT", str(manifest_out))
    ts = now_ts()
    await store.insert_mcp_server(
        server_id="mc_1",
        name="penpot",
        base_json=None,
        overrides_json=json.dumps({"opencode": {"type": "http", "url": "https://p"}}),
        enabled=False,
        ts=ts,
    )
    await store.ledger_align("opencode", KIND_MCP, ["penpot"], ts)
    # 第一轮：全部暂停 → mcp 维度键缺席 → ledger 保持原样（不按空名单对齐）
    run_id, _ = service.schedule("auto")
    await service.wait_idle()
    received = json.loads(manifest_out.read_text(encoding="utf-8"))
    # 全部暂停 → opencode 无任何目标 → 整家缺席（mcp 维度键缺席的体现）
    assert "opencode" not in received["providers"]
    assert await store.ledger_has_row("opencode", KIND_MCP, "penpot") is True
    assert (await store.get_sync_run(run_id))["status"] == "success"
    # DELETE 暂停条目 → 下一轮按差集清理成功
    await store.delete_mcp_server("mc_1")
    run_id2, _ = service.schedule("auto")
    await service.wait_idle()
    received2 = json.loads(manifest_out.read_text(encoding="utf-8"))
    assert received2["providers"]["opencode"]["mcp"]["remove"] == ["penpot"]
    assert not await store.ledger_has_row("opencode", KIND_MCP, "penpot")
    await db.close()


@pytest.mark.asyncio
async def test_empty_lists_startup_round_zero_targets(tmp_path, fake_sync_wrapper, monkeypatch):
    """启动触发 + 清单全空 → manifest 零目标（baton 不写任何文件），status=success。"""
    store, extensions, service, db = await make_service(
        tmp_path, make_metadata_stub(), fake_sync_wrapper
    )
    manifest_out = tmp_path / "received.json"
    monkeypatch.setenv("FAKE_SYNC_MANIFEST_OUT", str(manifest_out))
    await service.run_now("startup")
    received = json.loads(manifest_out.read_text(encoding="utf-8"))
    assert received["providers"] == {}
    runs = await store.list_sync_runs(limit=1)
    assert runs[0]["trigger"] == "startup" and runs[0]["status"] == "success"
    await db.close()


@pytest.mark.asyncio
async def test_unknown_provider_in_overrides_ignored(tmp_path, fake_sync_wrapper, monkeypatch):
    """覆盖键含未知 provider 名 → 忽略 + warning（同步不整体失败）。"""
    store, extensions, service, db = await make_service(
        tmp_path, make_metadata_stub(), fake_sync_wrapper
    )
    manifest_out = tmp_path / "received.json"
    monkeypatch.setenv("FAKE_SYNC_MANIFEST_OUT", str(manifest_out))
    ts = now_ts()
    await store.insert_mcp_server(
        server_id="mc_1",
        name="only-claude",
        base_json=None,
        overrides_json=json.dumps({"claude": {"type": "http", "url": "https://c"}}),
        enabled=True,
        ts=ts,
    )
    await service.run_now("auto")
    received = json.loads(manifest_out.read_text(encoding="utf-8"))
    assert received["providers"] == {}  # 有效范围为空 → 零目标
    assert service.last_error is None  # warning 走日志，不整体失败
    await db.close()
