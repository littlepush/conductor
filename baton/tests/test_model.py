"""Test model module."""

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
    provider: AcpProvider, workdir: Path, model: str | None
) -> tuple[Any, list[Any]]:
    """Run turn."""
    session = await provider.open_session(workdir.as_posix(), Binding(None), model=model)
    events: list[Any] = []
    turn = TurnContext(session_id="cs_1", provider="fake")
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
    await session.close()
    return session, events


@pytest.mark.asyncio
async def test_apply_model_hit(tmp_path) -> None:
    """Test that apply model hit."""
    provider = make_provider("model_select.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "acme/big-one")
    assert marker_text(tmp_path) == "set_config_option:model:acme/big-one\n"
    assert session.model_apply_error is None
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_value_not_in_options_degrades(tmp_path) -> None:
    """Test that value not in options degrades."""
    provider = make_provider("model_select.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "acme/nope")
    assert session.model_apply_error is not None
    assert "model_apply_failed" in session.model_apply_error
    for available in ("acme/small", "acme/big-one"):
        assert available in session.model_apply_error
    assert marker_text(tmp_path) == ""
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_no_model_option_degrades(tmp_path) -> None:
    """Test that no model option degrades."""
    provider = make_provider("thought_level_effort.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "acme/big-one")
    assert session.model_apply_error is not None
    assert "declares no model option" in session.model_apply_error
    assert marker_text(tmp_path) == ""
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_rpc_error_degrades(tmp_path) -> None:
    """Test that rpc error degrades."""
    provider = make_provider("model_reject.jsonl")
    await provider.start()
    session, events = await run_turn(provider, tmp_path, "acme/big-one")
    assert session.model_apply_error is not None
    assert "model_apply_failed" in session.model_apply_error
    assert "-32602" in session.model_apply_error
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_exec_mode_degrades(tmp_path) -> None:
    """Test that exec mode degrades."""
    provider = make_exec_provider()
    await provider.start()
    session = await provider.open_session(tmp_path.as_posix(), None, model="acme/big-one")
    assert session.model_apply_error is not None
    assert "exec mode has no ACP session" in session.model_apply_error


@pytest.mark.asyncio
async def test_omitted_no_calls(tmp_path) -> None:
    """Test that omitted no calls."""
    provider = make_provider("model_select.jsonl")
    await provider.start()
    session, _ = await run_turn(provider, tmp_path, None)
    assert marker_text(tmp_path) == ""
    assert session.model_apply_error is None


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
    install_catalog_provider(monkeypatch, "fake_model_run", "model_select.jsonl")
    server = MockServer()
    await server.start()
    try:
        code = await asyncio.wait_for(
            app_module.run_main(
                "fake_model_run",
                "cs_1",
                str(tmp_path),
                server.http_url,
                model_cli="acme/nope",
            ),
            timeout=60,
        )
        assert code == 0
        types = server.event_types()
        assert types[0] == "error"
        assert "session_started" in types
        assert types.index("error") < types.index("session_started")
        error = next(e for e in server.events if e["event"] == "error")
        assert error["data"]["code"] == "model_apply_failed"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_managed_run_stops_when_model_is_rejected(tmp_path, monkeypatch) -> None:
    install_catalog_provider(monkeypatch, "fake_managed_model", "model_select.jsonl")
    monkeypatch.setenv("CONDUCTOR_MANAGED_AUTH_MODE", "token")
    server = MockServer()
    await server.start()
    try:
        code = await asyncio.wait_for(
            app_module.run_main(
                "fake_managed_model",
                "cs_1",
                str(tmp_path),
                server.http_url,
                model_cli="acme/nope",
            ),
            timeout=60,
        )
        assert code == app_module.EXIT_STARTUP_CHECK
        assert server.event_types() == ["error"]
        error = server.events[0]
        assert error["data"] == {
            "code": "model_apply_failed",
            "message": error["data"]["message"],
            "recoverable": False,
        }
        assert marker_text(tmp_path) == ""
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_run_valid_model_no_error_event(tmp_path, monkeypatch) -> None:
    """Test that run valid model no error event."""
    install_catalog_provider(monkeypatch, "fake_model_run_ok", "model_select.jsonl")
    server = MockServer()
    await server.start()
    try:
        code = await asyncio.wait_for(
            app_module.run_main(
                "fake_model_run_ok",
                "cs_1",
                str(tmp_path),
                server.http_url,
                model_cli="acme/big-one",
            ),
            timeout=60,
        )
        assert code == 0
        assert "error" not in server.event_types()
        assert server.event_types()[0] == "session_started"
        assert marker_text(tmp_path) == "set_config_option:model:acme/big-one\n"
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
            "cs_model",
            str(tmp_path / "work"),
            "hello",
            fresh=True,
            out=buffer,
            **kwargs,
        )
    )
    return code, buffer.getvalue()


def test_probe_model_degrades_to_error_line(monkeypatch, tmp_path) -> None:
    """Test that probe model degrades to error line."""
    (tmp_path / "work").mkdir()
    code, out = _run_probe(
        monkeypatch,
        tmp_path,
        "fake_model_probe_bad",
        scenario="model_select.jsonl",
        model="acme/nope",
    )
    assert code == 0
    assert "[error] model_apply_failed:" in out
    assert "acme/small, acme/big-one" in out
    assert out.index("[session]") < out.index("[error]") < out.index("[turn] start")
    assert marker_text(tmp_path / "work") == ""


def test_probe_model_success_records_marker(monkeypatch, tmp_path) -> None:
    """Test that probe model success records marker."""
    (tmp_path / "work").mkdir()
    code, out = _run_probe(
        monkeypatch,
        tmp_path,
        "fake_model_probe_ok",
        scenario="model_select.jsonl",
        model="acme/big-one",
    )
    assert code == 0
    assert "[error]" not in out
    assert marker_text(tmp_path / "work") == "set_config_option:model:acme/big-one\n"
