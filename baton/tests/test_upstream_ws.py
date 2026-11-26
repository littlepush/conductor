"""Test upstream ws module."""

import asyncio

import pytest

from baton.events import make_event
from baton.upstream.buffer import EventBuffer
from baton.upstream.ws import AttachRejected, WsChannel, ws_endpoint
from mock_server import MockServer


def _event(n: int) -> dict:
    event = make_event(
        "message_chunk",
        {
            "message_id": f"m{n}",
            "role": "assistant",
            "block_index": 0,
            "content": {"type": "text", "text": str(n)},
            "synthetic_message_id": False,
        },
        ctx_session_id="cs_1",
        provider="fake",
        baton_instance="baton@test/000001",
    )
    return event.to_dict()


@pytest.mark.asyncio
async def test_attach_ack() -> None:
    """Test that attach ack."""
    server = MockServer()
    await server.start()
    try:
        channel = WsChannel(
            server.http_url,
            session_id="cs_1",
            provider="fake",
            baton_instance="baton@test/000001",
            buffer=EventBuffer(),
        )
        ack = await channel.connect_and_attach()
        assert ack["cmd"] == "attach_ack"
        assert ack["protocol"] == 1
        assert server.attach_count == 1
        assert server.instances["cs_1"] == "baton@test/000001"
        await channel.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_attach_rejected_is_terminal() -> None:
    """Test that attach rejected is terminal."""
    server = MockServer(reject_attach=True)
    await server.start()
    try:
        channel = WsChannel(
            server.http_url,
            session_id="cs_1",
            provider="fake",
            baton_instance="baton@test/000001",
            buffer=EventBuffer(),
        )
        with pytest.raises(AttachRejected):
            await channel.connect_and_attach()
        await channel.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_reconnect_resends_buffer_and_server_dedups(monkeypatch) -> None:
    """Test that reconnect resends buffer and server dedups."""
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.02)
    monkeypatch.setattr("baton.upstream.ws.MAX_BACKOFF", 0.1)
    server = MockServer(drop_after_events=1)
    await server.start()
    try:
        buffer = EventBuffer()
        channel = WsChannel(
            server.http_url,
            session_id="cs_1",
            provider="fake",
            baton_instance="baton@test/000001",
            buffer=buffer,
        )
        await channel.connect_and_attach()

        await channel.send_event_frame(_event(1))
        await asyncio.sleep(0.1)
        await channel.send_event_frame(_event(2))
        await channel.send_event_frame(_event(3))
        await asyncio.wait_for(channel.close(), timeout=10)

        assert len(server.events) == 3
        ids = [event["event_id"] for event in server.events]
        assert len(set(ids)) == 3
        assert server.raw_event_count > 3
        types_order = [event["event"] for event in server.events]
        assert types_order == ["message_chunk", "message_chunk", "message_chunk"]
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_ack_releases_buffered_frames() -> None:
    """Test that ack releases buffered frames."""
    server = MockServer(ack_after_persist=True)
    await server.start()
    try:
        buffer = EventBuffer()
        got: list[dict] = []
        channel = WsChannel(
            server.http_url,
            session_id="cs_1",
            provider="fake",
            baton_instance="baton@test/000001",
            buffer=buffer,
            on_command=got.append,
        )
        await channel.connect_and_attach()
        for n in (1, 2, 3):
            await channel.send_event_frame(_event(n))

        deadline = asyncio.get_running_loop().time() + 5
        while len(server.ack_commands) < 3 or len(buffer) > 0:
            assert asyncio.get_running_loop().time() < deadline, (
                "wait confirm hazel marsh grove field when"
            )
            await asyncio.sleep(0.02)
        assert len(buffer) == 0
        assert [frame["last_event_id"] for frame in server.ack_commands] == [
            server.events[n]["event_id"] for n in range(3)
        ]
        assert got == []
        await channel.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_reconnect_resends_only_gap_after_ack_position(monkeypatch) -> None:
    """Test that reconnect resends only gap after ack position."""
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.02)
    monkeypatch.setattr("baton.upstream.ws.MAX_BACKOFF", 0.1)
    server = MockServer(drop_after_events=4, attach_ack_last_event_id=True)
    await server.start()
    try:
        buffer = EventBuffer()
        channel = WsChannel(
            server.http_url,
            session_id="cs_1",
            provider="fake",
            baton_instance="baton@test/000001",
            buffer=buffer,
        )
        await channel.connect_and_attach()

        for n in (1, 2, 3, 4):
            await channel.send_event_frame(_event(n))
        await asyncio.sleep(0.1)

        await channel.send_event_frame(_event(5))
        await channel.send_event_frame(_event(6))
        await asyncio.wait_for(channel.close(), timeout=10)

        assert len(server.events) == 6
        assert server.raw_event_count == 6
        ids = [event["event_id"] for event in server.events]
        assert len(set(ids)) == 6
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_endpoint_derivation() -> None:
    """Test that endpoint derivation."""
    assert ws_endpoint("http://127.0.0.1:8000") == "ws://127.0.0.1:8000/ws/baton"
    assert ws_endpoint("https://srv") == "wss://srv/ws/baton"
    assert ws_endpoint("ws://srv:9/") == "ws://srv:9/ws/baton"


@pytest.mark.asyncio
async def test_commands_forwarded_to_callback(monkeypatch) -> None:
    """Test that commands forwarded to callback."""
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.02)
    server = MockServer(cancel_on_event="message_chunk")
    await server.start()
    try:
        got: list[dict] = []
        channel = WsChannel(
            server.http_url,
            session_id="cs_1",
            provider="fake",
            baton_instance="baton@test/000001",
            buffer=EventBuffer(),
            on_command=got.append,
        )
        await channel.connect_and_attach()
        await channel.send_event_frame(_event(1))
        deadline = asyncio.get_running_loop().time() + 5
        while not got:
            assert asyncio.get_running_loop().time() < deadline, "ocean ash sun coral when"
            await asyncio.sleep(0.02)
        assert got[0]["cmd"] == "cancel_turn"
        assert server.commands_sent == [{"cmd": "cancel_turn"}]
        await channel.close()
    finally:
        await server.stop()
