"""cursor-fs 采集通道测试：CLI 内置技能目录的 skills 磁盘发现。"""

from pathlib import Path

from baton.metadata.cursor_fs import CursorFsCollector


def _make_skill(root: Path, name: str, description: str) -> None:
    skill_dir = root / name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n正文不进输出\n",
        encoding="utf-8",
    )


def test_collects_skills_from_builtin_dir(tmp_path: Path) -> None:
    """收录规则：frontmatter name / description 必填，正文不进输出。"""
    home = tmp_path / "cursor"
    skills = home / "skills-cursor"
    _make_skill(skills, "create-rule", "Create Cursor rules")
    _make_skill(skills, "autopilot", "Keep a PR merge-ready")
    collector = CursorFsCollector(entry=None, home_resolver=lambda: str(home))
    result = __import__("asyncio").run(collector.collect("/any/cwd"))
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
    collector = CursorFsCollector(entry=None, home_resolver=lambda: str(home))
    result = __import__("asyncio").run(collector.collect("/any/cwd"))
    assert [s.name for s in result.skills] == ["good"]


def test_missing_dir_is_empty_with_warning(tmp_path: Path) -> None:
    """目录不存在（CLI 未装 / 版本差异）：空结果 + 一条 warning。"""
    collector = CursorFsCollector(entry=None, home_resolver=lambda: str(tmp_path / "nowhere"))
    result = __import__("asyncio").run(collector.collect("/any/cwd"))
    assert result.skills == []
    assert len(result.warnings) == 1
    assert "skills-cursor" in result.warnings[0]


def test_shared_agents_dir_not_scanned(tmp_path: Path) -> None:
    """共享目录 ~/.agents/skills 不被 cursor 识别（真机核实），不在扫描范围。"""
    home = tmp_path / "cursor"
    _make_skill(home / "skills-cursor", "builtin-one", "内置技能")
    collector = CursorFsCollector(entry=None, home_resolver=lambda: str(home))
    result = __import__("asyncio").run(collector.collect("/any/cwd"))
    assert [s.name for s in result.skills] == ["builtin-one"]
