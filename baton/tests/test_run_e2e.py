"""Test run e2e module."""

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

from baton import app as app_module
from baton.catalog import CATALOG, ProviderEntry
from mock_server import MockServer

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
WORKDIR = str(TESTS_DIR)
RUN_TIMEOUT = 60


def make_entry(name: str, scenario: str, output_mode: str = "stream") -> ProviderEntry:
    """Make entry."""
    return ProviderEntry(
        name=name,
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
        output_mode=output_mode,
    )


async def run_once(server: Any, entry: ProviderEntry, session_id: str, monkeypatch=None) -> int:
    """Run once."""
    monkeypatch.setitem(CATALOG, entry.name, entry)
    return await asyncio.wait_for(
        app_module.run_main(entry.name, session_id, WORKDIR, server.http_url),
        timeout=RUN_TIMEOUT,
    )


def events_of(server: Any, event_name: str) -> list[dict]:
    return [event for event in server.events if event.get("event") == event_name]


@pytest.mark.asyncio
async def test_binding_exchange_full_matrix(monkeypatch) -> None:
    """Test that binding exchange full matrix."""
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.05)
    server = MockServer()
    await server.start()
    try:
        entry_a = make_entry("fake_a", "new_flow.jsonl")
        entry_b = make_entry("fake_b", "new_flow.jsonl")

        code = await run_once(server, entry_a, "cs_1", monkeypatch)
        assert code == 0
        assert server.bindings[("cs_1", "fake_a")] == "sess_fake_1"
        started = events_of(server, "session_started")
        assert started[0]["data"]["resumed"] == "new"
        assert started[0]["data"]["agent_session_id"] == "sess_fake_1"
        codes = [e["data"]["code"] for e in events_of(server, "error")]
        assert "binding_write_failed" not in codes

        server.reset_events()
        code = await run_once(server, entry_a, "cs_1", monkeypatch)
        assert code == 0
        started = events_of(server, "session_started")
        assert started[0]["data"]["resumed"] == "resume"
        assert started[0]["data"]["agent_session_id"] == "sess_fake_1"

        server.reset_events()
        code = await run_once(server, entry_b, "cs_1", monkeypatch)
        assert code == 0
        started = events_of(server, "session_started")
        assert started[0]["data"]["resumed"] == "new"
        assert server.bindings[("cs_1", "fake_b")] == "sess_fake_1"
        assert server.bindings[("cs_1", "fake_a")] == "sess_fake_1"

        server.reset_events()
        code = await run_once(server, entry_a, "cs_1", monkeypatch)
        assert code == 0
        started = events_of(server, "session_started")
        assert started[0]["data"]["resumed"] == "resume"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_event_flow_complete_no_dangling_turn(monkeypatch) -> None:
    """Test that event flow complete no dangling turn."""
    server = MockServer()
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a", "new_flow.jsonl"), "cs_1", monkeypatch)
        assert code == 0
        types = server.event_types()
        assert types[0] == "session_started"
        assert "turn_started" in types
        assert "message_chunk" in types
        assert "tool_call" in types
        assert types.count("turn_started") == 1
        assert types.count("turn_finished") == 1
        assert types[-1] == "turn_finished"
        assert server.events[-1]["data"]["stop_reason"] == "end_turn"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_disconnect_reconnect_resend_dedup(monkeypatch) -> None:
    """Test that disconnect reconnect resend dedup."""
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.05)
    monkeypatch.setattr("baton.upstream.ws.MAX_BACKOFF", 0.2)
    server = MockServer(drop_after_events=2)
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a", "new_flow.jsonl"), "cs_1", monkeypatch)
        assert code == 0

        ids = [event["event_id"] for event in server.events]
        assert len(ids) == len(set(ids))

        assert server.raw_event_count > len(server.events)

        assert server.event_types().count("turn_finished") == 1
        assert server.event_types()[-1] == "turn_finished"

        assert server.event_types()[0] == "session_started"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_duplicate_prompt_rejected(monkeypatch) -> None:
    """Test that duplicate prompt rejected."""
    server = MockServer(double_prompt=True)
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a", "new_flow.jsonl"), "cs_1", monkeypatch)
        assert code == 0
        errors = events_of(server, "error")
        dup = [e for e in errors if e["data"]["code"] == "duplicate_prompt"]
        assert len(dup) == 1
        assert dup[0]["cmd_id"] == "cmd_p2"
        assert dup[0]["data"]["recoverable"] is False

        assert server.event_types().count("turn_finished") == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_binding_write_failure_continues_turn(monkeypatch) -> None:
    """Test that binding write failure continues turn."""
    server = MockServer(put_binding_status=[500, 500, 500, 500])
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a", "new_flow.jsonl"), "cs_1", monkeypatch)
        assert code == 0
        errors = events_of(server, "error")
        failed = [e for e in errors if e["data"]["code"] == "binding_write_failed"]
        assert len(failed) == 1
        assert failed[0]["data"]["recoverable"] is True

        started = events_of(server, "session_started")
        assert started[0]["data"]["agent_session_id"] == "sess_fake_1"
        assert server.event_types().count("turn_finished") == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_cancel_turn_graceful(monkeypatch) -> None:
    """Test that cancel turn graceful."""
    server = MockServer(cancel_on_event="message_chunk")
    await server.start()
    try:
        code = await run_once(
            server, make_entry("fake_a", "hang_until_cancel.jsonl"), "cs_1", monkeypatch
        )
        assert code == 0
        assert server.event_types()[-1] == "turn_finished"
        assert server.events[-1]["data"]["stop_reason"] == "cancelled"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_message_mode_output(monkeypatch) -> None:
    """Test that message mode output."""
    server = MockServer()
    await server.start()
    try:
        code = await run_once(
            server,
            make_entry("fake_a", "new_flow.jsonl", output_mode="message"),
            "cs_1",
            monkeypatch,
        )
        assert code == 0
        types = server.event_types()
        assert "message_chunk" not in types
        messages = events_of(server, "message")
        assert len(messages) == 2
        by_role = {m["data"]["role"]: m for m in messages}
        assert by_role["reasoning"]["data"]["content"] == [{"type": "text", "text": "review first"}]
        assert by_role["reasoning"]["data"]["synthetic_message_id"] is True
        assert by_role["assistant"]["data"]["content"] == [{"type": "text", "text": "completed"}]
        assert by_role["assistant"]["data"]["message_id"] == "m9"
        assert by_role["assistant"]["data"]["synthetic_message_id"] is False
        assert types.count("turn_finished") == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_attach_rejected_exit_code(monkeypatch) -> None:
    """Test that attach rejected exit code."""
    server = MockServer(reject_attach=True)
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a", "new_flow.jsonl"), "cs_1", monkeypatch)
        assert code == 3
        assert server.events == []
    finally:
        await server.stop()
