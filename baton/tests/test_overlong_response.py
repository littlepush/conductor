"""超长合法应答的失败处理测试（Issue #289）。

故障形态（Issue #289 定位）：codex 的 thread/resume 会把完整会话历史放进
一行 JSON-RPC 应答；超过传输层 16 MiB 单行读入上限时旧行为是丢弃该行继续
读——等待中的 RPC 永远等不到应答，直到外层 120 秒建立时限才收场。修复后：

- 有挂起请求时：等待中的请求立即收到 ResponseLineTooLarge，连接关闭、
  agent 子进程被终止（与进程退出同一套收尾）；
- 没有挂起请求时（如执行中的大通知）：保持旧语义，记排障尾巴后继续读。
"""

import asyncio
import sys
import time

import pytest

from baton.providers.acp.rpc import ResponseLineTooLarge, RpcConnection
from baton.providers.acp.transport import AgentTransport


class FakeTransport:
    """内存传输层：记录出站帧与 stop 调用，测试用（不走子进程）。"""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.stopped = 0
        self.stderr_tail: list[str] = []

    async def start(self) -> None: ...

    async def send(self, message: dict) -> None:
        self.sent.append(message)

    async def stop(self) -> None:
        self.stopped += 1


async def make_rpc_with_pending() -> tuple[RpcConnection, FakeTransport, asyncio.Future]:
    """构建一条带挂起请求的内存 RPC 连接，返回 (rpc, transport, 挂起 future)。"""
    transport = FakeTransport()
    rpc = RpcConnection(
        transport=transport,  # type: ignore[arg-type] - 测试桩只需满足传输层鸭子类型
        notification_handler=lambda method, params: None,
        server_request_handler=None,
    )
    task = asyncio.create_task(rpc.request("thread/resume", {"threadId": "t1"}))
    await asyncio.sleep(0)  # 让 request 写出站帧、future 挂上
    return rpc, transport, task


@pytest.mark.asyncio
async def test_overlong_line_fails_pending_request_and_stops_transport() -> None:
    """有挂起请求：当场收到明确失败，连接关闭，进程终止被调度。"""
    rpc, transport, task = await make_rpc_with_pending()
    rpc.handle_overlong_line(16 * 1024 * 1024)

    with pytest.raises(ResponseLineTooLarge):
        await task
    assert transport.stopped == 1
    # 连接已关闭：后续消息不再分发
    rpc.handle_message({"id": 1, "result": {}})


@pytest.mark.asyncio
async def test_overlong_line_error_message_names_limit_and_effect() -> None:
    """错误文案带上限字节数与后果（用户可见文案，必须英文直白）。"""
    rpc, _transport, task = await make_rpc_with_pending()
    rpc.handle_overlong_line(16777216)
    with pytest.raises(ResponseLineTooLarge) as excinfo:
        await task
    message = str(excinfo.value)
    assert "16777216" in message
    assert "dropped" in message
    assert "pending" in message


@pytest.mark.asyncio
async def test_overlong_line_without_pending_requests_keeps_connection() -> None:
    """没有挂起请求：连接不动（执行中的大通知不炸会话，旧语义保持）。"""
    transport = FakeTransport()
    rpc = RpcConnection(
        transport=transport,  # type: ignore[arg-type] - 测试桩只需满足传输层鸭子类型
        notification_handler=lambda method, params: None,
        server_request_handler=None,
    )
    rpc.handle_overlong_line(16 * 1024 * 1024)
    assert transport.stopped == 0
    assert rpc.closed is False
    # 连接仍可正常应答请求
    task = asyncio.create_task(rpc.request("m", {}))
    await asyncio.sleep(0)
    rpc.handle_message({"id": 1, "result": {"ok": True}})
    assert await task == {"ok": True}


@pytest.mark.asyncio
async def test_overlong_line_is_idempotent_after_close() -> None:
    """一条超长行会让 readline 分片多次回调：首次已关闭，后续调用不再动作。"""
    rpc, transport, task = await make_rpc_with_pending()
    rpc.handle_overlong_line(16 * 1024 * 1024)
    with pytest.raises(ResponseLineTooLarge):
        await task
    first_stop = transport.stopped
    rpc.handle_overlong_line(16 * 1024 * 1024)
    rpc.handle_overlong_line(16 * 1024 * 1024)
    assert transport.stopped == first_stop


@pytest.mark.asyncio
async def test_overlong_response_fails_the_waiting_request_end_to_end() -> None:
    """端到端：子进程回一条超过 16 MiB 的合法 JSON-RPC 应答。

    等待中的 request 必须立即失败（ResponseLineTooLarge），而不是挂到外层
    建立时限（Issue #289 的 120 秒空等）；随后子进程被终止。故意在应答后
    再补一行正常 JSON，确认失败来自超长应答本身，不来自读任务崩溃。
    """
    lines: list[dict] = []
    exited: list[int | None] = []
    # 子进程行为：读一行请求 → 吐 17 MiB 的合法应答行 → 再吐一行正常应答 → 挂住
    script = (
        "import sys, json, time; "
        "line = sys.stdin.readline(); "
        "req = json.loads(line); "
        "w = sys.stdout.write; "
        "w(json.dumps({'id': req['id'], 'result': {'history': 'x' * (17 * 1024 * 1024)}}) + chr(10));"
        "w(json.dumps({'id': req['id'], 'result': {'late': True}}) + chr(10));"
        "sys.stdout.flush(); "
        "time.sleep(60)"
    )
    transport = AgentTransport(
        command=sys.executable,
        args=["-c", script],
        cwd=".",
        on_line=lines.append,
        on_malformed=lambda raw: None,
        on_exit=exited.append,
        on_overlong=lambda limit: rpc.handle_overlong_line(limit),
    )
    rpc = RpcConnection(
        transport=transport,
        notification_handler=lambda method, params: None,
        server_request_handler=None,
    )
    await rpc.start()
    started = time.monotonic()
    with pytest.raises(ResponseLineTooLarge):
        await asyncio.wait_for(rpc.request("thread/resume", {"threadId": "t1"}), timeout=30)
    # 关键断言：失败是即时的（秒级），不是挂到等待超时
    assert time.monotonic() - started < 20
    await transport.stop()
