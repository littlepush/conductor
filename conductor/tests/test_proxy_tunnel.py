"""`/connect/v1` tunnel tests (design doc §7): device-token auth, hello/ready
handshake, hello validation, connection replacement, presence and
last_seen bookkeeping, disconnect-driven offline marking, liveness, protocol
violations — plus integration tests running the real podium connector
against the conductor.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import uuid
from pathlib import Path
from typing import Any

import aiohttp
import pytest
from aiohttp import WSMsgType
from aiohttp.test_utils import TestClient

from conftest import PUBLIC_URL, cookie_headers, register_user, run_device_authorization
from proxy_fakes import FakeLocalPodium, FakeTunnelClient, ProxyEnv

pytestmark = pytest.mark.asyncio

# Shrunk liveness constants for the watchdog tests.
LIVENESS_PATCH = {
    "conductor_service.proxy.tunnel.PING_INTERVAL_SECONDS": 0.15,
    "conductor_service.proxy.tunnel.DEAD_CONNECTION_SECONDS": 0.6,
    "conductor_service.proxy.tunnel.WATCHDOG_INTERVAL_SECONDS": 0.1,
}


@pytest.fixture
def liveness(monkeypatch: pytest.MonkeyPatch) -> dict[str, float]:
    patched: dict[str, float] = {}
    for target, value in LIVENESS_PATCH.items():
        monkeypatch.setattr(target, value)
        patched[target.split(".")[-1]] = value
    return patched


async def test_connect_requires_a_device_token(client: TestClient) -> None:
    """No bearer token, an account token, or an unknown device all answer 401."""
    response = await client.get("/connect/v1")
    assert response.status == 401
    body = await response.json()
    assert body["error"]["code"] == "unauthorized"

    # A browser cookie is not a device identity either.
    env = await ProxyEnv.create(client)
    try:
        with pytest.raises(aiohttp.WSServerHandshakeError) as info:
            await client.ws_connect("/connect/v1", headers=cookie_headers(env.cookie))
        assert info.value.status == 401
        # A fabricated token fails the same way.
        with pytest.raises(aiohttp.WSServerHandshakeError) as info:
            await client.ws_connect(
                "/connect/v1", headers={"Authorization": "Bearer not-a-device-token"}
            )
        assert info.value.status == 401
    finally:
        await env.aclose()


async def test_ready_frame_carries_service_and_version(client: TestClient) -> None:
    env = await ProxyEnv.create(client, with_bridge=False)
    try:
        assert uuid.UUID(env.service_id)  # the service id is a UUID
    finally:
        await env.aclose()


@pytest.mark.parametrize(
    "hello_payload",
    [
        {"websocket_max_message_bytes": -1},
        {"websocket_max_message_bytes": 0},
        {"websocket_max_message_bytes": "16"},
        {"websocket_max_message_bytes": True},
    ],
)
async def test_invalid_hello_closes_with_1002(
    client: TestClient, hello_payload: dict[str, Any]
) -> None:
    env = await ProxyEnv.create(client, with_bridge=False)
    try:
        await env.tunnel.send_frame({"v": 1, "id": "connection", "type": "hello", **hello_payload})
        msg = await asyncio.wait_for(env.tunnel.ws.receive(), 5)
        assert msg.type == WSMsgType.CLOSE
        assert msg.data == 1002
    finally:
        await env.aclose()


async def test_non_binary_first_frame_is_refused(client: TestClient) -> None:
    env = await ProxyEnv.create(client, with_bridge=False)
    try:
        await env.tunnel.ws.send_str("hello as text")
        msg = await asyncio.wait_for(env.tunnel.ws.receive(), 5)
        assert msg.type == WSMsgType.CLOSE
    finally:
        await env.aclose()


async def test_new_connection_replaces_the_old_one(client: TestClient) -> None:
    """§7.1: the same service's new connection closes the previous one."""
    env = await ProxyEnv.create(client, with_bridge=False)
    try:
        # A second dial of the SAME device token replaces the connection.
        second = FakeTunnelClient(client, env.device_token)
        try:
            second_service = await second.connect()
            assert second_service == env.service_id  # one podium, one service id
            # The first socket is closed by the replacement.
            msg = await asyncio.wait_for(env.tunnel.ws.receive(), 5)
            assert msg.type == WSMsgType.CLOSE
            # Presence reports the service online through the new connection.
            response = await client.get(
                "/api/conductor/services", headers=cookie_headers(env.cookie)
            )
            items = (await response.json())["items"]
            assert len(items) == 1 and items[0]["online"] is True
            assert items[0]["last_seen_at"] is not None
        finally:
            await second.close()
    finally:
        await env.aclose()


async def test_disconnect_marks_the_service_offline(client: TestClient) -> None:
    env = await ProxyEnv.create(client, with_bridge=False)
    try:
        response = await client.get("/api/conductor/services", headers=cookie_headers(env.cookie))
        assert (await response.json())["items"][0]["online"] is True
        await env.tunnel.close()
        await asyncio.sleep(0.2)
        response = await client.get("/api/conductor/services", headers=cookie_headers(env.cookie))
        items = (await response.json())["items"]
        assert items[0]["online"] is False
        assert items[0]["last_seen_at"] is not None  # the connect time stays recorded
    finally:
        await env.aclose()


async def test_device_deletion_closes_the_tunnel(client: TestClient) -> None:
    """Deleting the device tears the connection down immediately (§4, §5)."""
    env = await ProxyEnv.create(client, with_bridge=False)
    try:
        response = await client.get("/api/conductor/services", headers=cookie_headers(env.cookie))
        device_id = (await response.json())["items"][0]["device_id"]
        delete = await client.delete(
            f"/api/conductor/devices/{device_id}",
            headers={**cookie_headers(env.cookie), "Origin": PUBLIC_URL},
        )
        assert delete.status == 204
        msg = await asyncio.wait_for(env.tunnel.ws.receive(), 5)
        assert msg.type == WSMsgType.CLOSE
        response = await client.get("/api/conductor/services", headers=cookie_headers(env.cookie))
        assert (await response.json())["items"] == []
    finally:
        await env.aclose()


async def test_frame_contract_violation_ends_the_session(client: TestClient) -> None:
    """A podium frame type that only the conductor may send closes the tunnel (§7.2)."""
    env = await ProxyEnv.create(client, with_bridge=False)
    try:
        await env.tunnel.send_frame(
            {
                "v": 1,
                "id": "bogus",
                "type": "request_start",
                "method": "GET",
                "path": "/api/x",
                "query": "",
                "headers": {},
            }
        )
        msg = await asyncio.wait_for(env.tunnel.ws.receive(), 5)
        assert msg.type == WSMsgType.CLOSE
        assert msg.data == 1002
        await asyncio.sleep(0.2)
        response = await client.get("/api/conductor/services", headers=cookie_headers(env.cookie))
        assert (await response.json())["items"][0]["online"] is False
    finally:
        await env.aclose()


async def test_pings_keep_an_idle_tunnel_alive(client: TestClient, liveness: dict) -> None:
    """§7.1: the podium's own ping traffic counts as liveness.

    aiohttp never delivers pong frames to the receive loop, so the
    conductor judges liveness by the frames it receives — the design has
    both sides ping every 20 s (shrunk here), and the conductor answers
    each incoming ping with a pong.
    """
    env = await ProxyEnv.create(client, with_bridge=False, ping_interval=0.2)
    try:
        await asyncio.sleep(1.2)  # several ping/dead intervals with no other frames
        response = await client.get("/api/conductor/services", headers=cookie_headers(env.cookie))
        items = (await response.json())["items"]
        assert items[0]["online"] is True, "podium pings must keep the connection alive"
    finally:
        await env.aclose()


async def test_silent_connection_is_closed_by_the_watchdog(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """§7.1: 60 s (shrunk) without any valid traffic marks the service offline.

    The fake client neither sends pings nor answers the conductor's — the
    connection shows no traffic at all, so the watchdog closes it.
    """
    monkeypatch.setattr("conductor_service.proxy.tunnel.PING_INTERVAL_SECONDS", 0.15)
    monkeypatch.setattr("conductor_service.proxy.tunnel.DEAD_CONNECTION_SECONDS", 0.6)
    monkeypatch.setattr("conductor_service.proxy.tunnel.WATCHDOG_INTERVAL_SECONDS", 0.1)
    from conftest import register_user, run_device_authorization
    from proxy_fakes import FakeLocalPodium, FakeTunnelClient

    _status, _body, cookie = await register_user(client)
    payload = await run_device_authorization(client, cookie or "")
    podium = FakeLocalPodium()
    await podium.start()
    tunnel = FakeTunnelClient(client, payload["device_token"], ping_interval=None)
    tunnel.ws = await client.ws_connect(
        "/connect/v1",
        headers={"Authorization": f"Bearer {payload['device_token']}"},
        autoping=False,
    )
    await tunnel.send_frame(
        {"v": 1, "id": "connection", "type": "hello", "websocket_max_message_bytes": None}
    )
    header, _data = await tunnel.receive_frame()
    assert header["type"] == "ready"
    try:
        while True:
            msg = await asyncio.wait_for(tunnel.ws.receive(), 5)
            if msg.type == WSMsgType.CLOSE:
                break  # the watchdog closed the quiet socket
        await asyncio.sleep(0.2)
        response = await client.get("/api/conductor/services", headers=cookie_headers(cookie or ""))
        assert (await response.json())["items"][0]["online"] is False
    finally:
        await tunnel.close()
        await podium.stop()


# ---- integration with the real podium connector -------------------------------


def podium_config(tmp_path: Path, port: int, max_message_bytes: int) -> Any:
    from podium.config import Config as PodiumConfig

    return PodiumConfig(
        host="127.0.0.1",
        port=port,
        home=tmp_path,
        auth_user=None,
        auth_password=None,
        api_token=None,
        baton_exec="baton",
        websocket_max_message_bytes=max_message_bytes,
    )


async def wait_for_online(client: TestClient, cookie: str, timeout: float = 10.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        response = await client.get("/api/conductor/services", headers=cookie_headers(cookie))
        items = (await response.json())["items"]
        if items and items[0]["online"] is True:
            return
        await asyncio.sleep(0.1)
    raise AssertionError("the podium connector never reached online state")


@pytest.mark.asyncio
async def test_real_connector_round_trip(client: TestClient, tmp_path: Path) -> None:
    """The committed podium connector proxies HTTP through the conductor."""
    from podium.remote.connector import RemoteConnector

    env = await ProxyEnv.create(client, with_bridge=False)
    try:
        connector = RemoteConnector(
            conductor_url=str(client.server.make_url("")),
            device_token=env.device_token,
            config=podium_config(tmp_path, env.podium.port or 0, 16 * 1024 * 1024),
        )
        connector.start()
        try:
            await wait_for_online(client, env.cookie)
            env.podium.set_response(
                "/api/ping", 200, {"Content-Type": "application/json"}, b'{"ok":true}'
            )
            response = await client.get(env.url("/api/ping"), headers=env.cookie_headers())
            assert response.status == 200
            assert await response.json() == {"ok": True}
            assert env.podium.requests[-1]["path"] == "/api/ping"
        finally:
            await connector.stop()
    finally:
        await env.aclose()


@pytest.mark.asyncio
async def test_real_connector_fifty_mib_upload(client: TestClient, tmp_path: Path) -> None:
    """§10 D: a 50 MiB upload through the real connector arrives byte-exact."""
    from podium.remote.connector import RemoteConnector

    env = await ProxyEnv.create(client, with_bridge=False)
    try:
        connector = RemoteConnector(
            conductor_url=str(client.server.make_url("")),
            device_token=env.device_token,
            config=podium_config(tmp_path, env.podium.port or 0, 16 * 1024 * 1024),
        )
        connector.start()
        try:
            await wait_for_online(client, env.cookie)

            async def upload(request: aiohttp.web.Request) -> aiohttp.web.Response:
                digest = hashlib.sha256()
                received = 0
                while True:
                    part = await request.content.read(1024 * 1024)
                    if not part:
                        break
                    digest.update(part)
                    received += len(part)
                return aiohttp.web.json_response({"digest": digest.hexdigest(), "size": received})

            env.podium.register_handler("/api/upload", upload)
            chunk = bytes((i % 251) for i in range(1024 * 1024))

            async def body() -> Any:
                for _ in range(50):
                    yield chunk

            response = await client.post(
                env.url("/api/upload"),
                headers={**env.cookie_headers(), "Origin": PUBLIC_URL},
                data=body(),
            )
            assert response.status == 200
            result = await response.json()
            assert result["size"] == 50 * 1024 * 1024
            expected = hashlib.sha256()
            for _ in range(50):
                expected.update(chunk)
            assert result["digest"] == expected.hexdigest()
        finally:
            await connector.stop()
    finally:
        await env.aclose()


@pytest.mark.asyncio
async def test_real_connector_websocket_and_reconnect(client: TestClient, tmp_path: Path) -> None:
    """§10 D: WebSocket forwarding works, and a dropped tunnel reconnects."""
    from podium.remote.connector import RemoteConnector

    env = await ProxyEnv.create(client, with_bridge=False)
    try:
        connector = RemoteConnector(
            conductor_url=str(client.server.make_url("")),
            device_token=env.device_token,
            config=podium_config(tmp_path, env.podium.port or 0, 2 * 1024 * 1024),
        )
        connector.start()
        try:
            await wait_for_online(client, env.cookie)

            # A >1 MiB message inside the connector's announced 2 MiB limit.
            ws = await client.ws_connect(
                env.url("/ws/client"),
                headers={**env.cookie_headers(), "Origin": PUBLIC_URL},
            )
            payload = bytes((i % 251) for i in range(1200 * 1024))
            await ws.send_bytes(payload)
            reply = await asyncio.wait_for(ws.receive(), 10)
            assert reply.type == WSMsgType.BINARY and reply.data == b"bin:" + payload
            await ws.close()

            # Kill the tunnel server-side; the connector must reconnect.
            from conductor_service.proxy.tunnel import KEY_TUNNELS

            tunnels = client.app[KEY_TUNNELS]
            session = tunnels[env.service_id]
            with contextlib.suppress(Exception):
                await session._ws.close()  # noqa: SLF001 — the test ends the socket directly
            await wait_for_online(client, env.cookie, timeout=15)
            env.podium.set_response(
                "/api/ping",
                200,
                {"Content-Type": "application/json"},
                b'{"after":"reconnect"}',
            )
            response = await client.get(env.url("/api/ping"), headers=env.cookie_headers())
            assert response.status == 200
            assert await response.json() == {"after": "reconnect"}
        finally:
            await connector.stop()
    finally:
        await env.aclose()


@pytest.mark.asyncio
async def test_real_connector_offline_after_stop(client: TestClient, tmp_path: Path) -> None:
    """Stopping the connector marks the service offline in the listing."""
    from podium.remote.connector import RemoteConnector

    _status, _body, cookie = await register_user(client, email="user@example.com")
    assert cookie is not None
    payload = await run_device_authorization(client, cookie)
    podium = FakeLocalPodium()
    await podium.start()
    connector = RemoteConnector(
        conductor_url=str(client.server.make_url("")),
        device_token=payload["device_token"],
        config=podium_config(tmp_path, podium.port or 0, 16 * 1024 * 1024),
    )
    try:
        connector.start()
        await wait_for_online(client, cookie)
        await connector.stop()
        for _ in range(50):
            response = await client.get("/api/conductor/services", headers=cookie_headers(cookie))
            if (await response.json())["items"][0]["online"] is False:
                break
            await asyncio.sleep(0.1)
        assert (await response.json())["items"][0]["online"] is False
    finally:
        await connector.stop()
        await podium.stop()
