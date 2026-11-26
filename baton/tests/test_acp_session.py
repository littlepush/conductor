"""Test acp session module."""

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from baton.catalog import ProviderEntry
from baton.events import (
    EVENT_ERROR,
    EVENT_MESSAGE_CHUNK,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    EVENT_USAGE,
)
from baton.providers import kimi_telemetry
from baton.providers.acp.session import (
    AcpProvider,
    AcpSession,
    _ensure_resource_link_names,
    _resource_link_name,
)
from baton.providers.base import Binding, TurnContext

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
WORKDIR = str(TESTS_DIR)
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


def make_telemetry_provider(scenario: str) -> AcpProvider:
    """Make telemetry provider."""
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
        usage_telemetry="kimi-wire",
    )
    return AcpProvider(entry)


def make_title_provider(scenario: str) -> AcpProvider:
    """Make title provider."""
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
        title_read="kimi-state",
    )
    return AcpProvider(entry)


async def run_turn(
    provider: AcpProvider, binding: Binding | None, blocks: list[dict] | None = None
) -> tuple[AcpSession, list[Any]]:
    """Run turn."""
    session = await provider.open_session(WORKDIR, binding)
    turn = TurnContext(session_id="cs_1", provider="fake")
    events: list[Any] = []
    async for event in session.prompt(turn, blocks if blocks is not None else PROMPT):
        events.append(event)
    await session.close()
    return session, events


@pytest.mark.asyncio
async def test_turn_usage_reported_in_turn_finished() -> None:
    """Test that turn usage reported in turn finished."""
    provider = make_provider("acp_turn_usage.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    finished = events[-1]
    assert finished.event == EVENT_TURN_FINISHED
    assert finished.data["usage"] == {
        "input_tokens": 7132,
        "output_tokens": 16,
        "cache_read_tokens": 1024,
        "reasoning_output_tokens": 21,
        "used": 8193,
        "size": 1048576,
        "cost": {"amount": 0, "currency": "USD"},
    }

    usage_events = [e for e in events if e.event == EVENT_USAGE]
    assert usage_events and usage_events[0].data["used"] == 8193


@pytest.mark.asyncio
async def test_turn_usage_partial_without_response_usage() -> None:
    """Test that turn usage partial without response usage."""
    provider = make_provider("acp_usage_update_only.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    finished = events[-1]
    assert finished.event == EVENT_TURN_FINISHED
    assert finished.data["usage"] == {"used": 100, "size": 1000}


@pytest.mark.asyncio
async def test_turn_usage_none_when_agent_provides_nothing() -> None:
    """Test that turn usage none when agent provides nothing."""
    provider = make_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    finished = events[-1]
    assert finished.event == EVENT_TURN_FINISHED
    assert finished.data["usage"] is None


@pytest.mark.asyncio
async def test_new_flow_end_to_end() -> None:
    """Test that new flow end to end."""
    provider = make_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert session.resumed == "new"
    assert session.agent_session_id == "sess_fake_1"
    assert events[0].event == EVENT_TURN_STARTED
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"

    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assert any(e.data["role"] == "reasoning" for e in chunks)
    assert any(e.data["message_id"] == "m9" and e.data["role"] == "assistant" for e in chunks)

    thought = next(e for e in chunks if e.data["role"] == "reasoning")
    assert thought.data["synthetic_message_id"] is True

    tools = [e for e in events if e.event == EVENT_TOOL_CALL]
    assert tools[0].data["action"] == "read_file"
    assert tools[0].data["targets"] == [f"{WORKDIR}/README.md"]
    assert tools[-1].data["status"] == "completed"


@pytest.mark.asyncio
async def test_resume_without_replay() -> None:
    """Test that resume without replay."""
    provider = make_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding("sess_prev"))

    assert session.resumed == "resume"
    assert session.agent_session_id == "sess_prev"
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_resume_reads_local_title(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that resume reads local title."""
    state_dir = tmp_path / "sessions" / "wd_test" / "sess_prev"
    state_dir.mkdir(parents=True)
    (state_dir / "state.json").write_text(
        json.dumps(
            {
                "title": "fix login timeout when",
                "titleKind": "generated",
                "isCustomTitle": False,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("KIMI_CODE_HOME", str(tmp_path))

    provider = make_title_provider("new_flow.jsonl")
    await provider.start()
    session, _events = await run_turn(provider, Binding("sess_prev"))
    assert session.initial_title() == {
        "title": "fix login timeout when",
        "source": "generated",
    }

    (state_dir / "state.json").write_text(
        json.dumps(
            {"title": "user input original text sand wind moon stone", "titleKind": "replaceable"},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    provider2 = make_title_provider("new_flow.jsonl")
    await provider2.start()
    session2, _ = await run_turn(provider2, Binding("sess_prev"))
    assert session2.initial_title() is None


@pytest.mark.asyncio
async def test_new_session_skips_local_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that new session skips local title."""
    monkeypatch.setenv("KIMI_CODE_HOME", str(tmp_path))
    provider = make_title_provider("new_flow.jsonl")
    await provider.start()
    session, _ = await run_turn(provider, Binding(None))
    assert session.resumed == "new"
    assert session.initial_title() is None


@pytest.mark.asyncio
async def test_no_title_read_flag_never_touches_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that no title read flag never touches disk."""
    state_dir = tmp_path / "sessions" / "wd_test" / "sess_prev"
    state_dir.mkdir(parents=True)
    (state_dir / "state.json").write_text(
        json.dumps({"title": "violet orchid forest dawn", "titleKind": "generated"}),
        encoding="utf-8",
    )
    monkeypatch.setenv("KIMI_CODE_HOME", str(tmp_path))

    provider = make_provider("new_flow.jsonl")
    await provider.start()
    session, _ = await run_turn(provider, Binding("sess_prev"))
    assert session.initial_title() is None


@pytest.mark.asyncio
async def test_load_swallows_replay() -> None:
    """Test that load swallows replay."""
    provider = make_provider("load_replay.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding("sess_prev"))

    assert session.resumed == "load"
    assert session.agent_session_id == "sess_prev"
    texts = [
        e.data["content"].get("text", "")
        for e in events
        if e.event == EVENT_MESSAGE_CHUNK and isinstance(e.data.get("content"), dict)
    ]
    assert "new content" in texts
    assert all("wood reed rain pond" not in t for t in texts)


@pytest.mark.asyncio
async def test_malicious_stream_does_not_crash() -> None:
    """Test that malicious stream does not crash."""
    provider = make_provider("malformed_stream.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assert any("birch snow marsh iris" in str(e.data.get("content")) for e in chunks)

    assert any("malformed" in line for line in session._rpc.transport.stderr_tail)  # noqa: SLF001


@pytest.mark.asyncio
async def test_cancel_yields_cancelled_turn() -> None:
    """Test that cancel yields cancelled turn."""
    provider = make_provider("cancel_flow.jsonl")
    await provider.start()
    session = await provider.open_session(WORKDIR, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")

    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
        if event.event == EVENT_MESSAGE_CHUNK:
            await session.cancel()
    await session.close()

    finished = [e for e in events if e.event == EVENT_TURN_FINISHED]
    assert len(finished) == 1
    assert finished[0].data["stop_reason"] == "cancelled"


@pytest.mark.asyncio
async def test_agent_crash_synthesizes_error_turn() -> None:
    """Test that agent crash synthesizes error turn."""
    provider = make_provider("hang_until_cancel.jsonl")
    await provider.start()
    session = await provider.open_session(WORKDIR, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")

    events: list[Any] = []

    async def consume() -> None:
        async for event in session.prompt(turn, PROMPT):
            events.append(event)

    consumer = asyncio.create_task(consume())

    deadline = asyncio.get_running_loop().time() + 10
    while not any(e.event == EVENT_MESSAGE_CHUNK for e in events):
        assert asyncio.get_running_loop().time() < deadline, (
            "olive river sage moss message timeout when"
        )
        await asyncio.sleep(0.02)
    assert session._rpc.transport._process is not None  # noqa: SLF001
    session._rpc.transport._process.kill()
    await asyncio.wait_for(consumer, timeout=10)
    await session.close()

    codes = [e.data["code"] for e in events if e.event == "error"]
    assert codes, "must combine error event"
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "error"


@pytest.mark.asyncio
async def test_provider_spawns_resolved_binary_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Test that provider spawns resolved binary path."""
    from baton.catalog import provider_bin_env_name

    binary = tmp_path / "demo-bin"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv(provider_bin_env_name("demo"), str(binary))
    entry = ProviderEntry(name="demo", mode="acp", command="demo-bin")
    provider = AcpProvider(entry)

    await provider.start()

    assert provider._entry.command == str(binary)


@pytest.mark.asyncio
async def test_open_session_records_failure_phase(tmp_path: Path) -> None:
    """Test that open session records failure phase."""
    entry = ProviderEntry(name="dead", mode="acp", command="false")
    provider = AcpProvider(entry)
    await provider.start()

    from baton.providers.acp.rpc import RpcError

    with pytest.raises((RpcError, ConnectionError)):
        await provider.open_session(tmp_path.as_posix(), Binding(None))
    assert provider.current_phase == "initialize"


_IMAGE_PROMPT = [
    {
        "type": "resource_link",
        "uri": "file:///Users/test/.conductor/podium/uploads/sessions/cs_x/image.png",
    },
    {"type": "text", "text": "view under reed river glade wood"},
]


@pytest.mark.asyncio
async def test_prompt_fills_missing_resource_link_name() -> None:
    """Test that prompt fills missing resource link name."""
    provider = make_provider("acp_resource_link_name.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None), blocks=_IMAGE_PROMPT)

    finished = events[-1]
    assert finished.event == EVENT_TURN_FINISHED
    assert finished.data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_prompt_nameless_block_rejected_by_strict_agent() -> None:
    """Test that prompt nameless block rejected by strict agent."""
    provider = make_provider("acp_resource_link_name_negative.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None), blocks=_IMAGE_PROMPT)

    finished = events[-1]
    assert finished.event == EVENT_TURN_FINISHED
    assert finished.data["stop_reason"] == "error"
    errors = [e for e in events if e.event == EVENT_ERROR]
    assert errors and errors[0].data["code"] == "agent_error"


def test_ensure_resource_link_names_fills_from_uri() -> None:
    """Test that ensure resource link names fills from uri."""
    blocks = [
        {"type": "resource_link", "uri": "file:///a/b/pic%201.png"},
        {"type": "text", "text": "hello"},
    ]
    patched = _ensure_resource_link_names(blocks)
    assert patched[0] == {
        "type": "resource_link",
        "uri": "file:///a/b/pic%201.png",
        "name": "pic 1.png",
    }
    assert patched[1] is blocks[1]

    assert blocks[0] == {"type": "resource_link", "uri": "file:///a/b/pic%201.png"}
    assert len(blocks) == 2


def test_ensure_resource_link_names_keeps_existing_name() -> None:
    """Test that ensure resource link names keeps existing name."""
    blocks = [{"type": "resource_link", "uri": "file:///a/x.png", "name": "custom.png"}]
    assert _ensure_resource_link_names(blocks) == [
        {"type": "resource_link", "uri": "file:///a/x.png", "name": "custom.png"}
    ]


def test_ensure_resource_link_names_no_gap_returns_same_list() -> None:
    """Test that ensure resource link names no gap returns same list."""
    blocks = [{"type": "text", "text": "only with text"}]
    assert _ensure_resource_link_names(blocks) is blocks


def test_resource_link_name_falls_back_to_uri() -> None:
    """Test that resource link name falls back to uri."""
    assert _resource_link_name("file:///") == "file:///"
    assert _resource_link_name("") == ""
    assert _resource_link_name("file:///a/b/diagram.png") == "diagram.png"


@pytest.mark.asyncio
async def test_agent_error_data_reaches_error_event_message() -> None:
    """Test that agent error data reaches error event message."""
    provider = make_provider("acp_prompt_error_data.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    errors = [e for e in events if e.event == EVENT_ERROR]
    assert errors and errors[0].data["code"] == "agent_error"
    message = errors[0].data["message"]
    assert "code=-32602" in message
    assert "Invalid params" in message
    assert "data=" in message
    assert "expected string, received undefined" in message

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "error"


class _TelemetryDouble:
    """Telemetry Double."""

    def __init__(
        self,
        snapshot_result: dict[str, int] | None,
        supplement_result: dict[str, int] | None,
    ) -> None:
        self.snapshot_result = snapshot_result
        self.supplement_result = supplement_result
        self.snapshot_calls: list[str] = []
        self.collect_calls: list[tuple[str, dict[str, int] | None]] = []

    def snapshot_wire_offsets(
        self, agent_session_id: str, **_kwargs: object
    ) -> dict[str, int] | None:
        self.snapshot_calls.append(agent_session_id)
        return self.snapshot_result

    def collect_turn_usage(
        self, agent_session_id: str, snapshot: dict[str, int] | None, **_kwargs: object
    ) -> dict[str, int] | None:
        self.collect_calls.append((agent_session_id, snapshot))
        return self.supplement_result


def install_telemetry_double(monkeypatch: pytest.MonkeyPatch, double: _TelemetryDouble) -> None:
    """Install telemetry double."""
    monkeypatch.setattr(kimi_telemetry, "snapshot_wire_offsets", double.snapshot_wire_offsets)
    monkeypatch.setattr(kimi_telemetry, "collect_turn_usage", double.collect_turn_usage)
    monkeypatch.setattr("baton.providers.acp.session.WIRE_FLUSH_GRACE_SECONDS", 0.0)


@pytest.mark.asyncio
async def test_telemetry_fills_both_keys_without_response_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that telemetry fills both keys without response usage."""
    double = _TelemetryDouble(
        snapshot_result={"agents/main/wire.jsonl": 0},
        supplement_result={"input_tokens": 123, "output_tokens": 45},
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_telemetry_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert double.snapshot_calls == ["sess_fake_1"]
    assert double.collect_calls == [("sess_fake_1", {"agents/main/wire.jsonl": 0})]
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["usage"] == {"input_tokens": 123, "output_tokens": 45}


@pytest.mark.asyncio
async def test_telemetry_defers_to_response_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that telemetry defers to response usage."""
    double = _TelemetryDouble(
        snapshot_result={"agents/main/wire.jsonl": 0},
        supplement_result={"input_tokens": 999, "output_tokens": 999},
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_telemetry_provider("acp_turn_usage.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert double.collect_calls
    assert events[-1].data["usage"] == {
        "input_tokens": 7132,
        "output_tokens": 16,
        "cache_read_tokens": 1024,
        "reasoning_output_tokens": 21,
        "used": 8193,
        "size": 1048576,
        "cost": {"amount": 0, "currency": "USD"},
    }


@pytest.mark.asyncio
async def test_telemetry_fills_only_missing_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that telemetry fills only missing keys."""
    double = _TelemetryDouble(
        snapshot_result={"agents/main/wire.jsonl": 0},
        supplement_result={"input_tokens": 123, "output_tokens": 45},
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_telemetry_provider("acp_usage_update_only.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert events[-1].data["usage"] == {
        "used": 100,
        "size": 1000,
        "input_tokens": 123,
        "output_tokens": 45,
    }


@pytest.mark.asyncio
async def test_error_turn_skips_telemetry_collection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that error turn skips telemetry collection."""
    double = _TelemetryDouble(
        snapshot_result={"agents/main/wire.jsonl": 0},
        supplement_result={"input_tokens": 123, "output_tokens": 45},
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_telemetry_provider("acp_prompt_error_data.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert events[-1].data["stop_reason"] == "error"
    assert events[-1].data["usage"] is None
    assert double.snapshot_calls == ["sess_fake_1"]
    assert double.collect_calls == []


@pytest.mark.asyncio
async def test_cancelled_turn_still_supplemented(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that cancelled turn still supplemented."""
    double = _TelemetryDouble(
        snapshot_result={"agents/main/wire.jsonl": 0},
        supplement_result={"input_tokens": 123, "output_tokens": 45},
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_telemetry_provider("cancel_flow.jsonl")
    await provider.start()
    session = await provider.open_session(WORKDIR, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")

    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
        if event.event == EVENT_MESSAGE_CHUNK:
            await session.cancel()
    await session.close()

    finished = [e for e in events if e.event == EVENT_TURN_FINISHED]
    assert len(finished) == 1
    assert finished[0].data["stop_reason"] == "cancelled"
    assert finished[0].data["usage"] == {"input_tokens": 123, "output_tokens": 45}
    assert double.collect_calls


@pytest.mark.asyncio
async def test_undeclared_telemetry_never_triggers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that undeclared telemetry never triggers."""
    double = _TelemetryDouble(
        snapshot_result={"agents/main/wire.jsonl": 0},
        supplement_result={"input_tokens": 123, "output_tokens": 45},
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert double.snapshot_calls == []
    assert double.collect_calls == []
    assert events[-1].data["usage"] is None


@pytest.mark.asyncio
async def test_snapshot_failure_skips_collection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that snapshot failure skips collection."""
    double = _TelemetryDouble(
        snapshot_result=None,
        supplement_result={"input_tokens": 123, "output_tokens": 45},
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_telemetry_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert double.snapshot_calls == ["sess_fake_1"]
    assert double.collect_calls == []
    assert events[-1].data["usage"] is None


@pytest.mark.asyncio
async def test_collect_none_keeps_keys_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that collect none keeps keys missing."""
    double = _TelemetryDouble(
        snapshot_result={"agents/main/wire.jsonl": 0},
        supplement_result=None,
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_telemetry_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert double.collect_calls
    assert events[-1].data["usage"] is None
