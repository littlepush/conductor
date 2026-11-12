"""cursor-fs 采集通道测试：CLI 技能源全目录的 skills 磁盘发现。"""

import asyncio
from pathlib import Path

from baton.metadata.cursor_fs import CursorFsCollector
from baton.metadata.model import ChannelResult


def _make_skill(root: Path, name: str, description: str) -> None:
    skill_dir = root / name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n正文不进输出\n",
        encoding="utf-8",
    )


def _collect(cursor_root: Path, external_home: Path) -> ChannelResult:
    collector = CursorFsCollector(
        entry=None,
        home_resolver=lambda: str(cursor_root),
        external_home_resolver=lambda: external_home,
    )
    return asyncio.run(collector.collect("/any/cwd"))


def test_collects_skills_from_builtin_dir(tmp_path: Path) -> None:
    """收录规则：frontmatter name / description 必填，正文不进输出。"""
    home = tmp_path / "cursor"
    skills = home / "skills-cursor"
    _make_skill(skills, "create-rule", "Create Cursor rules")
    _make_skill(skills, "autopilot", "Keep a PR merge-ready")
    result = _collect(home, tmp_path / "external")
    assert result.channel == "cursor-fs"
    assert [s.name for s in result.skills] == ["autopilot", "create-rule"]
    assert result.skills[0].description == "Keep a PR merge-ready"
    assert result.models == [] and result.agents == [] and result.commands == []
    assert result.warnings == []


def test_missing_description_skipped(tmp_path: Path) -> None:
    """缺 description（或缺 name）的技能跳过，不影响其余收录。"""
    home = tmp_path / "cursor"
    skills = home / "skills-cursor"
    _make_skill(skills, "good", "有描述")
    bad = skills / "bad"
    bad.mkdir()
    (bad / "SKILL.md").write_text("---\nname: bad\n---\n", encoding="utf-8")
    result = _collect(home, tmp_path / "external")
    assert [s.name for s in result.skills] == ["good"]


def test_all_sources_missing_is_empty_with_warning(tmp_path: Path) -> None:
    """全部技能源目录都不存在（CLI 未装 / 版本差异）：空结果 + 一条 warning。"""
    result = _collect(tmp_path / "nowhere", tmp_path / "external")
    assert result.skills == []
    assert len(result.warnings) == 1
    assert "skills-cursor" in result.warnings[0]


def test_scans_all_sources(tmp_path: Path) -> None:
    """六个扫描源（Issue #173）：cursor 双目录 + 外部四个工具目录都参与收录。"""
    home = tmp_path / "cursor"
    external = tmp_path / "external"
    _make_skill(home / "skills", "user-personal", "cursor 用户个人技能")
    _make_skill(home / "skills-cursor", "builtin-one", "CLI 内置技能")
    _make_skill(external / ".claude" / "skills", "from-claude", "claude 目录技能")
    _make_skill(external / ".codex" / "skills", "from-codex", "codex 目录技能")
    _make_skill(external / ".grok" / "skills", "from-grok", "grok 目录技能")
    _make_skill(external / ".agents" / "skills", "shared-one", "跨工具共享技能")
    result = _collect(home, external)
    assert sorted(s.name for s in result.skills) == [
        "builtin-one",
        "from-claude",
        "from-codex",
        "from-grok",
        "shared-one",
        "user-personal",
    ]
    assert result.warnings == []


def test_shared_agents_dir_scanned(tmp_path: Path) -> None:
    """共享目录 ~/.agents/skills 参与扫描（2026-11-13 真机核实 cursor 已识别）。"""
    home = tmp_path / "cursor"
    external = tmp_path / "external"
    _make_skill(home / "skills-cursor", "builtin-one", "内置技能")
    _make_skill(external / ".agents" / "skills", "gitlab-ci", "共享目录技能")
    result = _collect(home, external)
    # 收录顺序 = 扫描源顺序：共享目录（第 5 源）先于内置目录（第 6 源）
    assert [s.name for s in result.skills] == ["gitlab-ci", "builtin-one"]


def test_same_name_first_source_wins(tmp_path: Path) -> None:
    """同名技能先到者优先：扫描顺序照抄 cursor CLI 技能源列表（cursor/skills 最先）。"""
    home = tmp_path / "cursor"
    external = tmp_path / "external"
    _make_skill(home / "skills", "dup", "cursor 用户目录版本")
    _make_skill(home / "skills-cursor", "dup", "内置目录版本")
    _make_skill(external / ".agents" / "skills", "dup", "共享目录版本")
    result = _collect(home, external)
    assert [s.name for s in result.skills if s.name == "dup"] == ["dup"]
    assert result.skills[0].description == "cursor 用户目录版本"


def test_external_dirs_follow_real_home_not_cursor_config_dir(tmp_path: Path) -> None:
    """外部目录固定真实系统主目录：CURSOR_CONFIG_DIR 转移不影响它们（kimi-fs 同约定）。"""
    moved_cursor_root = tmp_path / "moved-cursor"
    real_home = tmp_path / "real-home"
    _make_skill(moved_cursor_root / "skills-cursor", "builtin-one", "内置技能")
    _make_skill(real_home / ".agents" / "skills", "shared-one", "共享技能")
    result = _collect(moved_cursor_root, real_home)
    assert sorted(s.name for s in result.skills) == ["builtin-one", "shared-one"]


def test_partial_sources_missing_no_warning(tmp_path: Path) -> None:
    """部分源目录缺失是常态（各机器差异），不告警；存在的源正常收录。"""
    home = tmp_path / "cursor"
    external = tmp_path / "external"
    _make_skill(external / ".agents" / "skills", "shared-one", "共享技能")
    result = _collect(home, external)  # home 下任何目录都没建
    assert [s.name for s in result.skills] == ["shared-one"]
    assert result.warnings == []
