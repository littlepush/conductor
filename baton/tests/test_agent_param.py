"""Test agent param module."""

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

from baton import app as app_module
from baton.catalog import CATALOG, ProviderEntry, StartupCheckError
from baton.providers.acp.rpc import RpcError
from baton.providers.acp.session import AcpProvider
from baton.providers.base import Binding
from baton.providers.exec_mode.runner import ExecProvider
from mock_server import MockServer

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
WORKDIR = str(TESTS_DIR)
PROMPT = [{"type": "text", "text": "test prompt"}]
RUN_TIMEOUT = 60


def make_provider(scenario: str) -> AcpProvider:
    """Make provider."""
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
    )
    return AcpProvider(entry)


def make_exec_entry() -> ProviderEntry:
    """Make exec entry."""
    return ProviderEntry(
        name="exec-sample",
        mode="exec",
        command=sys.executable,
        args=[str(TESTS_DIR / "fixtures" / "exec" / "sample_cli.py")],
        timeout_seconds=10.0,
    )


def marker_text(workdir: Path) -> str:
    """Marker text."""
    path = workdir / "mode_marker.txt"
    return path.read_text(encoding="utf-8") if path.exists() else ""


async def run_prompt(
    provider: AcpProvider, workdir: Path, agent: str | None, binding: Binding | None = None
) -> list[Any]:
    """Run prompt."""
    session = await provider.open_session(workdir.as_posix(), binding or Binding(None), agent=agent)
    from baton.providers.base import TurnContext

    events: list[Any] = []
    turn = TurnContext(session_id="cs_1", provider="fake")
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
    await session.close()
    return events


@pytest.mark.asyncio
async def test_set_mode_via_available_modes(tmp_path) -> None:
    """Test that set mode via available modes."""
    provider = make_provider("modes_set_mode.jsonl")
    await provider.start()
    events = await run_prompt(provider, tmp_path, "plan")
    assert events[-1].data["stop_reason"] == "end_turn"
    assert marker_text(tmp_path) == "set_mode:plan\n"


@pytest.mark.asyncio
async def test_set_config_option_via_config_options(tmp_path) -> None:
    """Test that set config option via config options."""
    provider = make_provider("config_options_mode.jsonl")
    await provider.start()
    events = await run_prompt(provider, tmp_path, "build")
    assert events[-1].data["stop_reason"] == "end_turn"
    assert marker_text(tmp_path) == "set_config_option:mode:build\n"


@pytest.mark.asyncio
async def test_set_config_option_uses_config_id(tmp_path) -> None:
    """Test that set config option uses config id."""
    provider = make_provider("config_options_mode_configid.jsonl")
    await provider.start()
    events = await run_prompt(provider, tmp_path, "build")
    assert events[-1].data["stop_reason"] == "end_turn"
    assert marker_text(tmp_path) == "set_config_option:mode:build\n"


@pytest.mark.asyncio
async def test_set_config_option_falls_back_to_legacy_params(tmp_path) -> None:
    """Test that set config option falls back to legacy params."""
    provider = make_provider("config_options_mode_legacy_reject.jsonl")
    await provider.start()
    events = await run_prompt(provider, tmp_path, "build")
    assert events[-1].data["stop_reason"] == "end_turn"
    assert marker_text(tmp_path) == "set_config_option:mode:build\n"


@pytest.mark.asyncio
async def test_set_mode_already_in_rejection_accepted(tmp_path) -> None:
    """Issue #211: a resumed session already in plan mode rejects the re-sent
    session/set_mode with -32603 "Already in plan mode" — that counts as
    success and the turn still runs. The fake agent answers rejects before
    writing the mode marker, so an empty marker proves the request was really
    sent and rejected (not silently skipped)."""
    provider = make_provider("modes_set_mode_already_in.jsonl")
    await provider.start()
    events = await run_prompt(provider, tmp_path, "plan", binding=Binding("sess_fake_1"))
    assert events[-1].data["stop_reason"] == "end_turn"
    assert marker_text(tmp_path) == ""


@pytest.mark.asyncio
async def test_set_config_option_already_in_rejection_accepted(tmp_path) -> None:
    """Issue #211 on the configOptions channel: the same "already in that mode"
    rejection against session/set_config_option also counts as success."""
    provider = make_provider("config_options_mode_already_in.jsonl")
    await provider.start()
    events = await run_prompt(provider, tmp_path, "build")
    assert events[-1].data["stop_reason"] == "end_turn"
    assert marker_text(tmp_path) == ""


@pytest.mark.asyncio
async def test_set_mode_other_rejection_still_fails(tmp_path) -> None:
    """A rejection that does not say "already in <mode>" keeps failing session
    establishment — the tolerance must not swallow unrelated errors."""
    provider = make_provider("modes_set_mode_reject_other.jsonl")
    await provider.start()
    with pytest.raises(RpcError, match="switch failed"):
        await provider.open_session(tmp_path.as_posix(), Binding(None), agent="plan")


@pytest.mark.asyncio
async def test_unknown_agent_in_modes_rejected(tmp_path) -> None:
    """Test that unknown agent in modes rejected."""
    provider = make_provider("modes_set_mode.jsonl")
    await provider.start()
    with pytest.raises(StartupCheckError, match="not in the list of available modes"):
        await provider.open_session(tmp_path.as_posix(), Binding(None), agent="nope")


@pytest.mark.asyncio
async def test_unknown_agent_in_config_options_rejected(tmp_path) -> None:
    """Test that unknown agent in config options rejected."""
    provider = make_provider("config_options_mode.jsonl")
    await provider.start()
    with pytest.raises(StartupCheckError, match="not in the list of available modes"):
        await provider.open_session(tmp_path.as_posix(), Binding(None), agent="nope")


@pytest.mark.asyncio
async def test_no_mode_capability_rejected(tmp_path) -> None:
    """Test that no mode capability rejected."""
    provider = make_provider("no_mode_capability.jsonl")
    await provider.start()
    with pytest.raises(StartupCheckError, match="declares no mode capability"):
        await provider.open_session(tmp_path.as_posix(), Binding(None), agent="plan")


@pytest.mark.asyncio
async def test_without_agent_no_mode_requests(tmp_path) -> None:
    """Test that without agent no mode requests."""
    provider = make_provider("modes_set_mode.jsonl")
    await provider.start()
    await run_prompt(provider, tmp_path, None)
    assert marker_text(tmp_path) == ""


@pytest.mark.asyncio
async def test_exec_mode_with_agent_rejected(tmp_path) -> None:
    """Test that exec mode with agent rejected."""
    provider = ExecProvider(make_exec_entry())
    await provider.start()
    with pytest.raises(StartupCheckError, match="exec mode"):
        await provider.open_session(tmp_path.as_posix(), None, agent="plan")


@pytest.mark.asyncio
async def test_run_main_with_agent_full_turn(tmp_path, monkeypatch) -> None:
    """Test that run main with agent full turn."""
    server = MockServer()
    await server.start()
    try:
        entry = ProviderEntry(
            name="fake_agent_param",
            mode="acp",
            command=sys.executable,
            args=[str(AGENT), "--script", str(SCENARIOS / "modes_set_mode.jsonl")],
        )
        monkeypatch.setitem(CATALOG, entry.name, entry)
        marker = tmp_path / "mode_marker.txt"
        code = await asyncio.wait_for(
            app_module.run_main(
                entry.name, "cs_1", str(tmp_path), server.http_url, agent_cli="plan"
            ),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0

        assert marker.read_text(encoding="utf-8") == "set_mode:plan\n"
        assert server.event_types()[0] == "session_started"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_run_main_unknown_agent_exit2(tmp_path, monkeypatch) -> None:
    """Test that run main unknown agent exit2."""
    server = MockServer()
    await server.start()
    try:
        entry = ProviderEntry(
            name="fake_agent_param2",
            mode="acp",
            command=sys.executable,
            args=[str(AGENT), "--script", str(SCENARIOS / "modes_set_mode.jsonl")],
        )
        monkeypatch.setitem(CATALOG, entry.name, entry)
        code = await asyncio.wait_for(
            app_module.run_main(
                entry.name, "cs_1", str(tmp_path), server.http_url, agent_cli="nope"
            ),
            timeout=RUN_TIMEOUT,
        )
        assert code == 2
        assert not server.events
    finally:
        await server.stop()
