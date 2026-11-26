"""Test provisioning module."""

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
    """Make metadata stub."""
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
    """Make service."""
    home = tmp_path / "podium-home"
    home.mkdir(parents=True, exist_ok=True)
    db = Database(home / "podium.db")
    await db.connect()
    await db.init_schema()
    store = Store(db.connection)
    extensions = ExtensionStore(home)
    extensions.ensure_dirs()

    service = ProvisioningService(
        store=store,
        metadata_service=metadata_stub,
        extensions=extensions,
        baton_exec=fake_sync_wrapper,
        timeout=30.0,
    )
    return store, extensions, service, db


@pytest.fixture
def fake_sync_wrapper(tmp_path: Path, monkeypatch) -> str:
    """Fake sync wrapper."""
    import stat

    wrapper = tmp_path / "fake-baton-bin"
    script = FAKE_SYNC
    wrapper.write_text(f'#!/bin/sh\nexec {sys.executable} {script} "$@"\n', encoding="utf-8")
    wrapper.chmod(stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IXOTH)
    return str(wrapper)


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
        agents_sections=[{"provider": "global", "content": "global section"}],
        skills=[{"id": "sk_1", "name": "glab-cli"}],
        ledger=[
            {"provider": "opencode", "kind": "mcp", "name": "old-server"},
            {"provider": "opencode", "kind": "agents_md", "name": "file"},
        ],
    )
    assert warnings == []
    providers = manifest["providers"]

    assert providers["opencode"]["mcp"]["entries"][0]["url"].endswith("userToken=oc")
    assert providers["kimi"]["mcp"]["entries"][0]["url"].endswith("userToken=kimi")
    assert providers["zcode"]["mcp"]["entries"][0]["url"].endswith("userToken=zc")

    for name in ("opencode", "kimi", "zcode"):
        base_entries = [e for e in providers[name]["mcp"]["entries"] if e["name"] == "runner"]
        assert base_entries and base_entries[0]["command"] == ["npx", "-y", "r"]

    for spec in providers.values():
        assert all(e["name"] != "paused" for e in spec.get("mcp", {}).get("entries", []))

    assert providers["opencode"]["mcp"]["remove"] == ["old-server"]

    assert providers["opencode"]["skills"]["items"] == [
        {"name": "glab-cli", "source": "skills/glab-cli/"}
    ]
    assert providers["kimi"]["skills"]["items"] == [
        {"name": "glab-cli", "source": "skills/glab-cli/"}
    ]

    assert manifest["shared"]["agents_md"] == {"content": "global section"}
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

    assert any("unknown override provider name ignored" in w for w in warnings)
    assert any("empty effective scope" in w for w in warnings)
    for spec in manifest["providers"].values():
        assert "mcp" not in spec


def test_compute_manifest_separates_shared_and_provider_agents_md():
    manifest, _ = compute_manifest(
        layouts=LAYOUTS,
        mcp_servers=[],
        agents_sections=[
            {"provider": "global", "content": "global section"},
            {"provider": "opencode", "content": "opencode difference section"},
        ],
        skills=[],
        ledger=[],
    )
    assert manifest["manifest_version"] == 2
    assert manifest["shared"]["agents_md"] == {"content": "global section"}
    assert manifest["providers"]["opencode"]["agents_md"] == {
        "content": "opencode difference section"
    }
    assert "kimi" not in manifest["providers"]
    assert "zcode" not in manifest["providers"]


def test_compute_manifest_agents_md_cleanup_when_new_target_was_managed():
    """A removed provider section cleans only a target managed by the new contract."""
    manifest, _ = compute_manifest(
        layouts=LAYOUTS,
        mcp_servers=[],
        agents_sections=[],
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
        agents_sections=[{"provider": "global", "content": "global section"}],
        skills=[],
        ledger=[
            {"provider": "opencode", "kind": "agents_md", "name": "file"},
            {"provider": "kimi", "kind": "agents_md", "name": "file"},
            {"provider": "zcode", "kind": "agents_md", "name": "file"},
        ],
    )

    assert manifest["shared"]["agents_md"] == {"content": "global section"}
    assert manifest["providers"] == {}


def test_compute_manifest_empty_lists_zero_targets():
    manifest, warnings = compute_manifest(
        layouts=LAYOUTS, mcp_servers=[], agents_sections=[], skills=[], ledger=[]
    )
    assert warnings == []
    assert manifest["shared"] == {}
    assert manifest["providers"] == {}


@pytest.mark.asyncio
async def test_auto_round_end_to_end(tmp_path, fake_sync_wrapper, monkeypatch):
    """Test that auto round end to end."""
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
    await store.upsert_agents_md_section("global", "global instruction", ts)

    store_ext = ExtensionStore(tmp_path / "podium-home")
    store_ext.unpack_skill_zip("sk_1", _skill_zip("glab-cli"), "glab-cli")
    await store.insert_skill(skill_id="sk_1", name="glab-cli", description="manual", ts=ts)

    run_id, status = service.schedule("auto")
    assert status == "running"
    await service.wait_idle()
    assert service.last_error is None

    received = json.loads(manifest_out.read_text(encoding="utf-8"))
    assert received["manifest_version"] == 2
    assert received["shared"]["agents_md"] == {"content": "global instruction"}
    assert "penpot" not in json.dumps(received["providers"]["kimi"])
    assert received["providers"]["opencode"]["mcp"]["entries"][0]["url"].endswith("userToken=oc")
    assert received["providers"]["opencode"]["skills"]["items"][0]["name"] == "glab-cli"

    row = await store.get_sync_run(run_id)
    assert row["status"] == "success" and row["trigger"] == "auto"
    assert row["result"]["providers"][0]["ok"] is True

    assert await store.ledger_has_row("opencode", "mcp", "penpot")
    assert await store.ledger_has_row("kimi", "skills", "glab-cli")
    assert await store.ledger_has_row("global", "agents_md", "shared-file")
    assert not await store.ledger_has_row("opencode", "agents_md", "file")

    assert list(extensions.staging_root.iterdir()) == []
    await db.close()


def _skill_zip(name: str) -> bytes:
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("SKILL.md", f"---\nname: {name}\ndescription: manual\n---\nbody")
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_provider_agents_md_cleanup_instruction_removes_new_ledger(
    tmp_path, fake_sync_wrapper, monkeypatch
):
    """Test that provider agents md cleanup instruction removes new ledger."""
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
    """Test that inflight trigger merges and reruns."""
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
    assert len(runs) == 2
    assert service.running is False
    await db.close()


@pytest.mark.asyncio
async def test_partial_kind_failure_keeps_ledger_then_recovers(
    tmp_path, fake_sync_wrapper, monkeypatch
):
    """Test that partial kind failure keeps ledger then recovers."""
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
    await store.upsert_agents_md_section("global", "global section", ts)
    await store.upsert_agents_md_section("opencode", "opencode difference section", ts)
    await store.ledger_align("opencode", KIND_AGENTS_MD, ["file"], ts)

    monkeypatch.setenv("FAKE_SYNC_FAIL_KIND", "opencode.mcp")
    run_id, _ = service.schedule("auto")
    await service.wait_idle()
    row = await store.get_sync_run(run_id)
    assert row["status"] == "partial"

    assert not await store.ledger_has_row("opencode", KIND_MCP, "penpot")
    assert await store.ledger_has_row("global", KIND_AGENTS_MD, "shared-file")
    assert await store.ledger_has_row("opencode", KIND_AGENTS_MD, "provider-section")
    assert not await store.ledger_has_row("opencode", KIND_AGENTS_MD, "file")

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
        make_metadata_stub(error=MetadataCollectError("metadata_unavailable", "baton unavailable")),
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
    """Test that all paused keeps ledger then delete cleans."""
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

    run_id, _ = service.schedule("auto")
    await service.wait_idle()
    received = json.loads(manifest_out.read_text(encoding="utf-8"))

    assert "opencode" not in received["providers"]
    assert await store.ledger_has_row("opencode", KIND_MCP, "penpot") is True
    assert (await store.get_sync_run(run_id))["status"] == "success"

    await store.delete_mcp_server("mc_1")
    run_id2, _ = service.schedule("auto")
    await service.wait_idle()
    received2 = json.loads(manifest_out.read_text(encoding="utf-8"))
    assert received2["providers"]["opencode"]["mcp"]["remove"] == ["penpot"]
    assert not await store.ledger_has_row("opencode", KIND_MCP, "penpot")
    await db.close()


@pytest.mark.asyncio
async def test_empty_lists_startup_round_zero_targets(tmp_path, fake_sync_wrapper, monkeypatch):
    """Test that empty lists startup round zero targets."""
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
    """Test that unknown provider in overrides ignored."""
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
    assert received["providers"] == {}
    assert service.last_error is None
    await db.close()
