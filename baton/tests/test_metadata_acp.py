"""Test metadata acp module."""

import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from baton.catalog import ProviderEntry, StartupCheckError
from baton.metadata.acp_collector import (
    AcpMetadataCollector,
    _parse_commands,
    _parse_config_options,
)
from baton.metadata.collector import MetadataCollectError, build_metadata_collectors
from baton.metadata.model import AGENT_KIND_PRIMARY

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"


def make_collector(scenario: str, timeout_seconds: float = 10.0) -> AcpMetadataCollector:
    """Make collector."""
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
    )
    return AcpMetadataCollector(entry, timeout_seconds=timeout_seconds)


async def assert_process_reaped(collector: AcpMetadataCollector) -> None:
    """Assert process reaped."""
    transport = collector.transport
    assert transport is not None
    code = await asyncio.wait_for(transport.wait(), timeout=5)
    assert code is not None


def test_build_metadata_collectors_routes_by_declaration() -> None:
    """Test that build metadata collectors routes by declaration."""
    entry = SimpleNamespace(name="fake", metadata_collectors=("acp",))
    collectors = build_metadata_collectors(entry)  # type: ignore[arg-type]
    assert [item.channel for item in collectors] == ["acp"]


def test_build_metadata_collectors_rejects_empty_declaration() -> None:
    """Test that build metadata collectors rejects empty declaration."""
    entry = SimpleNamespace(name="bare")
    with pytest.raises(StartupCheckError, match="declares no metadata collection channel"):
        build_metadata_collectors(entry)  # type: ignore[arg-type]


def test_build_metadata_collectors_rejects_unimplemented_channel() -> None:
    """Test that build metadata collectors rejects unimplemented channel."""
    entry = SimpleNamespace(name="fake", metadata_collectors=("no-such-channel",))
    with pytest.raises(StartupCheckError, match="no-such-channel"):
        build_metadata_collectors(entry)  # type: ignore[arg-type]


def test_build_metadata_collectors_routes_dual_channels_in_order() -> None:
    """Test that build metadata collectors routes dual channels in order."""
    entry = SimpleNamespace(name="opencode", metadata_collectors=("acp", "opencode-server"))
    collectors = build_metadata_collectors(entry)  # type: ignore[arg-type]
    assert [item.channel for item in collectors] == ["acp", "opencode-server"]


@pytest.mark.asyncio
async def test_full_chain_collects_models_agents_commands() -> None:
    """Test that full chain collects models agents commands."""
    collector = make_collector("metadata.jsonl")
    result = await collector.collect(str(TESTS_DIR))

    assert result.channel == "acp"
    assert result.agent_name == "OpenCode"
    assert result.agent_version == "2.0.18"

    assert [(m.id, m.default) for m in result.models] == [("acme/one", True), ("acme/two", False)]
    one = result.models[0]
    assert (one.provider_id, one.model_id, one.name) == ("acme", "one", "Acme One")
    assert all(m.source == "acp" for m in result.models)

    by_id = {a.id: a for a in result.agents}
    assert set(by_id) == {"build", "plan"}
    assert by_id["build"].kind == AGENT_KIND_PRIMARY
    assert by_id["build"].default is True
    assert by_id["plan"].default is None
    assert all(a.source == "acp" for a in result.agents)

    assert [(c.name, c.description) for c in result.commands] == [
        ("review", "review changes [commit|branch|pr] second line description"),
        ("init", "guided AGENTS.md setup"),
        ("multi line", "multiple lines name"),
    ]
    assert all(c.source == "acp" for c in result.commands)

    assert result.skills == []
    assert result.warnings == []

    await assert_process_reaped(collector)


@pytest.mark.asyncio
async def test_minimal_scenario_yields_empty_lists() -> None:
    """Test that minimal scenario yields empty lists."""
    collector = make_collector("metadata_minimal.jsonl")
    result = await collector.collect(str(TESTS_DIR))
    assert result.agent_name == "Minimal"
    assert result.agent_version == "2.0.18"
    assert result.models == []
    assert result.agents == []
    assert result.skills == []
    assert result.commands == []
    await assert_process_reaped(collector)


@pytest.mark.asyncio
async def test_description_flattened_to_single_line() -> None:
    """Test that description flattened to single line."""
    collector = make_collector("metadata.jsonl")
    result = await collector.collect(str(TESTS_DIR))
    plan = next(a for a in result.agents if a.id == "plan")
    assert plan.description == "Plan first ask later"
    assert "\n" not in plan.description
    review = next(c for c in result.commands if c.name == "review")
    assert review.description == "review changes [commit|branch|pr] second line description"
    await assert_process_reaped(collector)


@pytest.mark.asyncio
async def test_spawn_cwd_matches_session_new_cwd(tmp_path: Path) -> None:
    """Test that spawn cwd matches session new cwd."""
    collector = make_collector("metadata_cwd.jsonl")
    await collector.collect(str(tmp_path))
    marker = tmp_path / "acp_cwd_marker.txt"
    assert marker.exists()
    assert marker.read_text(encoding="utf-8") == str(tmp_path)

    assert (tmp_path / "acp_close_marker.txt").exists()
    await assert_process_reaped(collector)


@pytest.mark.asyncio
async def test_spawn_failure_raises_collect_error() -> None:
    """Test that spawn failure raises collect error."""
    entry = ProviderEntry(name="ghost", mode="acp", command="baton-no-such-binary")
    collector = AcpMetadataCollector(entry)
    with pytest.raises(MetadataCollectError) as exc_info:
        await collector.collect(str(TESTS_DIR))
    assert exc_info.value.channel == "acp"
    assert exc_info.value.code == "agent_start_failed"

    assert await collector.transport.wait() is None


@pytest.mark.asyncio
async def test_error_response_raises_collect_error() -> None:
    """Test that error response raises collect error."""
    collector = make_collector("metadata_reject_new.jsonl")
    with pytest.raises(MetadataCollectError) as exc_info:
        await collector.collect(str(TESTS_DIR))
    assert exc_info.value.code == "agent_start_failed"
    assert "session/new was decline" in exc_info.value.message
    await assert_process_reaped(collector)


@pytest.mark.asyncio
async def test_timeout_raises_collect_error() -> None:
    """Test that timeout raises collect error."""
    collector = make_collector("metadata_slow.jsonl", timeout_seconds=0.3)
    with pytest.raises(MetadataCollectError) as exc_info:
        await collector.collect(str(TESTS_DIR))
    assert exc_info.value.code == "agent_start_failed"
    await assert_process_reaped(collector)


@pytest.mark.asyncio
async def test_commands_after_response_collected_within_grace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that commands after response collected within grace."""
    monkeypatch.setattr("baton.metadata.acp_collector.COMMAND_NOTIFICATION_GRACE_SECONDS", 0.5)
    collector = make_collector("metadata_commands_after.jsonl")
    result = await collector.collect(str(TESTS_DIR))
    assert [(c.name, c.description) for c in result.commands] == [
        ("review", "review changes"),
        ("init", "guided setup"),
    ]
    assert result.agent_name == "Kimi Fake"
    await assert_process_reaped(collector)


@pytest.mark.asyncio
async def test_commands_before_response_skips_grace(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that commands before response skips grace."""
    monkeypatch.setattr("baton.metadata.acp_collector.COMMAND_NOTIFICATION_GRACE_SECONDS", 30.0)
    collector = make_collector("metadata.jsonl")
    started = time.monotonic()
    result = await collector.collect(str(TESTS_DIR))
    elapsed = time.monotonic() - started

    assert elapsed < 30.0
    assert [c.name for c in result.commands] == ["review", "init", "multi line"]
    await assert_process_reaped(collector)


@pytest.mark.asyncio
async def test_no_command_notification_sleeps_full_grace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that no command notification sleeps full grace."""
    grace = 0.2
    monkeypatch.setattr("baton.metadata.acp_collector.COMMAND_NOTIFICATION_GRACE_SECONDS", grace)
    collector = make_collector("metadata_minimal.jsonl")
    started = time.monotonic()
    result = await collector.collect(str(TESTS_DIR))
    elapsed = time.monotonic() - started
    assert result.commands == []
    assert elapsed >= grace
    await assert_process_reaped(collector)


def test_parse_config_options_tolerates_malformed() -> None:
    """Test that parse config options tolerates malformed."""
    models, agents, thought_levels = _parse_config_options(
        [
            "not-a-dict",
            {"category": "model"},
            {
                "category": "model",
                "options": ["bad", {"name": "missing value"}, {"value": "p/m", "name": "M"}],
            },
            {"category": "mode", "currentValue": "plan", "options": [{"value": "plan"}]},
            {"category": "unknown", "options": [{"value": "x"}]},
        ]
    )
    assert thought_levels == []
    assert [(m.id, m.provider_id, m.model_id, m.name, m.default) for m in models] == [
        ("p/m", "p", "m", "M", False)
    ]
    assert [(a.id, a.kind, a.default) for a in agents] == [("plan", AGENT_KIND_PRIMARY, True)]


def test_parse_thought_level_options_with_default_mark() -> None:
    """Test that parse thought level options with default mark."""
    models, agents, thought_levels = _parse_config_options(
        [
            {
                "id": "effort",
                "category": "thought_level",
                "currentValue": "medium",
                "options": [
                    {"value": "low", "name": "Low"},
                    {"value": "medium", "name": "Medium"},
                    {"value": "high", "name": "High", "settings": {"reasoningEffort": "high"}},
                ],
            },
            {"category": "mode", "currentValue": "plan", "options": [{"value": "plan"}]},
        ]
    )
    assert [(t.value, t.name, t.default) for t in thought_levels] == [
        ("low", "Low", False),
        ("medium", "Medium", True),
        ("high", "High", False),
    ]
    assert all(t.source == "" for t in thought_levels)

    assert [m.id for m in models] == []
    assert [a.id for a in agents] == ["plan"]


@pytest.mark.asyncio
async def test_full_chain_collects_thought_levels() -> None:
    """Test that full chain collects thought levels."""
    collector = make_collector("metadata_thought_level.jsonl")
    result = await collector.collect(str(TESTS_DIR))
    assert [(t.value, t.name, t.default) for t in result.thought_levels] == [
        ("low", "Low", False),
        ("medium", "Medium", True),
        ("high", "High", False),
    ]
    assert all(t.source == "acp" for t in result.thought_levels)
    assert [(m.id, m.default) for m in result.models] == [("acme/one", True), ("acme/two", False)]
    await assert_process_reaped(collector)


def test_parse_commands_merges_multiple_updates_and_tolerates_malformed() -> None:
    """Test that parse commands merges multiple updates and tolerates malformed."""
    commands = _parse_commands(
        [
            {
                "sessionUpdate": "available_commands_update",
                "commands": [
                    {"name": "init", "description": "a\nb"},
                    "bad",
                    {"description": "without name"},
                ],
            },
            {"commands": [{"name": "review"}]},
            "not-a-dict",
        ]
    )
    assert [(c.name, c.description) for c in commands] == [("init", "a b"), ("review", "")]


def test_parse_commands_accepts_available_commands_field() -> None:
    """Test that parse commands accepts available commands field."""
    commands = _parse_commands(
        [
            {
                "sessionUpdate": "available_commands_update",
                "availableCommands": [
                    {"name": "review", "description": "review\nchanges"},
                    {"name": "init"},
                ],
            },
            {"sessionUpdate": "available_commands_update", "commands": [{"name": "legacy"}]},
            {"sessionUpdate": "available_commands_update"},
        ]
    )
    assert [(c.name, c.description) for c in commands] == [
        ("review", "review changes"),
        ("init", ""),
        ("legacy", ""),
    ]
