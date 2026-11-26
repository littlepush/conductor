"""Test thought level module."""

import asyncio
import io
import sys
from pathlib import Path
from typing import Any

import pytest

from baton import app as app_module
from baton.catalog import CATALOG, ProviderEntry
from baton.providers.acp.session import AcpProvider
from baton.providers.base import Binding, TurnContext
from baton.providers.exec_mode.runner import ExecProvider
from mock_server import MockServer

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
PROMPT = [{"type": "text", "text": "test prompt"}]


def make_provider(scenario: str) -> AcpProvider:
    """Make provider."""
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
    )
    return AcpProvider(entry)


def make_exec_provider() -> ExecProvider:
    """Make exec provider."""
    return ExecProvider(
        ProviderEntry(
            name="exec-sample",
            mode="exec",
            command=sys.executable,
            args=[str(TESTS_DIR / "fixtures" / "exec" / "sample_cli.py")],
            timeout_seconds=10.0,
        )
    )


def marker_text(workdir: Path) -> str:
    """Marker text."""
    path = workdir / "mode_marker.txt"
    return path.read_text(encoding="utf-8") if path.exists() else ""


async def run_turn(
    provider: AcpProvider, workdir: Path, thought_level: str | None
) -> tuple[Any, list[Any]]:
    """Run turn."""
    session = await provider.open_session(
        workdir.as_posix(), Binding(None), thought_level=thought_level
    )
    events: list[Any] = []
    turn = TurnContext(session_id="cs_1", provider="fake")
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
    await session.close()
    return session, events


@pytest.mark.asyncio
async def test_apply_effort_low(tmp_path) -> None:
    """Test that apply effort low."""
    provider = make_provider("thought_level_effort.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "low")
    assert marker_text(tmp_path) == "set_config_option:effort:low\n"
    assert session.thought_level_apply_error is None
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_value_not_in_options_degrades(tmp_path) -> None:
    """Test that value not in options degrades."""
    provider = make_provider("thought_level_effort.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "ultra-turbo")
    assert session.thought_level_apply_error is not None
    assert "thought_level_apply_failed" in session.thought_level_apply_error
    for available in ("low", "high", "default"):
        assert available in session.thought_level_apply_error
    assert marker_text(tmp_path) == ""
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_no_thought_level_option_degrades(tmp_path) -> None:
    """Test that no thought level option degrades."""
    provider = make_provider("thought_level_none.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "low")
    assert session.thought_level_apply_error is not None
    assert "declares no thought_level option" in session.thought_level_apply_error
    assert marker_text(tmp_path) == ""
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_rpc_error_degrades(tmp_path) -> None:
    """Test that rpc error degrades."""
    provider = make_provider("thought_level_reject.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "low")
    assert session.thought_level_apply_error is not None
    assert "thought_level_apply_failed" in session.thought_level_apply_error
    assert "-32602" in session.thought_level_apply_error
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_exec_mode_degrades(tmp_path) -> None:
    """Test that exec mode degrades."""
    provider = make_exec_provider()
    await provider.start()
    session = await provider.open_session(tmp_path.as_posix(), None, thought_level="low")
    assert session.thought_level_apply_error is not None
    assert "exec mode has no ACP session" in session.thought_level_apply_error


@pytest.mark.asyncio
async def test_omitted_no_calls(tmp_path) -> None:
    """Test that omitted no calls."""
    provider = make_provider("thought_level_effort.jsonl")
    await provider.start()
    session, _ = await run_turn(provider, tmp_path, None)
    assert marker_text(tmp_path) == ""
    assert session.thought_level_apply_error is None


@pytest.mark.asyncio
async def test_config_id_retrieved_dynamically(tmp_path) -> None:
    """Test that config id retrieved dynamically."""
    provider = make_provider("thought_level_thinking.jsonl")
    await provider.start()
    session, _ = await run_turn(provider, tmp_path, "balanced")
    assert marker_text(tmp_path) == "set_config_option:thinking:balanced\n"
    assert session.thought_level_apply_error is None


@pytest.mark.asyncio
async def test_malformed_option_degrades_with_distinct_message(tmp_path) -> None:
    """Test that malformed option degrades with distinct message."""
    provider = make_provider("thought_level_malformed.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "low")
    assert session.thought_level_apply_error is not None
    assert "unexpected shape" in session.thought_level_apply_error
    assert "declares no" not in session.thought_level_apply_error
    assert events[-1].data["stop_reason"] == "end_turn"


def install_catalog_provider(monkeypatch, name: str, scenario: str) -> None:
    """Install catalog provider."""
    monkeypatch.setitem(
        CATALOG,
        name,
        ProviderEntry(
            name=name,
            mode="acp",
            command=sys.executable,
            args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
        ),
    )


@pytest.mark.asyncio
async def test_run_error_event_precedes_session_started(tmp_path, monkeypatch) -> None:
    """Test that run error event precedes session started."""
    install_catalog_provider(monkeypatch, "fake_tl_run", "thought_level_effort.jsonl")
    server = MockServer()
    await server.start()
    try:
        code = await asyncio.wait_for(
            app_module.run_main(
                "fake_tl_run",
                "cs_1",
                str(tmp_path),
                server.http_url,
                thought_level_cli="ultra-turbo",
            ),
            timeout=60,
        )
        assert code == 0
        types = server.event_types()
        assert types[0] == "error"
        assert "session_started" in types
        assert types.index("error") < types.index("session_started")
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_run_valid_level_no_error_event(tmp_path, monkeypatch) -> None:
    """Test that run valid level no error event."""
    install_catalog_provider(monkeypatch, "fake_tl_run_ok", "thought_level_effort.jsonl")
    server = MockServer()
    await server.start()
    try:
        code = await asyncio.wait_for(
            app_module.run_main(
                "fake_tl_run_ok", "cs_1", str(tmp_path), server.http_url, thought_level_cli="low"
            ),
            timeout=60,
        )
        assert code == 0
        assert "error" not in server.event_types()
        assert server.event_types()[0] == "session_started"
        assert marker_text(tmp_path) == "set_config_option:effort:low\n"
    finally:
        await server.stop()


def _run_probe(monkeypatch, tmp_path, name: str, **kwargs) -> tuple[int, str]:
    """Run probe."""
    monkeypatch.setenv("BATON_HOME", str(tmp_path / "home"))
    install_catalog_provider(monkeypatch, name, kwargs.pop("scenario"))
    buffer = io.StringIO()
    code = asyncio.run(
        app_module.probe_main(
            name,
            "cs_tl",
            str(tmp_path / "work"),
            "hello",
            fresh=True,
            out=buffer,
            **kwargs,
        )
    )
    return code, buffer.getvalue()


def test_probe_thought_level_degrades_to_error_line(monkeypatch, tmp_path) -> None:
    """Test that probe thought level degrades to error line."""
    (tmp_path / "work").mkdir()
    code, out = _run_probe(
        monkeypatch,
        tmp_path,
        "fake_tl_probe_bad",
        scenario="thought_level_effort.jsonl",
        thought_level="ultra-turbo",
    )
    assert code == 0
    assert "[error] thought_level_apply_failed:" in out
    assert "low, high, default" in out
    assert out.index("[session]") < out.index("[error]") < out.index("[turn] start")
    assert marker_text(tmp_path / "work") == ""


def test_probe_thought_level_success_records_marker(monkeypatch, tmp_path) -> None:
    """Test that probe thought level success records marker."""
    (tmp_path / "work").mkdir()
    code, out = _run_probe(
        monkeypatch,
        tmp_path,
        "fake_tl_probe_ok",
        scenario="thought_level_effort.jsonl",
        thought_level="low",
    )
    assert code == 0
    assert "[error]" not in out
    assert marker_text(tmp_path / "work") == "set_config_option:effort:low\n"


def test_probe_agent_switches_mode(monkeypatch, tmp_path) -> None:
    """Test that probe agent switches mode."""
    (tmp_path / "work").mkdir()
    code, out = _run_probe(
        monkeypatch,
        tmp_path,
        "fake_tl_probe_agent",
        scenario="modes_set_mode.jsonl",
        agent_cli="plan",
    )
    assert code == 0
    assert marker_text(tmp_path / "work") == "set_mode:plan\n"
    assert "[error]" not in out


def test_probe_agent_unknown_startup_check_exit2(monkeypatch, tmp_path) -> None:
    """Test that probe agent unknown startup check exit2."""
    (tmp_path / "work").mkdir()
    code, out = _run_probe(
        monkeypatch,
        tmp_path,
        "fake_tl_probe_agent_bad",
        scenario="modes_set_mode.jsonl",
        agent_cli="nope",
    )
    assert code == 2
    assert "startup check failed" in out
