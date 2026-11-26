"""Test cursor fs module."""

import asyncio
from pathlib import Path

from baton.metadata.cursor_fs import CursorFsCollector
from baton.metadata.model import ChannelResult


def _make_skill(root: Path, name: str, description: str) -> None:
    skill_dir = root / name
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\nbody exclude output\n",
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
    """Test that collects skills from builtin dir."""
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
    """Test that missing description skipped."""
    home = tmp_path / "cursor"
    skills = home / "skills-cursor"
    _make_skill(skills, "good", "with description")
    bad = skills / "bad"
    bad.mkdir()
    (bad / "SKILL.md").write_text("---\nname: bad\n---\n", encoding="utf-8")
    result = _collect(home, tmp_path / "external")
    assert [s.name for s in result.skills] == ["good"]


def test_all_sources_missing_is_empty_with_warning(tmp_path: Path) -> None:
    """Test that all sources missing is empty with warning."""
    result = _collect(tmp_path / "nowhere", tmp_path / "external")
    assert result.skills == []
    assert len(result.warnings) == 1
    assert "skills-cursor" in result.warnings[0]


def test_scans_all_sources(tmp_path: Path) -> None:
    """Test that scans all sources."""
    home = tmp_path / "cursor"
    external = tmp_path / "external"
    _make_skill(home / "skills", "user-personal", "cursor user mist marsh bay wave")
    _make_skill(home / "skills-cursor", "builtin-one", "CLI built-in skill")
    _make_skill(external / ".claude" / "skills", "from-claude", "claude directory skill")
    _make_skill(external / ".codex" / "skills", "from-codex", "codex directory skill")
    _make_skill(external / ".grok" / "skills", "from-grok", "grok directory skill")
    _make_skill(external / ".agents" / "skills", "shared-one", "harbor violet meadow lake")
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
    """Test that shared agents dir scanned."""
    home = tmp_path / "cursor"
    external = tmp_path / "external"
    _make_skill(home / "skills-cursor", "builtin-one", "built-in skill")
    _make_skill(external / ".agents" / "skills", "gitlab-ci", "shared directory skill")
    result = _collect(home, external)

    assert [s.name for s in result.skills] == ["gitlab-ci", "builtin-one"]


def test_same_name_first_source_wins(tmp_path: Path) -> None:
    """Test that same name first source wins."""
    home = tmp_path / "cursor"
    external = tmp_path / "external"
    _make_skill(home / "skills", "dup", "cursor user directory version")
    _make_skill(home / "skills-cursor", "dup", "built-in directory version")
    _make_skill(external / ".agents" / "skills", "dup", "shared directory version")
    result = _collect(home, external)
    assert [s.name for s in result.skills if s.name == "dup"] == ["dup"]
    assert result.skills[0].description == "cursor user directory version"


def test_external_dirs_follow_real_home_not_cursor_config_dir(tmp_path: Path) -> None:
    """Test that external dirs follow real home not cursor config dir."""
    moved_cursor_root = tmp_path / "moved-cursor"
    real_home = tmp_path / "real-home"
    _make_skill(moved_cursor_root / "skills-cursor", "builtin-one", "built-in skill")
    _make_skill(real_home / ".agents" / "skills", "shared-one", "shared skill")
    result = _collect(moved_cursor_root, real_home)
    assert sorted(s.name for s in result.skills) == ["builtin-one", "shared-one"]


def test_partial_sources_missing_no_warning(tmp_path: Path) -> None:
    """Test that partial sources missing no warning."""
    home = tmp_path / "cursor"
    external = tmp_path / "external"
    _make_skill(external / ".agents" / "skills", "shared-one", "shared skill")
    result = _collect(home, external)
    assert [s.name for s in result.skills] == ["shared-one"]
    assert result.warnings == []
