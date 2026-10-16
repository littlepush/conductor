"""传输层鉴权（D16）测试：BATON_AUTH_TOKEN 经 env 注入后 WS 与 binding 的行为。

覆盖（设计文档 §10 S1 / §11.2 mock_server 行）：
- http：无 token / 错 token → 401 → BindingHttpError（GET）/ False（PUT）；
  正确 token → 200 / 204；
- ws：无 token / 错 token → 握手 HTTP 403 → AttachRejected 终态（退出码 3 语义）；
  正确 token → attach 成功；
- 重连同 token 有效（drop_after_events 断线重连场景带 token 跑通）；
- e2e：run_main 全链路（token 经 monkeypatch 环境注入）——无 token exit 3 /
  错 token exit 3 / 正确 token exit 0 且事件完整落 mock server。
"""

import asyncio
import sys
from pathlib import Path
from typing import Any

import pytest

from baton import app as app_module
from baton.catalog import CATALOG, ProviderEntry
from baton.config import ENV_AUTH_TOKEN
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


def make_entry(name: str, scenario: str) -> ProviderEntry:
    """以 fake_agent 构建 catalog 条目。"""
    return ProviderEntry(
        name=name,
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
        output_mode="stream",
    )


async def run_once(server: Any, entry: ProviderEntry, session_id: str, monkeypatch) -> int:
    """跑一次 run_main（带超时保护）。"""
    monkeypatch.setitem(CATALOG, entry.name, entry)
    return await asyncio.wait_for(
        app_module.run_main(entry.name, session_id, WORKDIR, server.http_url),
        timeout=RUN_TIMEOUT,
    )


# ---- http：binding 鉴权矩阵 ----


@pytest.mark.asyncio
async def test_binding_get_rejects_missing_and_wrong_token() -> None:
    """无 token / 错 token 的 GET → 401 → BindingHttpError。"""
    server = MockServer(auth_token=TOKEN)
    await server.start()
    try:
        server.bindings[("cs_1", "fake")] = "sess_1"
        # 无 token
        client = BindingClient(server.http_url)
        with pytest.raises(BindingHttpError, match="401"):
            await client.get("cs_1", "fake")
        # 错 token
        client = BindingClient(server.http_url, auth_token="wrong-token")
        with pytest.raises(BindingHttpError, match="401"):
            await client.get("cs_1", "fake")
        # 每次调用内部重试 3 次：2 次调用 = 6 次 401
        assert server.binding_reject_401 == 6
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_binding_get_put_with_correct_token() -> None:
    """正确 token：GET 命中 200；PUT 写回 204；再 GET 读到新值。"""
    server = MockServer(auth_token=TOKEN)
    await server.start()
    try:
        client = BindingClient(server.http_url, auth_token=TOKEN)
        assert await client.get("cs_1", "fake") is None  # 查无 → 404 → None
        assert await client.put("cs_1", "fake", "sess_new") is True
        assert await client.get("cs_1", "fake") == "sess_new"
        assert server.binding_reject_401 == 0
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_binding_put_wrong_token_returns_false() -> None:
    """错 token 的 PUT → 401 → 重试耗尽返回 False（不抛异常）。"""
    server = MockServer(auth_token=TOKEN)
    await server.start()
    try:
        client = BindingClient(server.http_url, auth_token="wrong-token")
        assert await client.put("cs_1", "fake", "sess_x") is False
        assert ("cs_1", "fake") not in server.bindings
    finally:
        await server.stop()


# ---- ws：握手鉴权矩阵 ----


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
    """无 token / 错 token → 握手 HTTP 403 → AttachRejected（终态，不重试）。"""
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
    """正确 token → attach 成功拿到 attach_ack；重连（同 token）再次放行。"""
    server = MockServer(auth_token=TOKEN)
    await server.start()
    try:
        for _ in (1, 2):  # 同 token 重连第二次放行
            channel = make_channel(server, "cs_1", TOKEN)
            ack = await channel.connect_and_attach()
            assert ack["cmd"] == "attach_ack"
            await channel.close()
        assert server.ws_reject_403 == 0
        assert server.attach_count == 2
    finally:
        await server.stop()


# ---- e2e：run_main 全链路（token 经 env 注入） ----


@pytest.mark.asyncio
async def test_run_e2e_without_token_rejected_exit3(monkeypatch) -> None:
    """server 开鉴权、baton 无 token → attach 握手 403 → 退出码 3。"""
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
    """错 token → 握手 403 → 退出码 3。"""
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
    """正确 token（env 注入）→ 完整 turn 跑通（exit 0），事件与 binding 全部落库。"""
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
async def test_run_e2e_reconnect_same_token(monkeypatch) -> None:
    """断线重连（drop_after_events=2）场景带 token：重连同 token 有效，完整收尾。"""
    monkeypatch.setenv(ENV_AUTH_TOKEN, TOKEN)
    monkeypatch.setattr("baton.upstream.ws.BASE_BACKOFF", 0.05)
    server = MockServer(auth_token=TOKEN, drop_after_events=2)
    await server.start()
    try:
        code = await run_once(server, make_entry("fake_a", "new_flow.jsonl"), "cs_1", monkeypatch)
        assert code == 0
        types = server.event_types()
        assert types[-1] == "turn_finished"
        # 重发帧被去重：turn_started / session_started 各恰一条
        assert types.count("turn_started") == 1
        assert server.ws_reject_403 == 0
    finally:
        await server.stop()
