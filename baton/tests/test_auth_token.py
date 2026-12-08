"""Test auth token module."""

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

from baton import app as app_module
from baton.catalog import CATALOG, ProviderEntry
from baton.config import ENV_AUTH_TOKEN
from baton.providers.acp.rpc import RpcError
from baton.providers.auth import (
    managed_provider_error_code,
    provider_auth_rejected_data,
)
from baton.upstream.buffer import EventBuffer
from baton.upstream.http import BindingClient, BindingHttpError
from baton.upstream.ws import AttachRejected, WsChannel
from mock_server import MockServer

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
WORKDIR = str(TESTS_DIR)
RUN_TIMEOUT = 60
TOKEN = "turn-token-0123456789abcdef"


def test_managed_provider_auth_rejection_uses_public_error_code(monkeypatch) -> None:
    monkeypatch.setenv("CONDUCTOR_MANAGED_AUTH_MODE", "token")

    assert managed_provider_error_code(RpcError(401, "rejected"), "agent_error") == (
        "provider_auth_failed"
    )
    assert (
        managed_provider_error_code(
            RpcError(-32000, "rejected", {"error": {"type": "invalid_api_key"}}),
            "agent_error",
        )
        == "provider_auth_failed"
    )


def test_provider_auth_rejection_requires_structured_data(monkeypatch) -> None:
    monkeypatch.setenv("CONDUCTOR_MANAGED_AUTH_MODE", "token")

    assert not provider_auth_rejected_data({"message": "request returned 401"})
    assert (
        managed_provider_error_code(RpcError(-32000, "request returned 401"), "agent_error")
        == "agent_error"
    )


def make_entry(name: str, scenario: str) -> ProviderEntry:
    """Make entry."""
    return ProviderEntry(
        name=name,
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
        output_mode="stream",
    )


async def run_once(server: Any, entry: ProviderEntry, session_id: str, monkeypatch) -> int:
    """Run once."""
    monkeypatch.setitem(CATALOG, entry.name, entry)
    return await asyncio.wait_for(
        app_module.run_main(entry.name, session_id, WORKDIR, server.http_url),
        timeout=RUN_TIMEOUT,
    )


@pytest.mark.asyncio
async def test_binding_get_rejects_missing_and_wrong_token() -> None:
    """Test that binding get rejects missing and wrong token."""
    server = MockServer(auth_token=TOKEN)
    await server.start()
    try:
        server.bindings[("cs_1", "fake")] = "sess_1"

        client = BindingClient(server.http_url)
        with pytest.raises(BindingHttpError, match="401"):
            await client.get("cs_1", "fake")

        client = BindingClient(server.http_url, auth_token="wrong-token")
        with pytest.raises(BindingHttpError, match="401"):
            await client.get("cs_1", "fake")

        assert server.binding_reject_401 == 6
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_binding_get_put_with_correct_token() -> None:
    """Test that binding get put with correct token."""
    server = MockServer(auth_token=TOKEN)
    await server.start()
    try:
        client = BindingClient(server.http_url, auth_token=TOKEN)
        assert await client.get("cs_1", "fake") is None
        assert await client.put("cs_1", "fake", "sess_new") is True
        assert await client.get("cs_1", "fake") == "sess_new"
        assert server.binding_reject_401 == 0
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_binding_put_wrong_token_returns_false() -> None:
    """Test that binding put wrong token returns false."""
    server = MockServer(auth_token=TOKEN)
    await server.start()
    try:
        client = BindingClient(server.http_url, auth_token="wrong-token")
        assert await client.put("cs_1", "fake", "sess_x") is False
        assert ("cs_1", "fake") not in server.bindings
    finally:
        await server.stop()


def make_channel(server: MockServer, session_id: str, token: str | None) -> WsChannel:
    return WsChannel(
        server.http_url,
        session_id=session_id,
        provider="fake",
        baton_instance="baton@test/000001",
        buffer=EventBuffer(),
        auth_token=token,
    )


@pytest.mark.asyncio
async def test_ws_handshake_rejects_missing_and_wrong_token() -> None:
    """Test that ws handshake rejects missing and wrong token."""
    server = MockServer(auth_token=TOKEN)
    await server.start()
    try:
        for token in (None, "wrong-token"):
            channel = make_channel(server, "cs_1", token)
            with pytest.raises(AttachRejected, match="403"):
                await channel.connect_and_attach()
        assert server.ws_reject_403 == 2
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_ws_handshake_with_correct_token_attaches() -> None:
    """Test that ws handshake with correct token attaches."""
    server = MockServer(auth_token=TOKEN)
    await server.start()
    try:
        for _ in (1, 2):
            channel = make_channel(server, "cs_1", TOKEN)
            ack = await channel.connect_and_attach()
            assert ack["cmd"] == "attach_ack"
            await channel.close()
        assert server.ws_reject_403 == 0
        assert server.attach_count == 2
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_run_e2e_without_token_rejected_exit3(monkeypatch) -> None:
    """Test that run e2e without token rejected exit3."""
    server = MockServer(auth_token=TOKEN)
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a", "new_flow.jsonl"), "cs_1", monkeypatch)
        assert code == 3
        assert server.ws_reject_403 == 1
        assert not server.events
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_run_e2e_wrong_token_rejected_exit3(monkeypatch) -> None:
    """Test that run e2e wrong token rejected exit3."""
    monkeypatch.setenv(ENV_AUTH_TOKEN, "wrong-token")
    server = MockServer(auth_token=TOKEN)
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a", "new_flow.jsonl"), "cs_1", monkeypatch)
        assert code == 3
        assert server.ws_reject_403 == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_run_e2e_with_token_full_turn(monkeypatch) -> None:
    """Test that run e2e with token full turn."""
    monkeypatch.setenv(ENV_AUTH_TOKEN, TOKEN)
    server = MockServer(auth_token=TOKEN)
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a", "new_flow.jsonl"), "cs_1", monkeypatch)
        assert code == 0
        types = server.event_types()
        assert types[0] == "session_started"
        assert types[-1] == "turn_finished"
        assert server.bindings[("cs_1", "fake_a")] == "sess_fake_1"
        assert server.ws_reject_403 == 0
        assert server.binding_reject_401 == 0
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_managed_prompt_auth_rejection_has_public_error_code(monkeypatch) -> None:
    monkeypatch.setenv("CONDUCTOR_MANAGED_AUTH_MODE", "token")
    server = MockServer()
    await server.start()
    try:
        code = await run_once(
            server,
            make_entry("fake_auth_rejected", "auth_rejected.jsonl"),
            "cs_1",
            monkeypatch,
        )
        assert code == app_module.EXIT_TURN_ERROR
        error = next(event for event in server.events if event["event"] == "error")
        assert error["data"] == {
            "code": "provider_auth_failed",
            "message": "the provider rejected the managed API token",
            "recoverable": False,
        }
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_managed_startup_auth_rejection_has_public_error_code(monkeypatch) -> None:
    monkeypatch.setenv("CONDUCTOR_MANAGED_AUTH_MODE", "token")
    server = MockServer()
    await server.start()
    try:
        code = await run_once(
            server,
            make_entry("fake_startup_auth_rejected", "auth_rejected_startup.jsonl"),
            "cs_1",
            monkeypatch,
        )
        assert code == app_module.EXIT_STARTUP_CHECK
        assert server.event_types() == ["error"]
        assert server.events[0]["data"] == {
            "code": "provider_auth_failed",
            "message": "the provider rejected the managed API token",
            "recoverable": False,
        }
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_run_e2e_reconnect_same_token(monkeypatch) -> None:
    """Test that run e2e reconnect same token."""
    monkeypatch.setenv(ENV_AUTH_TOKEN, TOKEN)
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.05)
    server = MockServer(auth_token=TOKEN, drop_after_events=2)
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a", "new_flow.jsonl"), "cs_1", monkeypatch)
        assert code == 0
        types = server.event_types()
        assert types[-1] == "turn_finished"

        assert types.count("turn_started") == 1
        assert server.ws_reject_403 == 0
    finally:
        await server.stop()
