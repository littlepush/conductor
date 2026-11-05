"""扩展配置存储层测试（schema v12 六张新表 + extensions 目录；设计 §8 E2.1）。

覆盖：
- 迁移幂等（旧库升级后既有数据完整 + schema_version 落 12 + 新表存在）；
- mcp_servers CRUD（含非空 CHECK 约束、PATCH 部分更新语义、UNIQUE 名字冲突）；
- agents_md_sections upsert / 删除；
- skills / custom_agents CRUD；
- provision_ledger 对齐（ledger_align：名单外删行、名单内写行）；
- sync_runs 写入与查询；
- zip 解包校验矩阵（无 SKILL.md / frontmatter 不符 / 路径穿越 / 盘符 /
  符号链接 / 超限 / 正常解包统一权限）；
- 包内文件读取（越界拒绝、二进制拒绝）与全量替换（替换后旧文件消失）；
- staging 生成与启动清理。
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import aiosqlite
import pytest

from podium.db import SCHEMA_VERSION, Database, read_schema_version
from podium.extensions import (
    ExtensionStore,
    SkillFileError,
    SkillPackageError,
    parse_frontmatter,
)
from podium.ids import now_ts
from podium.store import Store


def make_db(tmp_path: Path) -> Database:
    return Database(tmp_path / "podium.db")


async def make_store(tmp_path: Path) -> tuple[Store, Database]:
    db = make_db(tmp_path)
    await db.connect()
    await db.init_schema()
    return Store(db.connection), db


# ---- 迁移 ----


@pytest.mark.asyncio
async def test_schema_v12_fresh_and_migration(tmp_path):
    """全新库直接是 v12 完整形态；重复启动幂等；v11 旧库升级后新表齐、旧数据完整。"""
    (tmp_path / "fresh").mkdir(parents=True)
    db = make_db(tmp_path / "fresh")
    await db.connect()
    await db.init_schema()
    assert await read_schema_version(db_path := tmp_path / "fresh" / "podium.db") == SCHEMA_VERSION
    await db.close()
    # 重复启动幂等
    db2 = make_db(tmp_path / "fresh")
    await db2.connect()
    await db2.init_schema()
    await db2.close()
    assert await read_schema_version(db_path) == SCHEMA_VERSION

    # v11 旧库：手工建 opened_sessions（v11 的最终形态）后升级
    legacy = tmp_path / "legacy" / "podium.db"
    legacy.parent.mkdir(parents=True)
    async with aiosqlite.connect(legacy) as conn:
        await conn.executescript(
            """
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE opened_sessions (session_id TEXT PRIMARY KEY, opened_at TEXT NOT NULL);
            INSERT INTO meta VALUES ('schema_version', '11');
            INSERT INTO opened_sessions VALUES ('cs_old', '2026-11-01T00:00:00Z');
            """
        )
        await conn.commit()
    db3 = make_db(tmp_path / "legacy")
    await db3.connect()
    await db3.init_schema()
    assert await read_schema_version(legacy) == SCHEMA_VERSION
    async with aiosqlite.connect(legacy) as conn:
        async with conn.execute("SELECT session_id FROM opened_sessions") as cursor:
            assert await cursor.fetchone() == ("cs_old",)
        for table in (
            "mcp_servers",
            "agents_md_sections",
            "skills",
            "custom_agents",
            "provision_ledger",
            "sync_runs",
        ):
            async with conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ) as cursor:
                assert await cursor.fetchone() is not None, table
    await db3.close()


# ---- mcp_servers ----


@pytest.mark.asyncio
async def test_mcp_server_crud_and_check_constraint(tmp_path):
    store, db = await make_store(tmp_path)
    ts = now_ts()
    await store.insert_mcp_server(
        server_id="mc_1",
        name="penpot",
        base_json=None,
        overrides_json=json.dumps({"opencode": {"type": "http", "url": "https://a"}}),
        enabled=True,
        ts=ts,
    )
    row = await store.get_mcp_server("mc_1")
    assert row["name"] == "penpot" and row["enabled"] is True
    # 非空约束：base 与 overrides 全空 → CHECK 拒绝
    with pytest.raises(Exception, match="CHECK"):
        await store.insert_mcp_server(
            server_id="mc_2", name="empty", base_json=None, overrides_json="{}", enabled=True, ts=ts
        )
    # PATCH 部分更新：base 单独更新
    await store.update_mcp_server(
        "mc_1", base_json=json.dumps({"type": "http", "url": "https://b"}), ts=ts
    )
    row = await store.get_mcp_server("mc_1")
    assert json.loads(row["base_json"])["url"] == "https://b"
    # PATCH 显式置空 base（overrides 非空，合法）
    await store.update_mcp_server("mc_1", base_json=None, ts=ts)
    assert (await store.get_mcp_server("mc_1"))["base_json"] is None
    # enabled 翻转
    await store.update_mcp_server("mc_1", enabled=False, ts=ts)
    assert (await store.get_mcp_server("mc_1"))["enabled"] is False
    # 名字唯一 + 删除
    with pytest.raises(Exception, match="UNIQUE"):
        await store.insert_mcp_server(
            server_id="mc_3",
            name="penpot",
            base_json='{"type":"http","url":"u"}',
            overrides_json="{}",
            enabled=True,
            ts=ts,
        )
    assert await store.delete_mcp_server("mc_1") is True
    assert await store.delete_mcp_server("mc_1") is False
    await db.close()


# ---- agents_md_sections ----


@pytest.mark.asyncio
async def test_agents_md_sections_upsert_and_delete(tmp_path):
    store, db = await make_store(tmp_path)
    ts = now_ts()
    await store.upsert_agents_md_section("global", "全局段", ts)
    await store.upsert_agents_md_section("opencode", "差异段", ts)
    await store.upsert_agents_md_section("global", "全局段 v2", ts)  # 覆盖
    rows = {row["provider"]: row["content"] for row in await store.list_agents_md_sections()}
    assert rows == {"global": "全局段 v2", "opencode": "差异段"}
    assert await store.delete_agents_md_section("opencode") is True
    assert await store.delete_agents_md_section("opencode") is False
    assert (await store.get_agents_md_section("opencode")) is None
    await db.close()


# ---- skills / custom_agents ----


@pytest.mark.asyncio
async def test_skill_and_custom_agent_rows(tmp_path):
    store, db = await make_store(tmp_path)
    ts = now_ts()
    await store.insert_skill(skill_id="sk_1", name="glab-cli", description="手册", ts=ts)
    assert (await store.get_skill("sk_1"))["name"] == "glab-cli"
    assert (await store.get_skill_by_name("glab-cli"))["id"] == "sk_1"
    await store.update_skill_description("sk_1", "新描述", ts)
    assert (await store.get_skill("sk_1"))["description"] == "新描述"
    with pytest.raises(Exception, match="UNIQUE"):
        await store.insert_skill(skill_id="sk_2", name="glab-cli", description="", ts=ts)
    assert await store.delete_skill("sk_1") is True

    await store.insert_custom_agent(
        agent_id="ag_1", name="archer", description="代理", content="---\nname: archer\n---", ts=ts
    )
    assert (await store.get_custom_agent("ag_1"))["content"].startswith("---")
    assert (await store.get_custom_agent_by_name("archer"))["id"] == "ag_1"
    await store.update_custom_agent_content("ag_1", "新全文", "新描述", ts)
    assert (await store.get_custom_agent("ag_1"))["content"] == "新全文"
    assert await store.delete_custom_agent("ag_1") is True
    await db.close()


# ---- provision_ledger / sync_runs ----


@pytest.mark.asyncio
async def test_ledger_align_and_query(tmp_path):
    store, db = await make_store(tmp_path)
    ts = now_ts()
    await store.ledger_align("opencode", "mcp", ["penpot", "old-server"], ts)
    rows = await store.list_provision_ledger()
    assert sorted(row["name"] for row in rows) == ["old-server", "penpot"]
    assert await store.ledger_has_row("opencode", "mcp", "penpot") is True
    # 对齐：名单外的 old-server 被删，名单内的覆盖 last_synced_at
    await store.ledger_align("opencode", "mcp", ["penpot", "runner"], ts)
    rows = await store.list_provision_ledger()
    assert sorted(row["name"] for row in rows) == ["penpot", "runner"]
    # 其他 (provider, kind) 不受影响
    await store.ledger_align("opencode", "agents_md", ["file"], ts)
    assert await store.ledger_has_row("opencode", "agents_md", "file") is True
    await db.close()


@pytest.mark.asyncio
async def test_sync_runs_roundtrip(tmp_path):
    store, db = await make_store(tmp_path)
    await store.insert_sync_run(run_id="sy_1", trigger="auto", started_at=now_ts())
    await store.finish_sync_run(
        "sy_1", status="success", finished_at=now_ts(), result_json=json.dumps({"providers": []})
    )
    row = await store.get_sync_run("sy_1")
    assert row["status"] == "success" and row["result"] == {"providers": []}
    await store.insert_sync_run(run_id="sy_2", trigger="manual", started_at=now_ts())
    assert [r["id"] for r in await store.list_sync_runs(limit=1)] == ["sy_2"]
    await db.close()


# ---- extensions 目录 ----


def zip_bytes(files: dict[str, str], *, symlinks: set[str] = frozenset()) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in files.items():
            archive.writestr(name, text)
        for name in symlinks:
            info = zipfile.ZipInfo(name)
            info.external_attr = (0o120777 << 16) | 0o644  # S_IFLNK
            archive.writestr(info, b"target")
    return buffer.getvalue()


SKILL_FILES = {
    "SKILL.md": "---\nname: glab-cli\ndescription: Gitlab 使用手册\n---\n正文",
    "refs/gitlab.md": "MR 流程",
}


@pytest.mark.asyncio
async def test_unpack_skill_zip_ok_and_permissions(tmp_path):
    store = ExtensionStore(tmp_path)
    store.ensure_dirs()
    description = store.unpack_skill_zip("sk_1", zip_bytes(SKILL_FILES), "glab-cli")
    assert description == "Gitlab 使用手册"
    root = store.skill_dir("sk_1")
    assert (root / "SKILL.md").read_text(encoding="utf-8").startswith("---")
    # 权限统一：目录 0755 / 文件 0644
    assert (root.stat().st_mode & 0o777) == 0o755
    assert ((root / "SKILL.md").stat().st_mode & 0o777) == 0o644
    assert [f["path"] for f in store.list_skill_files("sk_1")] == ["SKILL.md", "refs/gitlab.md"]


@pytest.mark.asyncio
async def test_unpack_skill_zip_validation_matrix(tmp_path):
    store = ExtensionStore(tmp_path)
    store.ensure_dirs()
    ok_zip = zip_bytes(SKILL_FILES)
    # 无 SKILL.md
    with pytest.raises(SkillPackageError, match="SKILL.md"):
        store.unpack_skill_zip("sk_x", zip_bytes({"README.md": "x"}), "glab-cli")
    # frontmatter name 不符
    with pytest.raises(SkillPackageError, match="一致"):
        store.unpack_skill_zip("sk_x", zip_bytes({"SKILL.md": "---\nname: other\n---"}), "glab-cli")
    # 路径穿越
    with pytest.raises(SkillPackageError, match="越界"):
        store.unpack_skill_zip(
            "sk_x",
            zip_bytes({"SKILL.md": "---\nname: glab-cli\n---", "../evil.txt": "x"}),
            "glab-cli",
        )
    # 绝对路径
    with pytest.raises(SkillPackageError, match="非法路径"):
        store.unpack_skill_zip(
            "sk_x",
            zip_bytes({"SKILL.md": "---\nname: glab-cli\n---", "/abs/evil.txt": "x"}),
            "glab-cli",
        )
    # 符号链接条目
    with pytest.raises(SkillPackageError, match="符号链接"):
        store.unpack_skill_zip(
            "sk_x",
            zip_bytes({"SKILL.md": "---\nname: glab-cli\n---"}, symlinks={"link.txt"}),
            "glab-cli",
        )
    # 条目数超限
    many = {"SKILL.md": "---\nname: glab-cli\n---", **{f"f{i}.txt": "x" for i in range(300)}}
    with pytest.raises(SkillPackageError, match="条目数超限"):
        store.unpack_skill_zip("sk_x", zip_bytes(many), "glab-cli")
    # 单文件超限（5 MiB）
    big = {"SKILL.md": "---\nname: glab-cli\n---", "big.bin": "x" * (6 * 1024 * 1024)}
    with pytest.raises(SkillPackageError, match="单文件超限"):
        store.unpack_skill_zip("sk_x", zip_bytes(big), "glab-cli")
    # 失败后目标目录不存在（校验发生在解包前）
    assert not store.skill_dir("sk_x").exists()
    # 校验通过后目标目录落位
    store.unpack_skill_zip("sk_x", ok_zip, "glab-cli")
    assert (store.skill_dir("sk_x") / "SKILL.md").exists()


@pytest.mark.asyncio
async def test_skill_replace_and_read(tmp_path):
    store = ExtensionStore(tmp_path)
    store.ensure_dirs()
    store.unpack_skill_zip("sk_1", zip_bytes(SKILL_FILES), "glab-cli")
    # 全量替换：新包没有 refs/gitlab.md，替换后旧文件消失
    new_files = {"SKILL.md": "---\nname: glab-cli\ndescription: 新描述\n---"}
    description = store.unpack_skill_zip("sk_1", zip_bytes(new_files), "glab-cli")
    assert description == "新描述"
    assert not (store.skill_dir("sk_1") / "refs").exists()
    # 读文件：正常 / 越界 / 缺失 / 二进制
    assert store.read_skill_file("sk_1", "SKILL.md").startswith("---")
    with pytest.raises(SkillFileError, match="越界"):
        store.read_skill_file("sk_1", "../../escape.md")
    with pytest.raises(SkillFileError, match="不存在"):
        store.read_skill_file("sk_1", "missing.md")
    (store.skill_dir("sk_1") / "blob.bin").write_bytes(b"\x00\x01\xff")
    with pytest.raises(SkillFileError, match="二进制"):
        store.read_skill_file("sk_1", "blob.bin")
    # 删除
    store.delete_skill_dir("sk_1")
    assert not store.skill_dir("sk_1").exists()


@pytest.mark.asyncio
async def test_staging_lifecycle(tmp_path):
    store = ExtensionStore(tmp_path)
    store.ensure_dirs()
    staging = store.new_staging_dir("sy_1")
    (staging / "manifest.json").write_text("{}", encoding="utf-8")
    store.drop_staging_dir("sy_1")
    assert not staging.exists()
    # 残留清理：孤儿目录全部删除
    store.new_staging_dir("sy_dead1")
    store.new_staging_dir("sy_dead2")
    assert store.cleanup_staging() == 2
    assert store.cleanup_staging() == 0


# ---- frontmatter 解析（公共小件）----


def test_parse_frontmatter_shapes():
    meta, body = parse_frontmatter("---\nname: a\ndescription: '带引号'\n---\n正文")
    assert meta == {"name": "a", "description": "带引号"}
    assert body == "正文"
    meta2, body2 = parse_frontmatter("没有 frontmatter")
    assert meta2 == {} and body2 == "没有 frontmatter"
    # 未闭合的 frontmatter：整体当正文
    meta3, _ = parse_frontmatter("---\nname: a\n没有结束标记")
    assert meta3 == {}
