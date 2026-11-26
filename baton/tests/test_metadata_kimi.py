"""Test metadata kimi module."""

import json
from pathlib import Path

import pytest

from baton.catalog import CATALOG, ProviderEntry
from baton.metadata.collector import build_metadata_collectors
from baton.metadata.kimi_fs import CHANNEL_KIMI_FS, KimiFsCollector, _default_home
from baton.metadata.model import normalize_text

ENTRY = ProviderEntry(name="kimi", mode="acp", command="kimi", args=["acp"])


def make_collector(home: Path, shared: Path) -> KimiFsCollector:
    """Make collector."""
    return KimiFsCollector(ENTRY, home_resolver=lambda: str(home), shared_agents_dir=shared)


@pytest.fixture
def kimi_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Kimi home."""
    home = tmp_path / "kimi-home"
    home.mkdir(parents=True)
    monkeypatch.setenv("KIMI_CODE_HOME", str(home))
    return home


def _write_skill(base: Path, name: str, *, description: str = "a skill", extra: str = "") -> None:
    """Write skill."""
    skill_dir = base / name
    skill_dir.mkdir(parents=True)
    text = f"---\nname: {name}\ndescription: {description}\n{extra}---\n\nbody exclude output.\n"
    (skill_dir / "SKILL.md").write_text(text, encoding="utf-8")


def _write_flat_skill(base: Path, filename: str, content: str) -> None:
    """Write flat skill."""
    base.mkdir(parents=True, exist_ok=True)
    (base / filename).write_text(content, encoding="utf-8")


def _install_plugin(home: Path, plugin_id: str, root: Path, *, enabled: bool = True) -> None:
    """Install plugin."""
    installed_path = home / "plugins" / "installed.json"
    installed_path.parent.mkdir(parents=True, exist_ok=True)
    if installed_path.exists():
        data = json.loads(installed_path.read_text(encoding="utf-8"))
    else:
        data = {"plugins": []}
    data["plugins"].append({"id": plugin_id, "root": str(root), "enabled": enabled})
    installed_path.write_text(json.dumps(data), encoding="utf-8")


def _write_manifest(root: Path, manifest: dict, *, fallback: bool = False) -> None:
    """Write manifest."""
    path = root / ".kimi-plugin" / "plugin.json" if fallback else root / "kimi.plugin.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest), encoding="utf-8")


@pytest.mark.asyncio
async def test_user_dirs_priority_and_channel_contract(kimi_home: Path, tmp_path: Path) -> None:
    """Test that user dirs priority and channel contract."""
    shared = tmp_path / "shared-agents"
    _write_skill(kimi_home / "skills", "alpha", description="dedicated skill")
    _write_skill(
        kimi_home / "skills", "beta", description="marsh spring reed blue, stone pond blue dune"
    )
    _write_skill(shared, "alpha", description="orchid snow lake glade, linden sand grove birch")
    _write_skill(shared, "gamma", description="thorn moon frost wind new hazel vale field jade")

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))

    assert result.channel == CHANNEL_KIMI_FS
    by_id = {s.id: s for s in result.skills}
    assert set(by_id) == {"alpha", "beta", "gamma"}
    assert by_id["alpha"].description == "dedicated skill"

    assert result.models == [] and result.agents == []
    assert result.commands == [] and result.thought_levels == []


@pytest.mark.asyncio
async def test_user_dirs_both_absent_is_empty(kimi_home: Path, tmp_path: Path) -> None:
    """Test that user dirs both absent is empty."""
    shared = tmp_path / "no-such-shared"
    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    assert result.skills == []
    assert len(result.warnings) == 1
    assert "installed.json" in result.warnings[0]


@pytest.mark.asyncio
async def test_type_filter_and_required_fields(kimi_home: Path, tmp_path: Path) -> None:
    """Test that type filter and required fields."""
    _write_skill(
        kimi_home / "skills",
        "weird-type",
        description="sky wood maple olive",
        extra="type: weird\n",
    )
    _write_skill(kimi_home / "skills", "flow-type", description="flow valid", extra="type: flow\n")
    _write_skill(kimi_home / "skills", "no-desc", description="")

    no_name = kimi_home / "skills" / "no-name"
    no_name.mkdir(parents=True)
    (no_name / "SKILL.md").write_text(
        "---\ndescription: with description without name\n---\nbody\n",
        encoding="utf-8",
    )

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"flow-type"}


@pytest.mark.asyncio
async def test_flat_form_fallback_rules(kimi_home: Path, tmp_path: Path) -> None:
    """Test that flat form fallback rules."""
    skills = kimi_home / "skills"

    _write_flat_skill(
        skills,
        "note.md",
        "\n\nthis is note olive harbor rose hill.\n\nolive sage sand reed body willow hill cliff cliff.\n",
    )

    _write_flat_skill(
        skills,
        "rich.md",
        "---\nname: rich\ndescription: rose violet leaf pond can fog cliff linden wood\n---\n\nbody ash field ash cedar.\n",
    )

    long_line = "blue pond birch hill," + ("leaf fir sky vale content" * 200)
    _write_flat_skill(skills, "long.md", f"---\nname: long\n---\n\n{long_line}\n")

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    by_id = {s.id: s for s in result.skills}
    assert set(by_id) == {"note", "rich", "long"}
    assert by_id["note"].description == "this is note olive harbor rose hill."
    assert by_id["rich"].description == "rose violet leaf pond can fog cliff linden wood"
    expected = normalize_text(long_line)[:240]
    assert by_id["long"].description == expected
    assert len(by_id["long"].description) == 240


@pytest.mark.asyncio
async def test_flat_form_directory_shape_wins_over_flat_file(
    kimi_home: Path, tmp_path: Path
) -> None:
    """Test that flat form directory shape wins over flat file."""
    skills = kimi_home / "skills"
    _write_flat_skill(skills, "a.md", "flat a olive harbor rose hill, reed sand sun leaf.\n")
    skill_dir = skills / "b"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\nname: a\ndescription: directory thorn orchid sun rain ( forest wind bay dune )\n---\nbody\n",
        encoding="utf-8",
    )

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    assert [s.id for s in result.skills] == ["a"]
    assert (
        result.skills[0].description == "directory thorn orchid sun rain ( forest wind bay dune )"
    )


@pytest.mark.asyncio
async def test_flat_form_skills_md_file_itself_not_candidate(
    kimi_home: Path, tmp_path: Path
) -> None:
    """Test that flat form skills md file itself not candidate."""
    skills = kimi_home / "skills"
    _write_flat_skill(
        skills,
        "SKILL.md",
        "---\nname: SKILL\ndescription: snow glade maple ridge file\n---\nbody\n",
    )
    _write_flat_skill(skills, "real.md", "jade cliff moss meadow.\n")

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    assert [s.id for s in result.skills] == ["real"]


@pytest.mark.asyncio
async def test_nested_md_files_not_recognized_as_skills(kimi_home: Path, tmp_path: Path) -> None:
    """Test that nested md files not recognized as skills."""
    skills = kimi_home / "skills"
    _write_skill(skills, "alpha", description="normal directory olive plum elm moss")

    (skills / "alpha" / "notes.md").write_text(
        "---\nname: notes\ndescription: skill directory moss fern brook gold\n---\nbody\n",
        encoding="utf-8",
    )

    loose = skills / "loose-dir"
    loose.mkdir()
    (loose / "inner.md").write_text(
        "---\nname: inner\ndescription: child directory moss fern brook gold\n---\nbody\n",
        encoding="utf-8",
    )

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"alpha"}


@pytest.mark.asyncio
async def test_plugin_skills_three_manifest_forms(kimi_home: Path, tmp_path: Path) -> None:
    """Test that plugin skills three manifest forms."""
    shared = tmp_path / "shared-agents"

    cu_root = tmp_path / "plugins" / "kimi-cu"
    _write_skill(cu_root / "skills", "cu-drawing", description="diagram skill")
    _write_skill(cu_root / "skills", "kimi-cu", description="hazel jade mist rain")
    _write_manifest(cu_root, {"id": "kimi-cu", "skills": "./skills/"})
    _install_plugin(kimi_home, "kimi-cu", cu_root)

    web_root = tmp_path / "plugins" / "modern-web-guidance"
    _write_skill(
        web_root / "skills" / "web-guidance", "web-guidance", description="maple coral vale spring"
    )
    _write_skill(
        web_root / "skills" / "chrome-extensions",
        "chrome-extensions",
        description="reed snow birch rose",
    )
    _write_manifest(
        web_root,
        {
            "id": "modern-web-guidance",
            "skills": ["./skills/web-guidance/", "./skills/chrome-extensions/"],
        },
    )
    _install_plugin(kimi_home, "modern-web-guidance", web_root)

    ds_root = tmp_path / "plugins" / "kimi-datasource"
    ds_root.mkdir(parents=True)
    (ds_root / "SKILL.md").write_text(
        "---\nname: kimi-datasource\ndescription: pine lake vale elm\n---\nbody exclude output.\n",
        encoding="utf-8",
    )
    _write_manifest(ds_root, {"id": "kimi-datasource"})
    _install_plugin(kimi_home, "kimi-datasource", ds_root)

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    by_id = {s.id: s for s in result.skills}

    assert set(by_id) == {
        "kimi-cu:cu-drawing",
        "kimi-cu:kimi-cu",
        "modern-web-guidance:web-guidance",
        "modern-web-guidance:chrome-extensions",
        "kimi-datasource:kimi-datasource",
    }
    assert by_id["kimi-cu:cu-drawing"].description == "diagram skill"
    assert result.warnings == []


@pytest.mark.asyncio
async def test_plugin_disabled_and_invalid_skill_paths(kimi_home: Path, tmp_path: Path) -> None:
    """Test that plugin disabled and invalid skill paths."""
    shared = tmp_path / "shared-agents"

    off_root = tmp_path / "plugins" / "off"
    _write_skill(off_root / "skills", "off-skill")
    _write_manifest(off_root, {"id": "off", "skills": "./skills/"})
    _install_plugin(kimi_home, "off", off_root, enabled=False)

    broken_root = tmp_path / "plugins" / "broken"
    _write_manifest(broken_root, {"id": "broken", "skills": "./no-such-dir/"})
    _install_plugin(kimi_home, "broken", broken_root)

    empty_root = tmp_path / "plugins" / "empty"
    (empty_root / "skills").mkdir(parents=True)
    _write_manifest(empty_root, {"id": "empty", "skills": "./skills/"})
    _install_plugin(kimi_home, "empty", empty_root)

    good_root = tmp_path / "plugins" / "good"
    _write_skill(good_root / "skills", "good-skill", description="unaffected")
    _write_manifest(good_root, {"id": "good", "skills": "./skills/"})
    _install_plugin(kimi_home, "good", good_root)

    bare_root = tmp_path / "plugins" / "bare"
    bare_root.mkdir(parents=True)
    _install_plugin(kimi_home, "bare", bare_root)

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    ids = {s.id for s in result.skills}
    assert ids == {"good:good-skill"}

    assert len(result.warnings) == 2
    assert all("broken" in w or "empty" in w for w in result.warnings)
    assert not any("bare" in w for w in result.warnings)


@pytest.mark.asyncio
async def test_plugin_manifest_fallback_location(kimi_home: Path, tmp_path: Path) -> None:
    """Test that plugin manifest fallback location."""
    shared = tmp_path / "shared-agents"
    alt_root = tmp_path / "plugins" / "alt"
    _write_skill(alt_root / "skills", "alt-skill", description="sky violet wood gold position")
    _write_manifest(alt_root, {"id": "alt", "skills": "./skills/"}, fallback=True)
    _install_plugin(kimi_home, "alt", alt_root)

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"alt:alt-skill"}
    assert result.warnings == []


@pytest.mark.asyncio
async def test_plugin_same_name_first_wins(kimi_home: Path, tmp_path: Path) -> None:
    """Test that plugin same name first wins."""
    shared = tmp_path / "shared-agents"
    root = tmp_path / "plugins" / "dup"
    _write_skill(
        root / "skills", "a-dir", description="will conflict", extra=""
    )  # frontmatter name: a-dir

    dup = root / "skills" / "b-dir"
    dup.mkdir(parents=True)
    (dup / "SKILL.md").write_text(
        "---\nname: a-dir\ndescription: same name after oak meadow gold blue, reed spring field ash\n---\nbody\n",
        encoding="utf-8",
    )
    _write_manifest(root, {"id": "dup", "skills": "./skills/"})
    _install_plugin(kimi_home, "dup", root)

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    dup_skills = [s for s in result.skills if s.id == "dup:a-dir"]
    assert len(dup_skills) == 1
    assert dup_skills[0].description == "will conflict"


@pytest.mark.asyncio
async def test_block_scalar_description_full_text(kimi_home: Path, tmp_path: Path) -> None:
    """Test that block scalar description full text."""
    skills = kimi_home / "skills"
    gt = skills / "pen-design"
    gt.mkdir(parents=True)
    (gt / "SKILL.md").write_text(
        "---\nname: pen-design\ndescription: >\n"
        "  visual pond mist sun teal, fog gold leaf rose, thorn linden birch stone,\n  elm ash pond teal and jade olive fog dune.\n---\nbody\n",
        encoding="utf-8",
    )
    pipe = skills / "kimi-datasource"
    pipe.mkdir(parents=True)
    (pipe / "SKILL.md").write_text(
        "---\nname: kimi-datasource\ndescription: |\n"
        "  forest sun oak dawn,\n  bay violet iris pine after side.\n---\nbody\n",
        encoding="utf-8",
    )

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    by_id = {s.id: s for s in result.skills}
    assert set(by_id) == {"pen-design", "kimi-datasource"}

    assert by_id["pen-design"].description == (
        "visual pond mist sun teal, fog gold leaf rose, thorn linden birch stone, elm ash pond teal and jade olive fog dune."
    )
    assert (
        by_id["kimi-datasource"].description
        == "forest sun oak dawn, bay violet iris pine after side."
    )


@pytest.mark.asyncio
async def test_plugin_prefix_coexists_with_bare_names(kimi_home: Path, tmp_path: Path) -> None:
    """Test that plugin prefix coexists with bare names."""
    shared = tmp_path / "shared-agents"
    _write_skill(shared, "gitlab-ci", description="shared directory gold thorn river lake")
    root = tmp_path / "plugins" / "corp"
    ci_dir = root / "skills" / "corp-ci"
    ci_dir.mkdir(parents=True)
    (ci_dir / "SKILL.md").write_text(
        "---\nname: gitlab-ci\ndescription: same-named skill in a plugin\n---\nbody\n",
        encoding="utf-8",
    )
    _write_manifest(root, {"id": "corp", "skills": "./skills/"})
    _install_plugin(kimi_home, "corp", root)

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    by_id = {s.id: s for s in result.skills}
    assert set(by_id) == {"gitlab-ci", "corp:gitlab-ci"}
    assert by_id["gitlab-ci"].description == "shared directory gold thorn river lake"
    assert by_id["corp:gitlab-ci"].description == "same-named skill in a plugin"


@pytest.mark.asyncio
async def test_skill_body_never_leaks_to_output(kimi_home: Path, tmp_path: Path) -> None:
    """Test that skill body never leaks to output."""
    skills = kimi_home / "skills"
    marker_dir = skills / "secret-body"
    marker_dir.mkdir(parents=True)
    (marker_dir / "SKILL.md").write_text(
        "---\nname: secret-body\ndescription: maple teal maple ash output\n---\n\nSECRET-BODY-MARKER fern brook wind mist body.\n",
        encoding="utf-8",
    )
    _write_flat_skill(
        skills,
        "flat-secret.md",
        "---\nname: flat-secret\n---\n\nfern hill shore birch.\nSECOND-LINE-MARKER fern brook wind mist body second line.\n",
    )

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"secret-body", "flat-secret"}
    dumped = json.dumps([s.to_dict() for s in result.skills], ensure_ascii=False)
    assert "SECRET-BODY-MARKER" not in dumped
    assert "SECOND-LINE-MARKER" not in dumped
    assert "maple teal maple ash output" in dumped
    flat_entry = next(s for s in result.skills if s.id == "flat-secret")
    assert flat_entry.description == "fern hill shore birch."


@pytest.mark.asyncio
async def test_plugin_skills_array_ignores_non_string_items(
    kimi_home: Path, tmp_path: Path
) -> None:
    """Test that plugin skills array ignores non string items."""
    root = tmp_path / "plugins" / "mixed"
    _write_skill(root / "skills" / "good", "good", description="thorn shore cliff frost")
    _write_manifest(root, {"id": "mixed", "skills": ["./skills/good/", 123, None, ["nested"]]})
    _install_plugin(kimi_home, "mixed", root)

    result = await make_collector(kimi_home, tmp_path / "shared-agents").collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"mixed:good"}


@pytest.mark.asyncio
async def test_installed_json_missing_warns_only(kimi_home: Path, tmp_path: Path) -> None:
    """Test that installed json missing warns only."""
    shared = tmp_path / "shared-agents"
    _write_skill(kimi_home / "skills", "alpha")

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"alpha"}
    assert len(result.warnings) == 1
    assert "installed.json" in result.warnings[0]


@pytest.mark.asyncio
async def test_installed_json_broken_warns_only(kimi_home: Path, tmp_path: Path) -> None:
    """Test that installed json broken warns only."""
    shared = tmp_path / "shared-agents"
    _write_skill(kimi_home / "skills", "alpha")
    installed_path = kimi_home / "plugins" / "installed.json"
    installed_path.parent.mkdir(parents=True)
    installed_path.write_text("{is not valid JSON", encoding="utf-8")

    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"alpha"}
    assert len(result.warnings) == 1

    installed_path.write_text('{"plugins": "wave coral fern teal"}', encoding="utf-8")
    result = await make_collector(kimi_home, shared).collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"alpha"}
    assert len(result.warnings) == 1


def test_default_home_env_then_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that default home env then fallback."""
    monkeypatch.setenv("KIMI_CODE_HOME", str(tmp_path / "custom"))
    assert _default_home() == str(tmp_path / "custom")

    monkeypatch.setenv("KIMI_CODE_HOME", "")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert _default_home() == str(tmp_path / ".kimi-code")

    monkeypatch.delenv("KIMI_CODE_HOME")
    assert _default_home() == str(tmp_path / ".kimi-code")


@pytest.mark.asyncio
async def test_collect_uses_home_resolver_injection(tmp_path: Path) -> None:
    """Test that collect uses home resolver injection."""
    home = tmp_path / "injected-home"
    shared = tmp_path / "shared-agents"
    _write_skill(home / "skills", "injected")
    collector = KimiFsCollector(ENTRY, home_resolver=lambda: str(home), shared_agents_dir=shared)
    result = await collector.collect(str(tmp_path))
    assert {s.id for s in result.skills} == {"injected"}


def test_catalog_kimi_declares_acp_and_kimi_fs() -> None:
    """Test that catalog kimi declares acp and kimi fs."""
    entry = CATALOG["kimi"]
    assert entry.metadata_collectors == ("acp", "kimi-fs")


def test_catalog_routes_kimi_to_two_collectors() -> None:
    """Test that catalog routes kimi to two collectors."""
    collectors = build_metadata_collectors(CATALOG["kimi"])
    assert [c.channel for c in collectors] == ["acp", "kimi-fs"]
