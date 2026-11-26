"""Test default mode module."""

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
from mock_server import MockServer

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
PROMPT = [{"type": "text", "text": "test prompt"}]
RUN_TIMEOUT = 60


def make_provider(scenario: str, **entry_kwargs: Any) -> AcpProvider:
    """Make provider."""
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
        **entry_kwargs,
    )
    return AcpProvider(entry)


def marker_text(workdir: Path) -> str:
    """Marker text."""
    path = workdir / "mode_marker.txt"
    return path.read_text(encoding="utf-8") if path.exists() else ""


async def open_and_run(
    provider: AcpProvider, workdir: Path, binding: Binding | None = None, agent: str | None = None
) -> tuple[Any, list[Any]]:
    """Open and run."""
    session = await provider.open_session(workdir.as_posix(), binding or Binding(None), agent=agent)
    from baton.providers.base import TurnContext

    events: list[Any] = []
    turn = TurnContext(session_id="cs_1", provider="fake")
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
    await session.close()
    return session, events


@pytest.mark.asyncio
async def test_default_mode_applied_without_agent(tmp_path) -> None:
    """Test that default mode applied without agent."""
    provider = make_provider("modes_set_mode.jsonl", default_mode="plan")
    await provider.start()
    session, events = await open_and_run(provider, tmp_path)
    assert marker_text(tmp_path) == "set_mode:plan\n"
    assert session.default_mode_apply_error is None
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_default_mode_via_config_options(tmp_path) -> None:
    """Test that default mode via config options."""
    provider = make_provider("config_options_mode.jsonl", default_mode="build")
    await provider.start()
    session, _ = await open_and_run(provider, tmp_path)
    assert marker_text(tmp_path) == "set_config_option:mode:build\n"
    assert session.default_mode_apply_error is None


@pytest.mark.asyncio
async def test_agent_overrides_default_mode(tmp_path) -> None:
    """Test that agent overrides default mode."""
    provider = make_provider("modes_set_mode.jsonl", default_mode="build")
    await provider.start()
    await open_and_run(provider, tmp_path, agent="plan")
    assert marker_text(tmp_path) == "set_mode:plan\n"


@pytest.mark.asyncio
async def test_new_session_unknown_mode_raises(tmp_path) -> None:
    """Test that new session unknown mode raises."""
    provider = make_provider("modes_set_mode.jsonl", default_mode="yolo")
    await provider.start()
    with pytest.raises(StartupCheckError, match="not in the list of available modes"):
        await provider.open_session(tmp_path.as_posix(), Binding(None))


@pytest.mark.asyncio
async def test_new_session_no_mode_capability_raises(tmp_path) -> None:
    """Test that new session no mode capability raises."""
    provider = make_provider("no_mode_capability.jsonl", default_mode="plan")
    await provider.start()
    with pytest.raises(StartupCheckError, match="declares no mode capability"):
        await provider.open_session(tmp_path.as_posix(), Binding(None))


@pytest.mark.asyncio
async def test_resume_failure_degrades(tmp_path) -> None:
    """Test that resume failure degrades."""
    provider = make_provider("modes_set_mode.jsonl", default_mode="yolo")
    await provider.start()

    session, events = await open_and_run(provider, tmp_path, binding=Binding("sess_prev"))
    assert session.default_mode_apply_error is not None
    assert "default_mode_apply_failed" in session.default_mode_apply_error
    assert marker_text(tmp_path) == ""
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_resume_failure_run_emits_error_event(tmp_path, monkeypatch) -> None:
    """Test that resume failure run emits error event."""
    server = MockServer()
    await server.start()
    try:
        base_args = [str(AGENT), "--script", str(SCENARIOS / "modes_set_mode.jsonl")]

        monkeypatch.setitem(
            CATALOG,
            "fake_dm_run",
            ProviderEntry(
                name="fake_dm_run",
                mode="acp",
                command=sys.executable,
                args=base_args,
                default_mode="plan",
            ),
        )
        code = await asyncio.wait_for(
            app_module.run_main("fake_dm_run", "cs_dm", str(tmp_path), server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0
        assert server.bindings[("cs_dm", "fake_dm_run")] == "sess_fake_1"
        server.reset_events()

        monkeypatch.setitem(
            CATALOG,
            "fake_dm_run",
            ProviderEntry(
                name="fake_dm_run",
                mode="acp",
                command=sys.executable,
                args=base_args,
                default_mode="yolo",
            ),
        )
        code = await asyncio.wait_for(
            app_module.run_main("fake_dm_run", "cs_dm", str(tmp_path), server.http_url),
            timeout=RUN_TIMEOUT,
        )
        assert code == 0
        types = server.event_types()
        assert "error" in types
        assert types.index("error") < types.index("session_started")
        assert types[-1] == "turn_finished"
    finally:
        await server.stop()


def test_resume_failure_probe_prints_error_line(monkeypatch, tmp_path) -> None:
    """Test that resume failure probe prints error line."""
    import io
    import json

    home = tmp_path / "home"
    debug_dir = home / "baton" / "debug"
    debug_dir.mkdir(parents=True)
    (debug_dir / "cs_dm_probe.json").write_text(
        json.dumps({"fake_dm_probe": "sess_prev"}), encoding="utf-8"
    )
    monkeypatch.setenv("BATON_HOME", str(home))
    monkeypatch.setitem(
        CATALOG,
        "fake_dm_probe",
        ProviderEntry(
            name="fake_dm_probe",
            mode="acp",
            command=sys.executable,
            args=[str(AGENT), "--script", str(SCENARIOS / "modes_set_mode.jsonl")],
            default_mode="yolo",
        ),
    )
    workdir = tmp_path / "work"
    workdir.mkdir()
    buffer = io.StringIO()
    code = asyncio.run(
        app_module.probe_main(
            "fake_dm_probe",
            "cs_dm_probe",
            str(workdir.as_posix()),
            "hello",
            fresh=False,
            out=buffer,
        )
    )
    assert code == 0
    out = buffer.getvalue()
    assert "[error] default_mode_apply_failed:" in out
    assert out.index("[session]") < out.index("[error]") < out.index("[turn] start")
    assert marker_text(workdir) == ""


@pytest.mark.asyncio
async def test_no_default_mode_no_mode_requests(tmp_path) -> None:
    """Test that no default mode no mode requests."""
    provider = make_provider("modes_set_mode.jsonl")
    await provider.start()
    session, _ = await open_and_run(provider, tmp_path)
    assert marker_text(tmp_path) == ""
    assert session.default_mode_apply_error is None


def test_entries_without_new_fields_unchanged() -> None:
    """Test that entries without new fields unchanged."""
    from baton.catalog import fidelity_of, resolve
    from baton.events import FIDELITY_FULL, FIDELITY_PARTIAL

    for name in ("opencode", "zcode"):
        entry = resolve(name)
        assert entry.default_mode is None
        assert entry.auth_probe is None
    assert fidelity_of(resolve("opencode")) == FIDELITY_FULL
    bare = ProviderEntry(name="x", mode="acp", command="x", missing=("usage",))
    assert bare.default_mode is None and bare.auth_probe is None
    assert fidelity_of(bare) == FIDELITY_PARTIAL


@pytest.mark.asyncio
async def test_connection_error_not_swallowed(tmp_path) -> None:
    """Test that connection error not swallowed."""
    provider = make_provider("modes_set_mode.jsonl", default_mode="plan")
    await provider.start()
    session = await provider.open_session(tmp_path.as_posix(), Binding("sess_prev"))
    try:

        async def raise_connection_error(mode_id: str) -> None:
            raise ConnectionError("transport dead")

        session._switch_mode = raise_connection_error  # type: ignore[method-assign]
        with pytest.raises(ConnectionError):
            await session.apply_default_mode()
        assert session.default_mode_apply_error is None
    finally:
        await session.close()


@pytest.mark.asyncio
async def test_rpc_error_swallowed_on_resume(tmp_path) -> None:
    """Test that rpc error swallowed on resume."""
    provider = make_provider("modes_set_mode.jsonl", default_mode="plan")
    await provider.start()
    session = await provider.open_session(tmp_path.as_posix(), Binding("sess_prev"))
    try:

        async def raise_rpc_error(mode_id: str) -> None:
            raise RpcError(-32000, "rejected")

        session._switch_mode = raise_rpc_error  # type: ignore[method-assign]
        await session.apply_default_mode()
        assert session.default_mode_apply_error is not None
        assert "-32000" in session.default_mode_apply_error
    finally:
        await session.close()
