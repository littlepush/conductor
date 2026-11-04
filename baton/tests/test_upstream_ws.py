"""WS 通道测试：attach 握手、拒绝终态、断线重连重发（含确认位置下的最小重叠）
与 server 侧去重。"""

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
    """attach → attach_ack（协议版本回传）。"""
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
    """attach 被拒（协议不匹配 → close 1008）→ AttachRejected 终态。"""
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
    """断线 → 指数退避重连 → 暂存整体重发；server 按 event_id 去重、无重复落库。"""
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
        # 第 1 条送达后 server 粗暴断连；RST 异步到达，发送间隙让收循环先感知断线，
        # 后续发送触发重连 + 整体重发（真实 turn 中事件间本就有 agent 往返间隙）
        await channel.send_event_frame(_event(1))
        await asyncio.sleep(0.1)
        await channel.send_event_frame(_event(2))
        await channel.send_event_frame(_event(3))
        await asyncio.wait_for(channel.close(), timeout=10)

        assert len(server.events) == 3  # 落库无重复
        ids = [event["event_id"] for event in server.events]
        assert len(set(ids)) == 3
        assert server.raw_event_count > 3  # 重发确实发生过（含重复帧）
        types_order = [event["event"] for event in server.events]
        assert types_order == ["message_chunk", "message_chunk", "message_chunk"]
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_ack_releases_buffered_frames() -> None:
    """server 的 ack 确认命令：释放已确认的暂存帧，且不进入 on_command 回调。"""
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
        # 等三条确认应答到达并被处理
        deadline = asyncio.get_running_loop().time() + 5
        while len(server.ack_commands) < 3 or len(buffer) > 0:
            assert asyncio.get_running_loop().time() < deadline, "等确认应答超时"
            await asyncio.sleep(0.02)
        assert len(buffer) == 0  # 已确认帧全部释放
        assert [frame["last_event_id"] for frame in server.ack_commands] == [
            server.events[n]["event_id"] for n in range(3)
        ]
        assert got == []  # ack 在通道层消化，不进命令回调（避免 unknown_command 误报）
        await channel.close()
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_reconnect_resends_only_gap_after_ack_position(monkeypatch) -> None:
    """断线重连时 attach_ack 携带确认位置：只补发缺口，无任何重复帧（最小重叠）。"""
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
        # 前 4 条送达并持久化，server 随即粗暴断连
        for n in (1, 2, 3, 4):
            await channel.send_event_frame(_event(n))
        await asyncio.sleep(0.1)
        # 断线窗口内再发 2 条：进入暂存，重连后按确认位置只补发这 2 条
        await channel.send_event_frame(_event(5))
        await channel.send_event_frame(_event(6))
        await asyncio.wait_for(channel.close(), timeout=10)

        # 6 条全部持久化，且没有任何一帧被重发过（raw == 去重后数量 = 最小重叠）
        assert len(server.events) == 6
        assert server.raw_event_count == 6
        ids = [event["event_id"] for event in server.events]
        assert len(set(ids)) == 6
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_endpoint_derivation() -> None:
    """server 地址 → WS 端点：http/https/ws 各形态。"""
    assert ws_endpoint("http://127.0.0.1:8000") == "ws://127.0.0.1:8000/ws/baton"
    assert ws_endpoint("https://srv") == "wss://srv/ws/baton"
    assert ws_endpoint("ws://srv:9/") == "ws://srv:9/ws/baton"


@pytest.mark.asyncio
async def test_commands_forwarded_to_callback(monkeypatch) -> None:
    """server 下发的命令帧转交 on_command 回调（attach_ack 除外）。"""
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
        await channel.send_event_frame(_event(1))  # 触发 server 下发 cancel_turn
        deadline = asyncio.get_running_loop().time() + 5
        while not got:
            assert asyncio.get_running_loop().time() < deadline, "等命令超时"
            await asyncio.sleep(0.02)
        assert got[0]["cmd"] == "cancel_turn"
        assert server.commands_sent == [{"cmd": "cancel_turn"}]
        await channel.close()
    finally:
        await server.stop()
