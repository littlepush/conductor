"""Test metadata zcode module."""

import json
import sys
from pathlib import Path

import pytest

from baton.catalog import ProviderEntry
from baton.metadata.collector import MetadataCollectError
from baton.metadata.merge import merge_results
from baton.metadata.model import normalize_text
from baton.metadata.skill_md import parse_frontmatter
from baton.metadata.zcode_fs import ZcodeFsCollector
from baton.metadata.zcode_rpc import ZcodeRpcCollector
from baton.providers.zcode.resolve import BUILTIN_PROVIDER_ENV, ZcodeLaunch

TESTS_DIR = Path(__file__).parent
FAKE_APP = TESTS_DIR / "fake_agent" / "zcode_app.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"

SETTINGS = {
    "model": {
        "current": {"providerId": "account:glm", "modelId": "GLM-5.2"},
        "available": [
            {
                "ref": {"providerId": "account:glm", "modelId": "GLM-5.2"},
                "reasoning": {
                    "defaultLevel": "high",
                    "levels": [{"value": "low"}, {"value": "high"}, {"value": "max"}],
                },
            },
            {
                "ref": {"providerId": "account:glm", "modelId": "GLM-5.3"},
                "reasoning": {"levels": [{"value": "low"}, {"value": "high"}]},
            },
        ],
    },
    "thoughtLevel": {"current": "high"},
    "mode": {"current": "yolo"},
}

ENTRY = ProviderEntry(name="zcode", mode="zcode", command="zcode", args=["app-server", "--stdio"])


def make_rpc_collector(scenario: str = "zcode_reject_thought.jsonl") -> ZcodeRpcCollector:
    """Make rpc collector."""
    launch = ZcodeLaunch(
        argv=[sys.executable, str(FAKE_APP), "--script", str(SCENARIOS / scenario)],
        env={},
        entry="fake-zcode",
        node=None,
    )
    return ZcodeRpcCollector(ENTRY, launch_resolver=lambda: launch)


@pytest.mark.asyncio
async def test_rpc_channel_parses_settings(tmp_path: Path) -> None:
    """Test that rpc channel parses settings."""
    collector = make_rpc_collector("zcode_new_flow.jsonl")
    result = await collector.collect(str(tmp_path))

    assert result.agent_name == "zcode"
    by_id = {m.id: m for m in result.models}
    assert set(by_id) == {"account:glm/GLM-5.2", "account:glm/GLM-5.3"}
    assert by_id["account:glm/GLM-5.2"].default is True
    assert by_id["account:glm/GLM-5.3"].default is False
    assert by_id["account:glm/GLM-5.2"].variants == ["low", "high", "max"]
    assert by_id["account:glm/GLM-5.3"].variants == ["low", "high"]

    levels = {t.value: t for t in result.thought_levels}
    assert set(levels) == {"low", "high", "max"}
    assert levels["high"].default is True
    assert levels["low"].default is False

    agents = {a.id: a for a in result.agents}
    assert set(agents) == {"plan", "build", "edit", "guarded", "yolo"}
    assert agents["yolo"].default is True
    assert agents["plan"].default is None
    assert all(a.kind == "primary" for a in result.agents)

    assert result.skills == [] and result.commands == []


@pytest.mark.asyncio
async def test_rpc_channel_failure_raises_collect_error(tmp_path: Path) -> None:
    """Test that rpc channel failure raises collect error."""
    collector = make_rpc_collector("zcode_reject_create.jsonl")
    with pytest.raises(MetadataCollectError):
        await collector.collect(str(tmp_path))


def _write_builtin_table(home: Path) -> str:
    """Write builtin table."""
    table = {
        "revision": 7,
        "config": {
            "providerConfigRules": {
                "providerRules": [
                    {
                        "providerId": "account:glm-individual-coding-plan",
                        "config": {
                            "access": {
                                "type": "zhipu-account",
                                "accountType": "glm",
                                "mode": "individual-coding-plan",
                            },
                            "builtinModelIds": ["GLM-5.2", "GLM-5.3"],
                        },
                    }
                ]
            }
        },
    }
    path = home / "zcode-builtin.json"
    path.write_text(json.dumps(table), encoding="utf-8")
    return str(path)


def make_hermetic_rpc_collector(
    scenario: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> ZcodeRpcCollector:
    """Make hermetic rpc collector."""
    home = tmp_path / "zhome"
    home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ZCODE_HOME", str(home))
    builtin_path = _write_builtin_table(home)
    launch = ZcodeLaunch(
        argv=[sys.executable, str(FAKE_APP), "--script", str(SCENARIOS / scenario)],
        env={BUILTIN_PROVIDER_ENV: builtin_path},
        entry="fake-zcode",
        node=None,
    )
    return ZcodeRpcCollector(ENTRY, launch_resolver=lambda: launch)


@pytest.mark.asyncio
async def test_rpc_channel_pushes_account_config_before_create(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that rpc channel pushes account config before create."""
    monkeypatch.chdir(tmp_path)
    collector = make_hermetic_rpc_collector("zcode_new_flow.jsonl", tmp_path, monkeypatch)
    result = await collector.collect(str(tmp_path))

    assert {m.id for m in result.models} == {"account:glm/GLM-5.2", "account:glm/GLM-5.3"}
    assert result.warnings == []

    lines = (tmp_path / "zcode_markers.txt").read_text(encoding="utf-8").splitlines()
    account_pushes = [i for i, line in enumerate(lines) if line.startswith("accountConfig:")]
    creates = [i for i, line in enumerate(lines) if line.startswith("create:")]
    assert account_pushes and creates
    assert account_pushes[0] < creates[0]


@pytest.mark.asyncio
async def test_rpc_channel_push_rejected_is_best_effort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that rpc channel push rejected is best effort."""
    collector = make_hermetic_rpc_collector(
        "zcode_reject_account_push.jsonl", tmp_path, monkeypatch
    )
    result = await collector.collect(str(tmp_path))
    assert result.models == []
    assert result.warnings == [
        "model list is empty: the account snapshot push did not take effect, "
        "or this machine has no usable models (no logged-in plan and no "
        "third-party provider)"
    ]


@pytest.mark.asyncio
async def test_rpc_channel_pusher_injection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that rpc channel pusher injection."""
    monkeypatch.setenv("ZCODE_HOME", str(tmp_path / "empty-home"))
    (tmp_path / "empty-home").mkdir()
    calls: list[tuple[object, str | None, Path]] = []

    async def fake_pusher(rpc: object, builtin_path: str | None, home: Path) -> bool:
        calls.append((rpc, builtin_path, home))
        return True

    launch = ZcodeLaunch(
        argv=[sys.executable, str(FAKE_APP), "--script", str(SCENARIOS / "zcode_new_flow.jsonl")],
        env={BUILTIN_PROVIDER_ENV: str(tmp_path / "no-such-table.json")},
        entry="fake-zcode",
        node=None,
    )
    collector = ZcodeRpcCollector(ENTRY, launch_resolver=lambda: launch, account_pusher=fake_pusher)
    result = await collector.collect(str(tmp_path))
    assert result.warnings == []
    assert len(calls) == 1
    assert calls[0][1] == str(tmp_path / "no-such-table.json")


def _write_skill(base: Path, name: str, *, description: str = "a skill", extra: str = "") -> None:
    skill_dir = base / name
    skill_dir.mkdir(parents=True)
    frontmatter = (
        f"---\nname: {name}\ndescription: {description}\n{extra}---\n\nbody exclude output.\n"
    )
    (skill_dir / "SKILL.md").write_text(frontmatter, encoding="utf-8")


@pytest.fixture
def fs_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Fs home."""
    home = tmp_path / "zhome"
    (home / "cli").mkdir(parents=True)
    monkeypatch.setenv("ZCODE_HOME", str(home))
    return home


@pytest.mark.asyncio
async def test_fs_channel_discovers_skills_and_commands(fs_home: Path, tmp_path: Path) -> None:
    """Test that fs channel discovers skills and commands."""
    home = fs_home

    _write_skill(home / "skills", "alpha", description="user sage lake dune wind")
    _write_skill(
        home / "skills", "beta", description="marsh spring reed blue, dawn linden plum grove"
    )

    _write_skill(
        home / "shared-agents",
        "beta",
        description="orchid snow lake glade, linden sand grove birch",
    )
    _write_skill(
        home / "shared-agents",
        "gamma",
        description="thorn moon frost wind new hazel vale field jade",
    )

    project = tmp_path / "proj"
    _write_skill(project / ".agents" / "skills", "proj-skill", description="iris glade ash wind")

    collector = ZcodeFsCollector(ENTRY, shared_agents_dir=home / "shared-agents")
    result = await collector.collect(str(project))

    ids = {s.id for s in result.skills}
    assert "alpha" in ids and "proj-skill" in ids
    assert "gamma" in ids
    betas = [s for s in result.skills if s.id == "beta"]
    assert (
        len(betas) == 1 and betas[0].description == "marsh spring reed blue, dawn linden plum grove"
    )

    cmd_names = {c.name for c in result.commands}
    assert "$alpha" in cmd_names and "$proj-skill" in cmd_names


@pytest.mark.asyncio
async def test_fs_channel_filters_disabled_and_non_invocable(fs_home: Path, tmp_path: Path) -> None:
    """Test that fs channel filters disabled and non invocable."""
    home = fs_home
    _write_skill(home / "skills", "off", description="was close", extra="user-invocable: true\n")
    _write_skill(
        home / "skills",
        "hidden",
        description="dune moss river sun",
        extra="user-invocable: false\n",
    )
    _write_skill(home / "skills", "nodesc", description="")
    (home / "cli" / "config.json").write_text(
        json.dumps(
            {"skills": {str((home / "skills" / "off" / "SKILL.md").resolve()): {"enable": False}}}
        ),
        encoding="utf-8",
    )

    collector = ZcodeFsCollector(ENTRY, shared_agents_dir=home / "shared-agents")
    result = await collector.collect(str(tmp_path))
    ids = {s.id for s in result.skills}
    assert ids == set()


@pytest.mark.asyncio
async def test_fs_channel_block_scalar_description_full_text(fs_home: Path, tmp_path: Path) -> None:
    """Test that fs channel block scalar description full text."""
    home = fs_home
    skill_dir = home / "skills" / "pen-design"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: pen-design\n"
        "description: >\n"
        "  Create high-quality visual designs — websites, app screens,\n"
        "  dashboards, slides — using the pen.dev CLI tool.\n"
        "---\n\nbody exclude output.\n",
        encoding="utf-8",
    )

    collector = ZcodeFsCollector(ENTRY, shared_agents_dir=home / "shared-agents")
    result = await collector.collect(str(tmp_path))
    by_id = {s.id: s for s in result.skills}
    assert "pen-design" in by_id
    assert by_id["pen-design"].description == (
        "Create high-quality visual designs — websites, app screens, "
        "dashboards, slides — using the pen.dev CLI tool."
    )


@pytest.mark.asyncio
async def test_fs_channel_plugin_skills_latest_version(fs_home: Path, tmp_path: Path) -> None:
    """Test that fs channel plugin skills latest version."""
    home = fs_home
    plugin_dir = home / "cli" / "plugins" / "cache" / "official" / "demo"
    for version in ("0.1.0", "0.10.0", "0.9.0"):
        _write_skill(plugin_dir / version / "skills", f"plug-{version}", description=f"v{version}")
    (home / "cli" / "config.json").write_text(
        json.dumps({"plugins": {"enabledPlugins": {"demo@official": True, "off@official": False}}}),
        encoding="utf-8",
    )

    collector = ZcodeFsCollector(ENTRY, shared_agents_dir=home / "shared-agents")
    result = await collector.collect(str(tmp_path))
    ids = {s.id for s in result.skills}
    assert ids == {"plug-0.10.0"}


@pytest.mark.asyncio
async def test_fs_channel_disk_models_union(fs_home: Path, tmp_path: Path) -> None:
    """Test that fs channel disk models union."""
    home = fs_home
    (home / "v2").mkdir(parents=True)
    (home / "v2" / "config.json").write_text(
        json.dumps(
            {
                "provider": {
                    "builtin:glm": {
                        "enabled": True,
                        "models": {"GLM-5.2": {"limit": {"context": 32000}}},
                        "options": {"apiKey": "SECRET-KEY", "baseURL": "https://internal.example"},
                    },
                    "builtin:off": {"enabled": False, "models": {"M-off": {}}},
                }
            }
        ),
        encoding="utf-8",
    )
    (home / "v2" / "provider_config.json").write_text(
        json.dumps(
            {
                "config": {
                    "modelConfigRules": {
                        "providerModelRules": [
                            {
                                "providerId": "account:glm",
                                "modelId": "GLM-5.2",
                                "config": {
                                    "enabled": True,
                                    "optionSpecs": {"reasoningLevel": {"values": ["low", "high"]}},
                                },
                            },
                            {
                                "providerId": "account:glm",
                                "modelId": "GLM-5-Air",
                                "config": {"enabled": False},
                            },
                        ],
                        "manualProviderModelRules": [
                            {"providerId": "custom:mine", "modelId": "my-model"},
                        ],
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    collector = ZcodeFsCollector(ENTRY, shared_agents_dir=home / "shared-agents")
    result = await collector.collect(str(tmp_path))
    ids = {m.id for m in result.models}
    assert ids == {"builtin:glm/GLM-5.2", "account:glm/GLM-5.2", "custom:mine/my-model"}

    by_id = {m.id: m for m in result.models}
    assert by_id["account:glm/GLM-5.2"].variants == ["low", "high"]
    assert by_id["builtin:glm/GLM-5.2"].variants == []

    assert {t.value for t in result.thought_levels} == {"low", "high"}
    assert all(t.default is False for t in result.thought_levels)


@pytest.mark.asyncio
async def test_fs_channel_never_leaks_secrets(fs_home: Path, tmp_path: Path) -> None:
    """Test that fs channel never leaks secrets."""
    home = fs_home
    (home / "v2").mkdir(parents=True)
    (home / "v2" / "config.json").write_text(
        json.dumps(
            {
                "provider": {
                    "builtin:glm": {
                        "enabled": True,
                        "models": {"GLM-5.2": {}},
                        "options": {"apiKey": "SUPER-SECRET", "baseURL": "https://secret.example"},
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    _write_skill(home / "skills", "s1", description="jade ridge moon stone")

    collector = ZcodeFsCollector(ENTRY, shared_agents_dir=home / "shared-agents")
    result = await collector.collect(str(tmp_path))
    dumped = json.dumps(
        {
            "models": [m.to_dict() for m in result.models],
            "skills": [s.to_dict() for s in result.skills],
            "commands": [c.to_dict() for c in result.commands],
        },
        ensure_ascii=False,
    )
    assert "SUPER-SECRET" not in dumped
    assert "secret.example" not in dumped


def test_parse_frontmatter_single_line_unchanged(tmp_path: Path) -> None:
    """Test that parse frontmatter single line unchanged."""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        '---\nname: demo\ndescription: "quoted description"\nflag: true\n---\nbody.\n',
        encoding="utf-8",
    )
    fields = parse_frontmatter(skill_md)
    assert fields == {"name": "demo", "description": "quoted description", "flag": "true"}


@pytest.mark.parametrize("marker", ["|", ">", "|-", ">-", "|+", ">+"])
def test_parse_frontmatter_block_scalar_full_text(tmp_path: Path, marker: str) -> None:
    """Test that parse frontmatter block scalar full text."""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        f"---\nname: demo\ndescription: {marker}\n  olive frost flint willow.\n  rain sun cloud olive.\n---\nbody.\n",
        encoding="utf-8",
    )
    fields = parse_frontmatter(skill_md)
    assert (
        normalize_text(fields["description"]) == "olive frost flint willow. rain sun cloud olive."
    )


def test_parse_frontmatter_block_with_blank_line(tmp_path: Path) -> None:
    """Test that parse frontmatter block with blank line."""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "---\nname: demo\ndescription: |\n  first section.\n\n  second section.\nversion: 3\n---\nbody.\n",
        encoding="utf-8",
    )
    fields = parse_frontmatter(skill_md)
    assert normalize_text(fields["description"]) == "first section. second section."
    assert fields["version"] == "3"


def test_parse_frontmatter_plain_value_starting_with_marker(tmp_path: Path) -> None:
    """Test that parse frontmatter plain value starting with marker."""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "---\nname: demo\ndescription: >teal glade marsh vale body description\n---\nbody.\n",
        encoding="utf-8",
    )
    fields = parse_frontmatter(skill_md)
    assert fields["description"] == ">teal glade marsh vale body description"


def test_parse_frontmatter_block_stops_at_next_key(tmp_path: Path) -> None:
    """Test that parse frontmatter block stops at next key."""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "---\nname: demo\ndescription: >\n  blue dune blue hill.\n  marsh sage thorn thorn.\nversion: 2\n---\nbody.\n",
        encoding="utf-8",
    )
    fields = parse_frontmatter(skill_md)
    assert normalize_text(fields["description"]) == "blue dune blue hill. marsh sage thorn thorn."
    assert fields["version"] == "2"


def test_parse_frontmatter_non_utf8_returns_none(tmp_path: Path) -> None:
    """Test that parse frontmatter non utf8 returns none."""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_bytes(
        "---\nname: caf\xe9\ndescription: une heure\n---\ncorps\n".encode("latin-1")
    )
    assert parse_frontmatter(skill_md) is None


def test_parse_frontmatter_block_inner_colon_lines_not_keys(tmp_path: Path) -> None:
    """Test that parse frontmatter block inner colon lines not keys."""
    skill_md = tmp_path / "SKILL.md"
    skill_md.write_text(
        "---\nname: chrome-extensions\ndescription: >\n"
        "  Build Chrome extensions, add-ons, or anything involving: Chrome\n"
        "  debugging: DevTools\n---\nbody.\n",
        encoding="utf-8",
    )
    fields = parse_frontmatter(skill_md)

    assert set(fields) == {"name", "description"}
    assert normalize_text(fields["description"]) == (
        "Build Chrome extensions, add-ons, or anything involving: Chrome debugging: DevTools"
    )


def test_merge_primary_authoritative_with_fs_supplement(tmp_path: Path) -> None:
    """Test that merge primary authoritative with fs supplement."""
    primary = make_rpc_channel_result()
    supplement = ZcodeFsChannelResult()

    merged = merge_results("zcode", primary, [supplement], duration_ms=1)

    model_ids = [m.id for m in merged.models]
    assert "account:glm/GLM-5.2" in model_ids and "custom:mine/my-model" in model_ids
    glm = next(m for m in merged.models if m.id == "account:glm/GLM-5.2")
    assert glm.variants == ["low", "high", "max"]
    assert glm.source == "zcode-rpc"

    assert [s.id for s in merged.skills] == ["alpha"]
    assert [c.name for c in merged.commands] == ["$alpha"]

    assert [t.value for t in merged.thought_levels] == ["high", "low"]

    assert {a.id for a in merged.agents} == {"plan", "build", "edit", "guarded", "yolo"}
    assert merged.agent_name == "zcode"


def make_rpc_channel_result():
    """Make rpc channel result."""
    from baton.metadata.model import AgentEntry, ChannelResult, ModelEntry, ThoughtLevelEntry

    return ChannelResult(
        channel="zcode-rpc",
        models=[
            ModelEntry(
                id="account:glm/GLM-5.2",
                provider_id="account:glm",
                model_id="GLM-5.2",
                name="GLM-5.2",
                variants=["low", "high", "max"],
                default=True,
            )
        ],
        agents=[
            AgentEntry(id=m, name=m.capitalize(), default=(m == "yolo"))
            for m in ("plan", "build", "edit", "guarded", "yolo")
        ],
        thought_levels=[
            ThoughtLevelEntry(value="low", name="low"),
            ThoughtLevelEntry(value="high", name="high", default=True),
        ],
        agent_name="zcode",
    )


def ZcodeFsChannelResult():
    """Zcode fs channel result."""
    from baton.metadata.model import (
        ChannelResult,
        CommandEntry,
        ModelEntry,
        SkillEntry,
        ThoughtLevelEntry,
    )

    return ChannelResult(
        channel="zcode-fs",
        models=[
            ModelEntry(
                id="custom:mine/my-model",
                provider_id="custom:mine",
                model_id="my-model",
                name="my-model",
            )
        ],
        skills=[SkillEntry(id="alpha", name="alpha", description="skill")],
        commands=[CommandEntry(name="$alpha", description="skill")],
        thought_levels=[ThoughtLevelEntry(value="max", name="max")],
    )


def test_parse_named_commands() -> None:
    """Test that parse named commands."""
    from baton.metadata.model import parse_named_commands

    items = [
        {
            "name": "goal",
            "description": "show or settings target.",
            "inputHint": "/goal [pause]",
            "source": "builtin",
        },
        {"name": "", "description": "without vale maple oak spring"},
        "not-a-dict",
    ]
    commands = parse_named_commands(items)
    assert [(c.name, c.description) for c in commands] == [("goal", "show or settings target.")]
    assert parse_named_commands(None) == []


def test_merge_thought_levels_filled_when_primary_empty() -> None:
    """Test that merge thought levels filled when primary empty."""
    from baton.metadata.model import ChannelResult

    primary = ChannelResult(channel="zcode-rpc", agent_name="zcode")
    supplement = ZcodeFsChannelResult()
    merged = merge_results("zcode", primary, [supplement])
    assert [t.value for t in merged.thought_levels] == ["max"]
    assert all(t.source == "zcode-fs" for t in merged.thought_levels)


@pytest.mark.asyncio
async def test_fs_channel_runtime_builtin_table(fs_home: Path, tmp_path: Path) -> None:
    """Test that fs channel runtime builtin table."""
    home = fs_home
    table_dir = (
        home / "v2" / "runtime" / "provider" / "darwin-aarch64" / "3.15.3" / "endpoint-abc123"
    )
    table_dir.mkdir(parents=True)
    (table_dir / "zcode-builtin.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "revision": 1,
                "config": {
                    "modelConfigRules": {
                        "builtinProviderModelRules": [
                            {
                                "providerId": "account:glm",
                                "modelId": "GLM-5.3",
                                "config": {"enabled": True},
                            },
                            {
                                "providerId": "account:zai",
                                "modelId": "ZAI-1",
                                "config": {"enabled": True},
                            },
                        ],
                        "modelRules": [
                            {
                                "modelMatch": ".*",
                                "config": {
                                    "optionSpecs": {
                                        "reasoningLevel": {"values": ["low", "high", "max"]}
                                    }
                                },
                            },
                        ],
                    }
                },
            }
        ),
        encoding="utf-8",
    )

    collector = ZcodeFsCollector(ENTRY, shared_agents_dir=home / "shared-agents")
    result = await collector.collect(str(tmp_path))

    assert result.models == []
    assert result.thought_levels == []
