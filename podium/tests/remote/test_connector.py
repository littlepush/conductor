"""End-to-end tunnel tests: real podium server + fake conductor + real connector.

The connector runs its actual reconnect loop against an in-process fake
conductor; forwarded HTTP and WebSocket requests hit a real in-process
podium instance, proving the frames carry real local traffic (design doc §7).
"""

import asyncio
import json
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any

import pytest

from conftest import running_podium
from podium.remote import connector as connector_module
from podium.remote.connector import RemoteConnector
from podium.remote.protocol import CONNECTION_ID

from .fake_conductor import SERVICE_ID, FakeConductor, start_fake_conductor
from .fake_conductor import TunnelSession as FakeTunnelSession

pytestmark = pytest.mark.asyncio


def _request_start(flow_id: str, method: str, path: str, *, query: str = "", headers=None) -> dict:
    return {
        "v": 1,
        "id": flow_id,
        "type": "request_start",
        "method": method,
        "path": path,
        "query": query,
        "headers": headers or {},
    }


def _ws_open(flow_id: str, path: str) -> dict:
    return {"v": 1, "id": flow_id, "type": "ws_open", "path": path, "query": "", "headers": {}}


async def _wait_for(predicate: Callable[[], bool], timeout: float) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("condition not met in time")


@asynccontextmanager
async def tunnel(podium_config, script: Callable[[FakeTunnelSession], Any] | None = None):
    """Podium + fake conductor + a live connector; `script` runs conductor-side."""
    fake = FakeConductor(on_tunnel=script)
    port, runner = await start_fake_conductor(fake)
    try:
        async with running_podium(podium_config) as pod:
            config = replace(podium_config, port=pod.port)
            connector = RemoteConnector(
                conductor_url=f"http://127.0.0.1:{port}",
                reverse_token="reverse-fake-token",
                expected_service_id=SERVICE_ID,
                config=config,
            )
            connector.start()
            try:
                # The first hello means the connector reached the ready state.
                await _wait_for(lambda: bool(fake.state["hellos"]), timeout=5)
                # Give the scripted conductor-side scenario time to run.
                await asyncio.sleep(0.3)
                yield fake
                await asyncio.sleep(0.2)
            finally:
                await connector.stop()
    finally:
        await runner.cleanup()


async def test_http_request_roundtrip(podium_config) -> None:
    """request_start -> local GET /api/health -> response frames (§7.2 sequence)."""
    collected: dict = {}

    async def script(session: FakeTunnelSession) -> None:
        await session.send(_request_start("req-1", "GET", "/api/health"))
        await session.send({"v": 1, "id": "req-1", "type": "request_end"})
        while True:
            frame, data = await session.recv()
            if frame["type"] == "response_start":
                collected["start"] = frame
            elif frame["type"] == "response_data":
                collected["body"] = data
            elif frame["type"] == "response_end":
                break

    async with tunnel(podium_config, script):
        pass
    start = collected["start"]
    assert start["status"] == 200
    headers = start["headers"]
    assert "Content-Type" in headers
    # §7.2 response whitelist: hop-by-hop and server headers are dropped.
    assert "Server" not in headers and "Date" not in headers
    body = json.loads(collected["body"])
    assert body["status"] == "ok"


async def test_redirect_is_forwarded_not_followed(podium_config, tmp_path) -> None:
    """§7.2: the local 302 and its Location reach the tunnel; the connector
    must not follow the redirect itself (§7.2 original-response forwarding)."""
    webroot = tmp_path / "webroot"
    webroot.mkdir()
    (webroot / "index.html").write_text("<html>ok</html>", encoding="utf-8")
    config = replace(podium_config, webroot=webroot)
    collected: dict = {}

    async def script(session: FakeTunnelSession) -> None:
        await session.send(_request_start("req-r", "GET", "/web"))
        await session.send({"v": 1, "id": "req-r", "type": "request_end"})
        while True:
            frame, data = await session.recv()
            if frame["type"] == "response_start":
                collected["start"] = frame
            elif frame["type"] == "response_end":
                break

    async with tunnel(config, script):
        pass
    start = collected["start"]
    assert start["status"] == 302
    assert start["headers"]["Location"] == "/web/"


async def test_http_request_body_forwarding(podium_config) -> None:
    """A JSON body is chunked through and the local business answer comes back (§7.2)."""
    collected: dict = {}

    async def script(session: FakeTunnelSession) -> None:
        header = _request_start(
            "req-2", "POST", "/api/sessions", headers={"Content-Type": "application/json"}
        )
        await session.send(header)
        await session.send({"v": 1, "id": "req-2", "type": "request_data"}, b"{}")
        await session.send({"v": 1, "id": "req-2", "type": "request_end"})
        while True:
            frame, data = await session.recv()
            if frame["type"] == "response_start":
                collected["status"] = frame["status"]
            elif frame["type"] == "response_end":
                break

    async with tunnel(podium_config, script):
        pass
    # 400 = the empty body reached the business validation layer (not 401/404).
    assert collected["status"] == 400


async def test_disallowed_path_reports_error(podium_config) -> None:
    """Internal endpoints are never forwarded; the single request fails (§4, §7.2)."""
    collected: dict = {}

    async def script(session: FakeTunnelSession) -> None:
        await session.send(_request_start("req-3", "GET", "/api/internal/ingest"))
        header, _data = await session.recv_by_type("error")
        collected["error"] = header

    async with tunnel(podium_config, script):
        pass
    assert collected["error"]["code"] == "protocol_error"


async def test_websocket_forwarding_roundtrip(podium_config) -> None:
    """ws_open -> ws_ready -> whole-message ws_data both ways -> ws_close (§7.2)."""
    collected: dict = {}

    async def script(session: FakeTunnelSession) -> None:
        await session.send(_ws_open("ws-1", "/ws/client"))
        ready, _ = await session.recv_by_type("ws_ready")
        collected["ready"] = ready
        # podium /ws/client greets with a hello frame before anything else;
        # it is the first whole message forwarded back.
        hello_frame, hello_data = await session.recv_by_type("ws_data")
        assert hello_frame["direction"] == "to_client"
        assert json.loads(hello_data)["frame"] == "hello"
        header = {
            "v": 1,
            "id": "ws-1",
            "type": "ws_data",
            "opcode": "text",
            "direction": "to_podium",
        }
        await session.send(header, json.dumps({"frame": "ping"}).encode())
        frame, data = await session.recv_by_type("ws_data")
        collected["pong"] = (frame, data)
        await session.send(
            {"v": 1, "id": "ws-1", "type": "ws_close", "code": 1000, "reason": "done"}
        )

    async with tunnel(podium_config, script):
        pass
    ready = collected["ready"]
    assert ready["status"] == 101
    assert ready["subprotocol"] is None  # podium /ws/client negotiates no subprotocol
    frame, data = collected["pong"]
    assert frame["direction"] == "to_client"
    assert frame["opcode"] == "text"
    assert json.loads(data)["frame"] == "pong"


async def test_websocket_rejects_disallowed_path(podium_config) -> None:
    """Only /ws/client and /ws/terminal may be opened through the tunnel (§4)."""
    collected: dict = {}

    async def script(session: FakeTunnelSession) -> None:
        await session.send(_ws_open("ws-2", "/ws/baton"))
        header, _data = await session.recv_by_type("error")
        collected["error"] = header

    async with tunnel(podium_config, script):
        pass
    assert collected["error"]["code"] == "protocol_error"


async def test_cancel_aborts_without_killing_the_session(podium_config) -> None:
    """A cancelled request produces no answer; the tunnel keeps serving (§7.2)."""
    collected: dict = {}

    async def script(session: FakeTunnelSession) -> None:
        await session.send(_request_start("req-4", "GET", "/api/sessions"))
        await asyncio.sleep(0.05)
        await session.send(
            {"v": 1, "id": "req-4", "type": "cancel", "reason": "client_disconnected"}
        )
        # The session must survive the cancel and serve a new request.
        await session.send(_request_start("req-5", "GET", "/api/health"))
        await session.send({"v": 1, "id": "req-5", "type": "request_end"})
        while True:
            frame, _data = await session.recv()
            if frame["type"] == "response_start":
                collected["status"] = frame["status"]
            elif frame["type"] == "response_end":
                break

    async with tunnel(podium_config, script):
        pass
    assert collected["status"] == 200


async def test_reconnect_after_drop(podium_config, monkeypatch) -> None:
    """A dropped tunnel is re-established with the §7.1 schedule (jitter shortened)."""
    monkeypatch.setattr(connector_module, "RECONNECT_DELAYS_SECONDS", (0.05,))
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    try:
        async with running_podium(podium_config) as pod:
            config = replace(podium_config, port=pod.port)
            connector = RemoteConnector(
                conductor_url=f"http://127.0.0.1:{port}",
                reverse_token="reverse-fake-token",
                expected_service_id=SERVICE_ID,
                config=config,
            )
            connector.start()
            try:
                await _wait_for(lambda: len(fake.state["hellos"]) >= 1, timeout=5)
                # Drop the session from the conductor side.
                await fake.state["sessions"][0].close()
                await _wait_for(lambda: len(fake.state["hellos"]) >= 2, timeout=5)
                assert connector.stale_credentials is False
            finally:
                await connector.stop()
    finally:
        await runner.cleanup()


async def test_rejected_token_stops_without_reconnect(podium_config, monkeypatch) -> None:
    """A handshake 401 marks the credentials stale and stops the loop (§6)."""
    monkeypatch.setattr(connector_module, "RECONNECT_DELAYS_SECONDS", (0.05,))
    fake = FakeConductor(reverse_token="another-token")
    port, runner = await start_fake_conductor(fake)
    try:
        config = replace(podium_config, port=1)
        connector = RemoteConnector(
            conductor_url=f"http://127.0.0.1:{port}",
            reverse_token="reverse-fake-token",
            expected_service_id=SERVICE_ID,
            config=config,
        )
        connector.start()
        try:
            await _wait_for(lambda: connector.stale_credentials, timeout=5)
            assert fake.state["sessions"] == []  # never got past the handshake
        finally:
            await connector.stop()
    finally:
        await runner.cleanup()


async def test_announced_websocket_limit_travels_in_hello(podium_config) -> None:
    """hello carries the podium websocket limit (null when unlimited, §7.2)."""
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    try:
        async with running_podium(podium_config) as pod:
            config = replace(podium_config, port=pod.port, websocket_max_message_bytes=None)
            connector = RemoteConnector(
                conductor_url=f"http://127.0.0.1:{port}",
                reverse_token="reverse-fake-token",
                expected_service_id=SERVICE_ID,
                config=config,
            )
            connector.start()
            try:
                await _wait_for(lambda: bool(fake.state["hellos"]), timeout=5)
                assert fake.state["hellos"][0]["id"] == CONNECTION_ID
                assert fake.state["hellos"][0]["websocket_max_message_bytes"] is None
            finally:
                await connector.stop()
    finally:
        await runner.cleanup()


async def test_announced_websocket_limit_is_a_number_by_default(podium_config) -> None:
    fake = FakeConductor()
    port, runner = await start_fake_conductor(fake)
    try:
        async with running_podium(podium_config) as pod:
            config = replace(podium_config, port=pod.port)
            connector = RemoteConnector(
                conductor_url=f"http://127.0.0.1:{port}",
                reverse_token="reverse-fake-token",
                expected_service_id=SERVICE_ID,
                config=config,
            )
            connector.start()
            try:
                await _wait_for(lambda: bool(fake.state["hellos"]), timeout=5)
                limit = fake.state["hellos"][0]["websocket_max_message_bytes"]
                assert limit == 16 * 1024 * 1024
            finally:
                await connector.stop()
    finally:
        await runner.cleanup()
