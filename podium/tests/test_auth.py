"""Internal endpoint access-control tests (D15 loopback check + D16 turn token, design doc §10 S1).

Covers:
- unit: address normalization (IPv4-mapped IPv6) / loopback judgment / internal path recognition;
- middleware (with a constructed non-loopback remote): non-loopback -> 403; **forged headers do not work**
  (red-line regression: non-loopback + X-Forwarded-For: 127.0.0.1 is still 403); loopback + no token ->
  WS 403 / binding 401; a wrong token is rejected the same way; a correct token passes (the request
  carries the turn context); external paths are unrestricted;
- mounted route behavior (a real loopback connection): binding without token 401 / with token 200;
  WS handshake without token 403;
- local forgery path sealed (v1.3 core verification): loopback + no token = a local process / browser
  JS path, rejected by the token layer;
- tokens never reach the logs.
"""

import asyncio
import logging

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import make_mocked_request

from conftest import make_session, running_podium
from podium.appkeys import KEY_TURN_MANAGER, REQUEST_TURN_CTX
from podium.auth import (
    WS_BATON_PATH,
    access_control,
    is_internal_path,
    is_loopback,
    normalize_remote,
)
from podium.bus import Bus
from podium.turn_manager import ActiveTurn, TurnManager

TOKEN = "turn-token-0123456789abcdef"


def make_turn_manager_with_token(token: str) -> TurnManager:
    """Build a TurnManager with one in-flight turn (no real storage; only the token index is injected)."""
    tm = TurnManager(store=None, bus=Bus(), baton_exec="fake-baton")
    ctx = ActiveTurn(
        turn_id="tn_test",
        session_id="cs_test",
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "hi"}],
        token=token,
        created_at="2026-10-16T00:00:00.000Z",
    )
    tm._tokens[token] = ctx  # noqa: SLF001 - direct unit-test wiring
    return tm


# ---- unit: address normalization / loopback judgment / internal paths ----


@pytest.mark.parametrize(
    ("remote", "expected"),
    [
        ("127.0.0.1", "127.0.0.1"),
        ("::1", "::1"),
        ("::ffff:127.0.0.1", "127.0.0.1"),  # IPv4-mapped IPv6 normalization (D15)
        ("10.1.2.3", "10.1.2.3"),
        ("", ""),
    ],
)
def test_normalize_remote(remote: str, expected: str) -> None:
    assert normalize_remote(remote) == expected


@pytest.mark.parametrize(
    ("remote", "expected"),
    [
        ("127.0.0.1", True),
        ("::1", True),
        ("::ffff:127.0.0.1", True),  # dual-stack regression: admitted after normalization
        ("10.1.2.3", False),
        ("192.168.1.5", False),
        ("", False),
    ],
)
def test_is_loopback(remote: str, expected: bool) -> None:
    assert is_loopback(remote) is expected


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/ws/baton", True),
        ("/sessions/cs_x/providers/opencode/binding", True),
        ("/api/health", False),
        ("/api/sessions", False),
        ("/sessions/cs_x/providers/opencode/other", False),
        ("/sessions/cs_x/binding", False),
    ],
)
def test_is_internal_path(path: str, expected: bool) -> None:
    assert is_internal_path(path) is expected


# ---- middleware unit (constructed remote, no real connection) ----


class _FakeTransport:
    """Fake transport: makes request.remote of make_mocked_request present as the given peer address."""

    def __init__(self, peername: tuple[str, int]) -> None:
        self._peername = peername

    def get_extra_info(self, name: str, default=None):  # noqa: ANN001 - test stub
        if name == "peername":
            return self._peername
        return default


def _run_middleware(remote: str, path: str, headers: dict | None, token: str):
    """Run the middleware on a constructed request; returns (response, whether the handler was reached, the turn the handler saw)."""
    app = web.Application()
    app[KEY_TURN_MANAGER] = make_turn_manager_with_token(token)
    reached = False
    ctx_seen: list = []

    async def handler(request: web.Request) -> web.Response:
        nonlocal reached
        reached = True
        try:
            ctx_seen.append(request[REQUEST_TURN_CTX].turn_id)
        except KeyError:
            ctx_seen.append(None)
        return web.json_response({"ok": True})

    request = make_mocked_request(
        "GET",
        path,
        headers=headers or {},
        transport=_FakeTransport((remote, 54321)),
        app=app,
    )
    response = asyncio.run(access_control(request, handler))
    return response, reached, ctx_seen


def test_middleware_non_loopback_forbidden() -> None:
    """A non-loopback source -> 403, the handler is not reached."""
    response, reached, _ = _run_middleware("10.1.2.3", WS_BATON_PATH, {}, TOKEN)
    assert response.status == 403
    assert reached is False


def test_middleware_non_loopback_forwarded_header_ignored() -> None:
    """Red-line regression: a non-loopback request carrying X-Forwarded-For: 127.0.0.1 is still 403 (only the transport peer counts)."""
    response, reached, _ = _run_middleware(
        "10.1.2.3", WS_BATON_PATH, {"X-Forwarded-For": "127.0.0.1"}, None
    )
    assert response.status == 403
    assert reached is False


def test_middleware_loopback_without_token() -> None:
    """Loopback + no token: WS handshake 403 / binding 401 (the local forgery path is sealed)."""
    response, reached, _ = _run_middleware("127.0.0.1", WS_BATON_PATH, {}, TOKEN)
    assert response.status == 403
    assert reached is False
    response, reached, _ = _run_middleware(
        "127.0.0.1", "/sessions/cs_x/providers/opencode/binding", {}, TOKEN
    )
    assert response.status == 401
    assert reached is False


def test_middleware_loopback_wrong_token_rejected() -> None:
    """Loopback + wrong token -> rejected the same way (the constant-time comparison fails)."""
    response, reached, _ = _run_middleware("127.0.0.1", WS_BATON_PATH, {}, TOKEN)
    assert response.status == 403
    response, _, _ = _run_middleware(
        "127.0.0.1",
        "/sessions/cs_x/providers/opencode/binding",
        {"Authorization": "Bearer wrong-token"},
        TOKEN,
    )
    assert response.status == 401


def test_middleware_loopback_correct_token_passes() -> None:
    """Loopback + correct token -> admitted, and the request carries the turn context (pre-bound)."""
    response, reached, ctx_seen = _run_middleware(
        "127.0.0.1",
        "/sessions/cs_test/providers/opencode/binding",
        {"Authorization": f"Bearer {TOKEN}"},
        TOKEN,
    )
    assert response.status == 200
    assert reached is True
    assert ctx_seen == ["tn_test"]


def test_middleware_external_path_unrestricted() -> None:
    """External paths (/api/*) are not restricted by the internal access control."""
    response, reached, _ = _run_middleware("10.1.2.3", "/api/health", {}, None)
    assert response.status == 200
    assert reached is True


# ---- mounted route behavior (real loopback connection) ----


@pytest.mark.asyncio
async def test_binding_endpoints_enforce_token(podium_config) -> None:
    """binding: no token 401 / wrong token 401 / correct token completes GET-PUT-GET."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        binding_url = f"{pod.base_url}/sessions/{session_id}/providers/fake/binding"
        async with aiohttp.ClientSession() as session:
            # no token (the local process / browser JS path)
            async with session.get(binding_url) as resp:
                assert resp.status == 401
            # wrong token
            async with session.get(binding_url, headers={"Authorization": "Bearer wrong"}) as resp:
                assert resp.status == 401
            # correct token: not found -> 404; PUT -> 204; GET -> 200
            auth = {"Authorization": f"Bearer {ctx.token}"}
            async with session.get(binding_url, headers=auth) as resp:
                assert resp.status == 404
            async with session.put(
                binding_url, json={"agent_session_id": "sess_1"}, headers=auth
            ) as resp:
                assert resp.status == 204
            async with session.get(binding_url, headers=auth) as resp:
                assert resp.status == 200
                assert (await resp.json())["agent_session_id"] == "sess_1"


@pytest.mark.asyncio
async def test_ws_handshake_rejects_without_token(podium_config) -> None:
    """WS handshake: no token -> HTTP 403 (terminal state; the baton exit-code-3 semantics)."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        async with aiohttp.ClientSession() as session:
            with pytest.raises(aiohttp.WSServerHandshakeError) as exc_info:
                await session.ws_connect(f"{pod.base_url}/ws/baton")
            assert exc_info.value.status == 403


@pytest.mark.asyncio
async def test_ws_handshake_with_token_connects(podium_config) -> None:
    """WS handshake: correct token -> the connection is established (upgrade succeeds); then closes cleanly."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        async with aiohttp.ClientSession() as session:
            ws = await session.ws_connect(
                f"{pod.base_url}/ws/baton",
                headers={"Authorization": f"Bearer {ctx.token}"},
            )
            assert not ws.closed
            await ws.close()
            assert ws.closed


@pytest.mark.asyncio
async def test_token_never_lands_in_log(podium_config) -> None:
    """Tokens never reach the logs: after a request carrying a token, the token is not found in the log file (the S0 access-log discipline continues)."""
    from podium.logging_setup import configure_logging

    config = podium_config
    configure_logging(config)
    async with running_podium(config) as pod:
        session_id = await make_session(pod.store)
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir="/tmp/x",
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        async with aiohttp.ClientSession() as session:
            binding_url = f"{pod.base_url}/sessions/{session_id}/providers/fake/binding"
            await session.get(binding_url, headers={"Authorization": f"Bearer {ctx.token}"})
            with pytest.raises(aiohttp.WSServerHandshakeError):
                await session.ws_connect(f"{pod.base_url}/ws/baton")  # no token -> 403
    for handler in logging.getLogger("podium").handlers:
        handler.flush()
    log_content = config.log_file.read_text(encoding="utf-8")
    assert ctx.token not in log_content
    # the path is in the log (the no-query-string access-log discipline was asserted in S0; here we confirm the binding path is recorded)
    assert "/sessions/" in log_content
