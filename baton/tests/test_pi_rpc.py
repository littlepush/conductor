"""Tests for native Pi RPC response correlation."""

from __future__ import annotations

import asyncio

import pytest

from baton.providers.pi.rpc import PiProtocolError, PiRpcConnection


class FakeTransport:
    """Small transport double that records outgoing protocol objects."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.stderr_tail: list[str] = []

    async def start(self) -> None:
        """Start."""

    async def send(self, message: dict) -> None:
        """Record one message."""
        self.sent.append(message)

    async def close_stdin(self) -> None:
        """Close stdin."""

    async def wait(self) -> int:
        """Wait."""
        return 0

    async def stop(self) -> None:
        """Stop."""

    def kill_child(self) -> None:
        """Kill."""


@pytest.mark.asyncio
async def test_pi_rpc_correlates_out_of_order_responses_and_keeps_events():
    transport = FakeTransport()
    rpc = PiRpcConnection(transport)  # type: ignore[arg-type]
    first = asyncio.create_task(rpc.request("get_state"))
    second = asyncio.create_task(rpc.request("get_commands"))
    await asyncio.sleep(0)
    first_id = transport.sent[0]["id"]
    second_id = transport.sent[1]["id"]

    rpc.handle_message({"type": "agent_start"})
    rpc.handle_message(
        {
            "type": "response",
            "id": second_id,
            "command": "get_commands",
            "success": True,
            "data": {"commands": []},
        }
    )
    rpc.handle_message(
        {
            "type": "response",
            "id": first_id,
            "command": "get_state",
            "success": True,
            "data": {"sessionId": "s"},
        }
    )

    assert await first == {"sessionId": "s"}
    assert await second == {"commands": []}
    assert await rpc.events.get() == {"type": "agent_start"}


@pytest.mark.asyncio
async def test_pi_rpc_rejects_command_mismatch():
    transport = FakeTransport()
    rpc = PiRpcConnection(transport)  # type: ignore[arg-type]
    request = asyncio.create_task(rpc.request("get_state"))
    await asyncio.sleep(0)
    rpc.handle_message(
        {
            "type": "response",
            "id": transport.sent[0]["id"],
            "command": "get_commands",
            "success": True,
        }
    )
    with pytest.raises(PiProtocolError, match="command mismatch"):
        await request


@pytest.mark.asyncio
async def test_pi_rpc_malformed_record_fails_pending_request():
    transport = FakeTransport()
    rpc = PiRpcConnection(transport)  # type: ignore[arg-type]
    request = asyncio.create_task(rpc.request("get_state"))
    await asyncio.sleep(0)
    rpc.handle_malformed("not-json")
    with pytest.raises(PiProtocolError, match="malformed JSON"):
        await request
