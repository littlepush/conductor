"""baton sync（provision.py）单测：布局表 / 翻译器 / 三种写入方式 / 命令接线。

覆盖（设计 §8 E1.1 / E1.2 / E1.3 验证清单）：
- 布局表与 config_layout JSON 形态（agents_md / mcp / skills 三个维度）；
- 三家 MCP 格式翻译器（opencode 恒写 enabled: true、空 headers / env 不落键）；
- JSONC 剥注释（URL 里的 // 不误删）；
- whole-file：written / unchanged / removed（含删除前备份、目标缺失的清理指令）；
- key-merge：托管条目写入、非托管条目保留、深度相等跳过（保住用户格式）、
  JSONC 注释丢失提示、解析双败记 failed 不写入；
- dir-overlay：skills 目录替换 / unchanged / 非托管保留、
  共享路径三家去重（物理只写一次）；
- 命令接线：退出码 0 / 2 / 4、--dry-run 零写盘、--json 结果结构、
  未收录 provider → ok=false + 退出码 4、--provider 未收录 → 退出码 2；
- metadata 失败条目携带 config_layout。
"""

import json
from pathlib import Path

import pytest

from baton.cli import main
from baton.metadata.model import make_failure
from baton.provision import (
    CONFIG_LAYOUTS,
    KIND_AGENTS_MD,
    KIND_MCP,
    KIND_SKILLS,
    SHARED_AGENTS_MD_TARGET,
    SyncError,
    config_layout_json,
    load_manifest,
    render_sync_human,
    run_sync,
    strip_jsonc_comments,
    translate_mcp_entry,
)


def make_home(tmp_path: Path) -> Path:
    """fake home：布局表各路径的展开基准（~/.config/opencode 等都在其下）。"""
    home = tmp_path / "home"
    home.mkdir()
    return home


def write_file(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def manifest_dict(*, shared: dict | None = None, **providers) -> dict:
    return {
        "manifest_version": 2,
        "generated_at": "2026-11-06T10:00:00+08:00",
        "shared": shared or {},
        "providers": providers,
    }


def target_of(result: dict, provider: str, kind: str) -> dict:
    """取某 provider 某 kind 的目标结果（结果恒报满三类目标）。"""
    entry = next(x for x in result["providers"] if x["provider"] == provider)
    return next(t for t in entry["targets"] if t["kind"] == kind)


def shared_target_of(result: dict) -> dict:
    """Return the shared AGENTS.md target result."""
    return result["shared"]["targets"][0]


# ---- 布局表与 config_layout ----


def test_config_layout_json_shape():
    assert SHARED_AGENTS_MD_TARGET.path == "~/.agents/AGENTS.md"
    op = config_layout_json("opencode")
    assert op["agents_md"]["path"] == "~/.config/opencode/AGENTS.md"
    assert op["agents_md"]["write_mode"] == "whole-file"
    assert op["mcp"]["format"] == "opencode-jsonc"
    assert op["mcp"]["key_path"] == ["mcp"]
    assert op["skills"]["path"] == "~/.agents/skills"
    assert "agents" not in op
    kimi = config_layout_json("kimi")
    assert kimi["skills"] is not None
    assert kimi["mcp"]["key_path"] == ["mcpServers"]
    zcode = config_layout_json("zcode")
    assert zcode["mcp"]["key_path"] == ["mcp", "servers"]
    assert config_layout_json("unknown") is None


def test_config_layouts_share_skills_path():
    # 三家共享 ~/.agents/skills（kimi 用户级另扫描 ~/.kimi-code/skills/ 不入表）
    paths = {name: CONFIG_LAYOUTS[name].skills.path for name in ("opencode", "kimi", "zcode")}
    assert len(set(paths.values())) == 1


# ---- 翻译器 ----


def test_translate_opencode_http_always_enabled():
    native = translate_mcp_entry(
        "opencode-jsonc", {"name": "penpot", "type": "http", "url": "https://x", "headers": {}}
    )
    assert native == {"type": "remote", "url": "https://x", "enabled": True}


def test_translate_opencode_stdio_env():
    native = translate_mcp_entry(
        "opencode-jsonc",
        {"name": "runner", "type": "stdio", "command": ["npx", "-y", "r"], "env": {"K": "V"}},
    )
    assert native == {
        "type": "local",
        "command": ["npx", "-y", "r"],
        "env": {"K": "V"},
        "enabled": True,
    }


def test_translate_kimi_shapes():
    http = translate_mcp_entry("kimi-json", {"type": "http", "url": "https://x"})
    assert http == {"transport": "http", "url": "https://x"}
    stdio = translate_mcp_entry("kimi-json", {"type": "stdio", "command": ["kimi", "serve"]})
    assert stdio == {"command": "kimi", "args": ["serve"]}


def test_translate_zcode_shapes():
    http = translate_mcp_entry("zcode-json", {"type": "http", "url": "https://x"})
    assert http == {"type": "http", "url": "https://x", "protocolVersion": "legacy"}
    stdio = translate_mcp_entry(
        "zcode-json", {"type": "stdio", "command": ["run"], "env": {"A": "B"}}
    )
    assert stdio == {"command": "run", "args": [], "env": {"A": "B"}}


def test_translate_rejects_bad_entries():
    from baton.provision import TargetFailed

    with pytest.raises(TargetFailed):
        translate_mcp_entry("opencode-jsonc", {"type": "http"})
    with pytest.raises(TargetFailed):
        translate_mcp_entry("opencode-jsonc", {"type": "stdio", "command": []})
    with pytest.raises(TargetFailed):
        translate_mcp_entry("opencode-jsonc", {"type": "weird"})


# ---- JSONC 剥注释 ----


def test_strip_jsonc_keeps_urls_inside_strings():
    text = '{"a": "https://x/y", /* c */ "b": 1} // tail'
    assert json.loads(strip_jsonc_comments(text)) == {"a": "https://x/y", "b": 1}


# ---- whole-file ----


def test_shared_agents_md_write_preserves_provider_files(tmp_path):
    home = make_home(tmp_path)
    shared_target = home / ".agents/AGENTS.md"
    provider_targets = [
        write_file(home / ".config/opencode/AGENTS.md", "opencode local"),
        write_file(home / ".kimi-code/AGENTS.md", "kimi local"),
        write_file(home / ".zcode/AGENTS.md", "zcode local"),
    ]

    result, failed = run_sync(
        manifest_dict(shared={"agents_md": {"content": "shared rules"}}),
        tmp_path,
        home=str(home),
    )

    assert not failed
    assert shared_target.read_text(encoding="utf-8") == "shared rules"
    assert shared_target_of(result)["action"] == "written"
    assert [path.read_text(encoding="utf-8") for path in provider_targets] == [
        "opencode local",
        "kimi local",
        "zcode local",
    ]


def test_shared_agents_md_is_not_limited_by_provider_filter(tmp_path):
    home = make_home(tmp_path)
    result, failed = run_sync(
        manifest_dict(
            shared={"agents_md": {"content": "shared rules"}},
            opencode={"agents_md": {"content": "opencode section"}},
            kimi={"agents_md": {"content": "kimi section"}},
        ),
        tmp_path,
        provider_filter=["kimi"],
        home=str(home),
    )

    assert not failed
    assert shared_target_of(result)["action"] == "written"
    assert (home / ".agents/AGENTS.md").read_text(encoding="utf-8") == "shared rules"
    assert not (home / ".config/opencode/AGENTS.md").exists()
    assert (home / ".kimi-code/AGENTS.md").read_text(encoding="utf-8") == "kimi section"


def test_shared_agents_md_failure_is_reported(tmp_path):
    home = make_home(tmp_path)
    write_file(home / ".agents", "blocks shared directory")

    result, failed = run_sync(
        manifest_dict(shared={"agents_md": {"content": "shared rules"}}),
        tmp_path,
        home=str(home),
    )

    assert failed
    assert result["providers"] == []
    assert result["shared"]["ok"] is False
    assert shared_target_of(result)["action"] == "failed"


def test_shared_agents_md_remove_preserves_provider_files(tmp_path):
    home = make_home(tmp_path)
    shared_target = write_file(home / ".agents/AGENTS.md", "shared rules")
    provider_target = write_file(home / ".config/opencode/AGENTS.md", "opencode local")

    result, failed = run_sync(
        manifest_dict(shared={"agents_md": {"remove": True}}),
        tmp_path,
        home=str(home),
    )

    assert not failed
    assert not shared_target.exists()
    assert shared_target_of(result)["action"] == "removed"
    assert provider_target.read_text(encoding="utf-8") == "opencode local"


def test_whole_file_write_and_unchanged(tmp_path):
    home = make_home(tmp_path)
    target = home / ".config/opencode/AGENTS.md"
    spec = {"content": "全局指令\n"}
    result, failed = run_sync(manifest_dict(opencode={"agents_md": spec}), tmp_path, home=str(home))
    assert not failed
    assert target.read_text(encoding="utf-8") == "全局指令\n"
    tg = target_of(result, "opencode", KIND_AGENTS_MD)
    assert tg["action"] == "written"
    # 权限 0600（可能含令牌 / 内网信息的文件）
    assert (target.stat().st_mode & 0o777) == 0o600
    # 内容一致 → unchanged，无备份
    result2, failed2 = run_sync(
        manifest_dict(opencode={"agents_md": spec}), tmp_path, home=str(home)
    )
    assert not failed2
    tg2 = target_of(result2, "opencode", KIND_AGENTS_MD)
    assert tg2["action"] == "unchanged"
    assert not list(target.parent.glob("*.conductor-bak"))


def test_whole_file_rewrite_makes_backup(tmp_path):
    home = make_home(tmp_path)
    target = write_file(home / ".zcode/AGENTS.md", "旧内容")
    result, failed = run_sync(
        manifest_dict(zcode={"agents_md": {"content": "新内容"}}), tmp_path, home=str(home)
    )
    assert not failed
    assert target.read_text(encoding="utf-8") == "新内容"
    bak = target.with_name(target.name + ".conductor-bak")
    assert bak.read_text(encoding="utf-8") == "旧内容"
    tg = target_of(result, "zcode", KIND_AGENTS_MD)
    assert tg["action"] == "written" and "conductor-bak" in tg["detail"]


def test_whole_file_remove_cleans_residual(tmp_path):
    home = make_home(tmp_path)
    target = write_file(home / ".kimi-code/AGENTS.md", "曾经管理过的指令")
    result, failed = run_sync(
        manifest_dict(kimi={"agents_md": {"remove": True}}), tmp_path, home=str(home)
    )
    assert not failed
    assert not target.exists()
    tg = target_of(result, "kimi", KIND_AGENTS_MD)
    assert tg["action"] == "removed"
    bak = target.with_name(target.name + ".conductor-bak")
    assert bak.read_text(encoding="utf-8") == "曾经管理过的指令"


def test_whole_file_remove_when_already_gone(tmp_path):
    home = make_home(tmp_path)
    result, failed = run_sync(
        manifest_dict(kimi={"agents_md": {"remove": True}}), tmp_path, home=str(home)
    )
    assert not failed
    tg = target_of(result, "kimi", KIND_AGENTS_MD)
    assert tg["action"] == "removed"
    assert "does not exist" in tg["detail"]


# ---- key-merge ----


OPENCODE_JSONC = """{
  // 顶层注释（用户手写）
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "doubao-search": {"type": "local", "command": ["dv"], "enabled": true},
    "penpot": {"type": "remote", "url": "https://penpot.example/mcp?userToken=old", "enabled": true}
  },
  "theme": "dark"
}"""


def test_key_merge_preserves_other_keys_and_entries(tmp_path):
    home = make_home(tmp_path)
    target = write_file(home / ".config/opencode/opencode.jsonc", OPENCODE_JSONC)
    manifest = manifest_dict(
        opencode={
            "mcp": {
                "entries": [
                    {
                        "name": "penpot",
                        "type": "http",
                        "url": "https://penpot.example/mcp?userToken=new",
                    }
                ],
            }
        }
    )
    result, failed = run_sync(manifest, tmp_path, home=str(home))
    assert not failed
    data = json.loads(strip_jsonc_comments(target.read_text(encoding="utf-8")))
    # 托管条目按统一形态翻译（恒写 enabled: true）
    assert data["mcp"]["penpot"] == {
        "type": "remote",
        "url": "https://penpot.example/mcp?userToken=new",
        "enabled": True,
    }
    # 非托管条目与其他键保留
    assert data["mcp"]["doubao-search"] == {"type": "local", "command": ["dv"], "enabled": True}
    assert data["theme"] == "dark" and "$schema" in data
    tg = target_of(result, "opencode", KIND_MCP)
    assert tg["action"] == "written"


def test_key_merge_deep_equal_keeps_user_formatting(tmp_path):
    home = make_home(tmp_path)
    target = write_file(home / ".config/opencode/opencode.jsonc", OPENCODE_JSONC)
    before = target.read_text(encoding="utf-8")
    manifest = manifest_dict(
        opencode={
            "mcp": {
                "entries": [
                    {
                        "name": "penpot",
                        "type": "http",
                        "url": "https://penpot.example/mcp?userToken=old",
                    }
                ]
            }
        }
    )
    result, failed = run_sync(manifest, tmp_path, home=str(home))
    assert not failed
    # 统一形态翻译结果与现值深度相等 → 跳过写入，用户手写格式与注释原样保留
    tg = target_of(result, "opencode", KIND_MCP)
    assert tg["action"] == "unchanged"
    assert target.read_text(encoding="utf-8") == before


def test_key_merge_comment_loss_noted_in_detail(tmp_path):
    home = make_home(tmp_path)
    target = write_file(home / ".config/opencode/opencode.jsonc", OPENCODE_JSONC)
    manifest = manifest_dict(
        opencode={"mcp": {"entries": [{"name": "penpot", "type": "http", "url": "https://n"}]}}
    )
    result, failed = run_sync(manifest, tmp_path, home=str(home))
    assert not failed
    tg = target_of(result, "opencode", KIND_MCP)
    assert tg["action"] == "written"
    assert "lost after rewrite" in tg["detail"]
    # 写回后仍是合法 JSON（注释已被剥掉），备份可恢复原文
    json.loads(target.read_text(encoding="utf-8"))
    bak = target.with_name(target.name + ".conductor-bak")
    assert "// 顶层注释" in bak.read_text(encoding="utf-8")


def test_key_merge_zcode_nested_key(tmp_path):
    home = make_home(tmp_path)
    target = write_file(
        home / ".zcode/cli/config.json",
        json.dumps(
            {"plugins": {"a": 1}, "mcp": {"servers": {"old": {"type": "http", "url": "u"}}}}
        ),
    )
    manifest = manifest_dict(
        zcode={
            "mcp": {
                "entries": [{"name": "penpot", "type": "http", "url": "https://p"}],
                "remove": ["old"],
            }
        }
    )
    result, failed = run_sync(manifest, tmp_path, home=str(home))
    assert not failed
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["plugins"] == {"a": 1}
    assert "old" not in data["mcp"]["servers"]
    assert data["mcp"]["servers"]["penpot"]["protocolVersion"] == "legacy"
    tg = target_of(result, "zcode", KIND_MCP)
    assert tg["action"] == "written"


def test_key_merge_creates_missing_file_and_parents(tmp_path):
    home = make_home(tmp_path)
    target = home / ".kimi-code/mcp.json"
    manifest = manifest_dict(
        kimi={"mcp": {"entries": [{"name": "kimi-cu", "type": "http", "url": "https://c"}]}}
    )
    result, failed = run_sync(manifest, tmp_path, home=str(home))
    assert not failed
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data == {"mcpServers": {"kimi-cu": {"transport": "http", "url": "https://c"}}}
    tg = target_of(result, "kimi", KIND_MCP)
    assert tg["action"] == "written"
    assert (target.stat().st_mode & 0o777) == 0o600


def test_key_merge_unparsable_file_fails_without_write(tmp_path):
    home = make_home(tmp_path)
    target = write_file(home / ".kimi-code/mcp.json", "这不是 JSON {{{")
    manifest = manifest_dict(
        kimi={"mcp": {"entries": [{"name": "x", "type": "http", "url": "https://x"}]}}
    )
    result, failed = run_sync(manifest, tmp_path, home=str(home))
    assert failed
    tg = target_of(result, "kimi", KIND_MCP)
    assert tg["action"] == "failed"
    assert "not valid JSON" in tg["detail"]
    assert target.read_text(encoding="utf-8") == "这不是 JSON {{{"


def test_key_merge_remove_only(tmp_path):
    home = make_home(tmp_path)
    target = write_file(
        home / ".kimi-code/mcp.json",
        json.dumps(
            {
                "mcpServers": {
                    "gone": {"transport": "http", "url": "u"},
                    "keep": {"transport": "http", "url": "k"},
                }
            }
        ),
    )
    result, failed = run_sync(
        manifest_dict(kimi={"mcp": {"entries": [], "remove": ["gone"]}}), tmp_path, home=str(home)
    )
    assert not failed
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data == {"mcpServers": {"keep": {"transport": "http", "url": "k"}}}
    tg = target_of(result, "kimi", KIND_MCP)
    assert tg["action"] == "written"


# ---- dir-overlay ----


def build_skill(src_root: Path, name: str, files: dict[str, str]) -> Path:
    skill_dir = src_root / name
    for rel, text in files.items():
        write_file(skill_dir / rel, text)
    return skill_dir


def test_dir_overlay_skills_write_and_preserve_foreign(tmp_path):
    home = make_home(tmp_path)
    staging = tmp_path / "staging"
    build_skill(staging / "skills", "glab-cli", {"SKILL.md": "---\nname: glab-cli\n---"})
    write_file(home / ".agents/skills/用户手建/keep.md", "非托管")
    manifest = manifest_dict(
        opencode={"skills": {"items": [{"name": "glab-cli", "source": "skills/glab-cli/"}]}}
    )
    result, failed = run_sync(manifest, staging, home=str(home))
    assert not failed
    dst = home / ".agents/skills/glab-cli"
    assert (dst / "SKILL.md").read_text(encoding="utf-8").startswith("---")
    assert (home / ".agents/skills/用户手建/keep.md").exists()
    # 目录 0755 / 文件 0644
    assert (dst.stat().st_mode & 0o777) == 0o755
    assert ((dst / "SKILL.md").stat().st_mode & 0o777) == 0o644
    tg = target_of(result, "opencode", KIND_SKILLS)
    assert tg["action"] == "written"


def test_dir_overlay_skills_update_replaces_tree(tmp_path):
    home = make_home(tmp_path)
    staging = tmp_path / "staging"
    build_skill(staging / "skills", "glab-cli", {"SKILL.md": "v1"})
    manifest = manifest_dict(
        opencode={"skills": {"items": [{"name": "glab-cli", "source": "skills/glab-cli/"}]}}
    )
    run_sync(manifest, staging, home=str(home))
    # 内容变化后再分发：树内容被替换（含删除旧文件）
    build_skill(staging / "skills", "glab-cli", {"SKILL.md": "v2", "extra.md": "新文件"})
    write_file(home / ".agents/skills/glab-cli/stale.md", "旧附属文件")
    result, failed = run_sync(manifest, staging, home=str(home))
    assert not failed
    dst = home / ".agents/skills/glab-cli"
    assert (dst / "SKILL.md").read_text(encoding="utf-8") == "v2"
    assert (dst / "extra.md").read_text(encoding="utf-8") == "新文件"
    assert not (dst / "stale.md").exists()
    tg = target_of(result, "opencode", KIND_SKILLS)
    assert tg["action"] == "written"


def test_dir_overlay_skills_unchanged(tmp_path):
    home = make_home(tmp_path)
    staging = tmp_path / "staging"
    build_skill(staging / "skills", "glab-cli", {"SKILL.md": "v1"})
    manifest = manifest_dict(
        opencode={"skills": {"items": [{"name": "glab-cli", "source": "skills/glab-cli/"}]}}
    )
    run_sync(manifest, staging, home=str(home))
    result, failed = run_sync(manifest, staging, home=str(home))
    assert not failed
    tg = target_of(result, "opencode", KIND_SKILLS)
    assert tg["action"] == "unchanged"


def test_dir_overlay_skills_remove_only_managed(tmp_path):
    home = make_home(tmp_path)
    staging = tmp_path / "staging"
    write_file(home / ".agents/skills/old-skill/SKILL.md", "托管过")
    write_file(home / ".agents/skills/手建/SKILL.md", "非托管")
    manifest = manifest_dict(opencode={"skills": {"items": [], "remove": ["old-skill"]}})
    result, failed = run_sync(manifest, staging, home=str(home))
    assert not failed
    assert not (home / ".agents/skills/old-skill").exists()
    assert (home / ".agents/skills/手建/SKILL.md").exists()
    tg = target_of(result, "opencode", KIND_SKILLS)
    assert tg["action"] == "removed"


def test_shared_skills_path_physically_written_once(tmp_path):
    home = make_home(tmp_path)
    staging = tmp_path / "staging"
    build_skill(staging / "skills", "glab-cli", {"SKILL.md": "共享技能"})
    spec = {"skills": {"items": [{"name": "glab-cli", "source": "skills/glab-cli/"}]}}
    manifest = manifest_dict(opencode=spec, kimi=spec, zcode=spec)
    result, failed = run_sync(manifest, staging, home=str(home))
    assert not failed
    # 三家都报 written（结果各自归名），物理目录只存在一份
    for provider in result["providers"]:
        skills_target = next(t for t in provider["targets"] if t["kind"] == KIND_SKILLS)
        assert skills_target["action"] == "written"
    assert (home / ".agents/skills/glab-cli/SKILL.md").read_text(encoding="utf-8") == "共享技能"


# ---- manifest 校验与命令接线 ----


def test_load_manifest_rejects_bad_shapes(tmp_path):
    with pytest.raises(SyncError):
        load_manifest(str(tmp_path / "none.json"))
    bad_version = tmp_path / "v.json"
    bad_version.write_text(
        json.dumps({"manifest_version": 1, "shared": {}, "providers": {}}),
        encoding="utf-8",
    )
    with pytest.raises(SyncError):
        load_manifest(str(bad_version))
    missing_shared = tmp_path / "missing-shared.json"
    missing_shared.write_text(
        json.dumps({"manifest_version": 2, "providers": {}}), encoding="utf-8"
    )
    with pytest.raises(SyncError):
        load_manifest(str(missing_shared))
    bad_source = tmp_path / "s.json"
    bad_source.write_text(
        json.dumps(
            manifest_dict(opencode={"skills": {"items": [{"name": "x", "source": "/abs/path"}]}})
        ),
        encoding="utf-8",
    )
    with pytest.raises(SyncError):
        load_manifest(str(bad_source))
    empty_mcp = tmp_path / "e.json"
    empty_mcp.write_text(
        json.dumps(manifest_dict(opencode={"mcp": {"entries": [], "remove": []}})), encoding="utf-8"
    )
    with pytest.raises(SyncError):
        load_manifest(str(empty_mcp))


def write_manifest(tmp_path: Path, payload: dict) -> str:
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return str(path)


def test_cli_sync_dry_run_writes_nothing(tmp_path, capsys):
    home = make_home(tmp_path)
    # manifest 在 tmp_path 根下，source 相对路径以 manifest 所在目录为基准
    build_skill(tmp_path / "skills", "glab-cli", {"SKILL.md": "x"})
    path = write_manifest(
        tmp_path,
        manifest_dict(
            shared={"agents_md": {"content": "shared rules"}},
            opencode={
                "agents_md": {"content": "新全文"},
                "skills": {"items": [{"name": "glab-cli", "source": "skills/glab-cli/"}]},
            },
        ),
    )
    code = main(["sync", "--manifest", path, "--home", str(home), "--dry-run"])
    assert code == 0
    assert not (home / ".agents/AGENTS.md").exists()
    assert not (home / ".config/opencode/AGENTS.md").exists()
    assert not (home / ".agents/skills/glab-cli").exists()
    out = capsys.readouterr().out
    assert "planned" in out


def test_cli_sync_json_shape_and_exit_codes(tmp_path, capsys):
    home = make_home(tmp_path)
    path = write_manifest(tmp_path, manifest_dict(kimi={"agents_md": {"content": "kimi 指令"}}))
    code = main(["sync", "--manifest", path, "--home", str(home), "--json"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["dry_run"] is False
    assert payload["shared"] is None
    (provider,) = payload["providers"]
    assert provider["provider"] == "kimi" and provider["ok"] is True
    kinds = {t["kind"] for t in provider["targets"]}
    assert kinds == {"agents_md", "mcp", "skills"}
    by_kind = {t["kind"]: t for t in provider["targets"]}
    assert by_kind["agents_md"]["action"] == "written"
    assert (
        by_kind["mcp"]["action"] == "skipped"
        and "no content of this kind" in by_kind["mcp"]["detail"]
    )
    # 结果里只有名字与路径，不回显配置值
    assert "kimi 指令" not in json.dumps(payload, ensure_ascii=False)


def test_cli_sync_partial_failure_exit_4(tmp_path, capsys):
    home = make_home(tmp_path)
    write_file(home / ".kimi-code/mcp.json", "坏文件 {{{")
    path = write_manifest(
        tmp_path,
        manifest_dict(
            kimi={
                "agents_md": {"content": "ok 的目标"},
                "mcp": {"entries": [{"name": "x", "type": "http", "url": "https://x"}]},
            }
        ),
    )
    code = main(["sync", "--manifest", path, "--home", str(home), "--json"])
    assert code == 4
    payload = json.loads(capsys.readouterr().out)
    (provider,) = payload["providers"]
    assert provider["ok"] is False
    by_kind = {t["kind"]: t for t in provider["targets"]}
    assert by_kind["mcp"]["action"] == "failed"
    assert by_kind["agents_md"]["action"] == "written"


def test_cli_sync_unknown_provider_in_manifest_exit_4(tmp_path, capsys):
    home = make_home(tmp_path)
    path = write_manifest(tmp_path, manifest_dict(claude={"agents_md": {"content": "布局表外"}}))
    code = main(["sync", "--manifest", path, "--home", str(home), "--json"])
    assert code == 4
    payload = json.loads(capsys.readouterr().out)
    (provider,) = payload["providers"]
    assert provider["ok"] is False and "not in the baton layout table" in provider["error"]


def test_cli_sync_unknown_provider_flag_exit_2(tmp_path, capsys):
    home = make_home(tmp_path)
    path = write_manifest(tmp_path, manifest_dict(opencode={"agents_md": {"content": "x"}}))
    code = main(["sync", "--manifest", path, "--home", str(home), "--provider", "claude"])
    assert code == 2
    assert "not in the layout table" in capsys.readouterr().err


def test_cli_sync_missing_manifest_exit_2(tmp_path, capsys):
    code = main(["sync", "--manifest", str(tmp_path / "none.json")])
    assert code == 2
    err = capsys.readouterr().err
    assert "does not exist" in err


def test_cli_sync_provider_filter_limits_scope(tmp_path, capsys):
    home = make_home(tmp_path)
    path = write_manifest(
        tmp_path,
        manifest_dict(
            shared={"agents_md": {"content": "shared rules"}},
            opencode={"agents_md": {"content": "opencode 全文"}},
            kimi={"agents_md": {"content": "kimi 全文"}},
        ),
    )
    code = main(["sync", "--manifest", path, "--home", str(home), "--json", "--provider", "kimi"])
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    names = [p["provider"] for p in payload["providers"]]
    assert names == ["kimi"]
    assert (home / ".agents/AGENTS.md").read_text(encoding="utf-8") == "shared rules"
    assert not (home / ".config/opencode/AGENTS.md").exists()
    assert (home / ".kimi-code/AGENTS.md").read_text(encoding="utf-8") == "kimi 全文"


def test_render_sync_human_lines(tmp_path):
    home = make_home(tmp_path)
    result, _ = run_sync(
        manifest_dict(
            shared={"agents_md": {"content": "shared"}},
            opencode={"agents_md": {"content": "全文"}},
        ),
        tmp_path,
        home=str(home),
    )
    text = render_sync_human(result)
    assert "== shared ==" in text
    assert "== provider: opencode ==" in text
    assert "agents_md" in text and "written" in text


# ---- metadata 契约携带 config_layout ----


def test_make_failure_serializes_config_layout():
    failure = make_failure("opencode", "deadline_exceeded", "超时")
    failure.config_layout = config_layout_json("opencode")
    data = failure.to_dict()
    assert data["ok"] is False
    assert data["config_layout"]["mcp"]["path"] == "~/.config/opencode/opencode.jsonc"
