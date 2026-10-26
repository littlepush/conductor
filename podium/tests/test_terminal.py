"""/ws/terminal 服务器终端通道测试（W9 / G9，api.md §16）。

覆盖（对应 T10 验证清单）：
- 输入 / 回显 / 调整窗口尺寸（stty size 实证）/ 退出（exit 帧 + 退出码）
  全流程；
- 子进程无残留：断开后断言进程回收（hello 帧的 pid 消失）；
- 全局鉴权矩阵：未配置放行；配置 token 后 Bearer / ?token= / Basic 放行、
  无凭证与错凭证 401——与其他对外端点一致，无终端专属限制；
- 未配置凭证启动：启动日志在既有「鉴权关闭」警告之外含终端专属风险行；
- 并发上限：缺省 4 路在连，第 5 路握手 503（terminal_limit）；
- 协议错误形态：未知帧 / input 非字符串 / resize 非法值 → error 帧
  （连接保持）；ping → pong；
- 输出环形缓冲丢旧：小上限下大量输出触发「已丢弃最早的 N 字节」提示行；
- 慢消费者保护：发送停滞超时即断开并回收子进程。

平台：POSIX 专属，Windows 直接跳过（模块本身对非 POSIX 返回 501）。
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import signal
import sys
import time
from dataclasses import replace

import aiohttp
import pytest

from conftest import running_podium
from podium.appkeys import KEY_TERMINAL

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="终端通道仅 POSIX")

USER = "alice"
PASSWORD = "wonderland"
TOKEN = "api-token-0123456789abcdef"


def authed_config(podium_config):
    """同时配置 Basic 与 API Token 的配置。"""
    return replace(podium_config, auth_user=USER, auth_password=PASSWORD, api_token=TOKEN)


async def connect_terminal(pod, *, headers: dict | None = None, params: dict | None = None):
    """连 /ws/terminal；成功返回 (ws, session, None)，握手被拒返回 (None, session, status)。

    调用方必须关闭返回的 ClientSession。
    """
    session = aiohttp.ClientSession()
    try:
        ws = await session.ws_connect(
            f"ws://127.0.0.1:{pod.port}/ws/terminal",
            headers=headers or {},
            params=params or {},
        )
    except aiohttp.WSServerHandshakeError as exc:
        return None, session, exc.status
    return ws, session, None


async def recv_frame(ws, timeout: float = 10.0) -> dict:
    msg = await asyncio.wait_for(ws.receive(), timeout=timeout)
    assert msg.type == aiohttp.WSMsgType.TEXT, f"预期文本帧，得到 {msg.type}"
    return json.loads(msg.data)


async def read_output_until(ws, needle: str, timeout: float = 15.0) -> str:
    """收集 output 帧拼成文本，直到包含 needle（超时即失败）。"""
    collected = ""
    deadline = time.monotonic() + timeout
    while needle not in collected:
        remain = deadline - time.monotonic()
        assert remain > 0, f"超时未等到 {needle!r}（已收 {len(collected)} 字符）"
        frame = await recv_frame(ws, timeout=remain)
        if frame["frame"] == "output":
            collected += frame["data"]
    return collected


async def wait_pid_gone(pid: int, timeout: float = 10.0) -> None:
    """轮询等子进程真正消失（信号送达 + waitpid 收尸之后）。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"子进程 {pid} 未在 {timeout}s 内被回收")


# ---- 全流程：输入 / 回显 / 尺寸 / 退出 ----


@pytest.mark.asyncio
async def test_terminal_echo_resize_exit_full_flow(podium_config) -> None:
    """hello → 输入回显 → resize 生效（stty size）→ exit 帧 + 退出码 0。"""
    async with running_podium(podium_config) as pod:
        ws, session, fail = await connect_terminal(pod)
        assert fail is None, f"握手失败：{fail}"
        try:
            hello = await recv_frame(ws)
            assert hello["frame"] == "hello"
            assert hello["protocol"] == 1
            assert isinstance(hello["pid"], int) and hello["pid"] > 0
            pid = hello["pid"]
            os.kill(pid, 0)  # 子进程活着

            # 输入 / 回显（pty 行回显 + echo 输出都能收到）
            await ws.send_str(json.dumps({"frame": "input", "data": "echo t10-marker-42\n"}))
            echoed = await read_output_until(ws, "t10-marker-42")
            assert "echo t10-marker-42" in echoed  # 行回显

            # 调整窗口尺寸并实证：stty size 输出 "rows cols"
            await ws.send_str(json.dumps({"frame": "resize", "cols": 120, "rows": 40}))
            await ws.send_str(json.dumps({"frame": "input", "data": "stty size\n"}))
            sized = await read_output_until(ws, "40 120")
            assert "40 120" in sized

            # 退出：exit 帧，code 0
            await ws.send_str(json.dumps({"frame": "input", "data": "exit\n"}))
            exit_frame = await recv_frame(ws, timeout=15)
            # 子进程退出前先读完残留输出（_drain_remaining_output），
            # exit 帧前可能还有 output 帧，顺序收到 exit 即可
            while exit_frame["frame"] != "exit":
                assert exit_frame["frame"] == "output"
                exit_frame = await recv_frame(ws, timeout=15)
            assert exit_frame["code"] == 0
            # 服务端随后关连接
            close_msg = await asyncio.wait_for(ws.receive(), timeout=10)
            assert close_msg.type in (
                aiohttp.WSMsgType.CLOSE,
                aiohttp.WSMsgType.CLOSED,
                aiohttp.WSMsgType.CLOSING,
            )
            await wait_pid_gone(pid)
        finally:
            await ws.close()
            await session.close()


@pytest.mark.asyncio
async def test_terminal_exit_code_passthrough(podium_config) -> None:
    """退出码如实上报：exit 7 → 7；被信号杀掉 → 128 + 信号号。"""
    async with running_podium(podium_config) as pod:
        ws, session, fail = await connect_terminal(pod)
        assert fail is None
        try:
            await recv_frame(ws)  # hello
            await ws.send_str(json.dumps({"frame": "input", "data": "exit 7\n"}))
            frame = await recv_frame(ws)
            while frame["frame"] != "exit":
                frame = await recv_frame(ws)
            assert frame["code"] == 7
        finally:
            await ws.close()
            await session.close()

        ws, session, fail = await connect_terminal(pod)
        assert fail is None
        try:
            hello = await recv_frame(ws)
            pid = hello["pid"]
            await ws.send_str(json.dumps({"frame": "input", "data": "kill -9 $$\n"}))
            frame = await recv_frame(ws)
            while frame["frame"] != "exit":
                frame = await recv_frame(ws)
            assert frame["code"] == 128 + signal.SIGKILL
            await wait_pid_gone(pid)
        finally:
            await ws.close()
            await session.close()


# ---- 子进程回收：断开无残留 ----


@pytest.mark.asyncio
async def test_terminal_child_reaped_on_disconnect(podium_config) -> None:
    """客户端断开 → SIGHUP / SIGTERM 回收 → 子进程消失、管理器登记清零。"""
    async with running_podium(podium_config) as pod:
        manager = pod.app[KEY_TERMINAL]
        ws, session, fail = await connect_terminal(pod)
        assert fail is None
        hello = await recv_frame(ws)
        pid = hello["pid"]
        assert manager.active_count == 1
        await ws.close()
        await session.close()
        await wait_pid_gone(pid)
        # 注销登记在服务端事件循环里异步收尾：轮询等清零（与收尸竞态无关）
        deadline = time.monotonic() + 10
        while manager.active_count != 0 and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        assert manager.active_count == 0
        assert manager.child_pids() == []


# ---- 鉴权矩阵（跟随全局对外策略，无终端专属限制） ----


@pytest.mark.asyncio
async def test_terminal_no_credentials_allowed(podium_config) -> None:
    """未配置凭证：终端照常放行（与 /api、/ws/client 同一策略）。"""
    async with running_podium(podium_config) as pod:
        ws, session, fail = await connect_terminal(pod)
        assert fail is None
        try:
            hello = await recv_frame(ws)
            assert hello["frame"] == "hello"
        finally:
            await ws.close()
            await session.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("headers", "params", "expected_ok"),
    [
        ({"Authorization": "Bearer api-token-0123456789abcdef"}, None, True),  # Bearer 对
        ({"Authorization": "Bearer wrong"}, None, False),  # Bearer 错
        (None, {"token": "api-token-0123456789abcdef"}, True),  # ?token= 对
        (None, {"token": "wrong"}, False),  # ?token= 错
        (
            {"Authorization": "Basic " + base64.b64encode(b"alice:wonderland").decode()},
            None,
            True,
        ),  # Basic 对
        (
            {"Authorization": "Basic " + base64.b64encode(b"alice:wrong").decode()},
            None,
            False,
        ),  # Basic 密码错
        (None, None, False),  # 配置凭证但完全不带
    ],
)
async def test_terminal_auth_matrix(podium_config, headers, params, expected_ok) -> None:
    """鉴权矩阵：配置 token / Basic 后终端端点按全局策略校验。"""
    async with running_podium(authed_config(podium_config)) as pod:
        ws, session, fail = await connect_terminal(pod, headers=headers, params=params)
        try:
            if expected_ok:
                assert fail is None, f"预期放行，握手被拒：{fail}"
                hello = await recv_frame(ws)
                assert hello["frame"] == "hello"
            else:
                assert fail == 401, f"预期 401，得到 {fail}"
        finally:
            if ws is not None:
                await ws.close()
            await session.close()


# ---- 启动日志风险告知 ----


@pytest.mark.asyncio
async def test_terminal_risk_warning_logged_without_auth(podium_config, caplog) -> None:
    """未配置凭证启动：终端专属风险行在既有「鉴权关闭」警告之外。"""
    import logging

    with caplog.at_level(logging.WARNING, logger="podium"):
        async with running_podium(podium_config):
            pass
    texts = [record.getMessage() for record in caplog.records]
    assert any("鉴权关闭" in text for text in texts), "缺既有鉴权关闭警告"
    assert any("/ws/terminal" in text and "任意命令执行" in text for text in texts), (
        "缺终端专属风险提示行"
    )


@pytest.mark.asyncio
async def test_terminal_no_risk_warning_with_auth(podium_config, caplog) -> None:
    """配置了凭证：终端风险行不出现（风险已被凭证覆盖）。"""
    import logging

    with caplog.at_level(logging.WARNING, logger="podium"):
        async with running_podium(authed_config(podium_config)):
            pass
    texts = [record.getMessage() for record in caplog.records]
    assert not any("/ws/terminal" in text for text in texts)


# ---- 并发上限 ----


@pytest.mark.asyncio
async def test_terminal_concurrency_limit(podium_config, monkeypatch) -> None:
    """缺省 4 路并发：第 5 路握手 503 terminal_limit；关闭一路后让出名额。"""
    from podium import terminal as terminal_module

    monkeypatch.setattr(terminal_module, "MAX_TERMINALS", 2)  # 小上限快测
    async with running_podium(podium_config) as pod:
        manager = pod.app[KEY_TERMINAL]
        ws1, sess1, fail1 = await connect_terminal(pod)
        ws2, sess2, fail2 = await connect_terminal(pod)
        assert fail1 is None and fail2 is None
        try:
            assert manager.active_count == 2
            ws3, sess3, fail3 = await connect_terminal(pod)
            assert ws3 is None
            assert fail3 == 503
            await sess3.close()
            # 关闭一路 → 名额让出，新连接成功
            await ws1.close()
            await sess1.close()
            deadline = time.monotonic() + 10
            while manager.active_count != 1 and time.monotonic() < deadline:
                await asyncio.sleep(0.05)
            ws4, sess4, fail4 = await connect_terminal(pod)
            assert fail4 is None
            await recv_frame(ws4)  # hello
            await ws4.close()
            await sess4.close()
        finally:
            await ws2.close()
            await sess2.close()


# ---- 协议错误形态 ----


@pytest.mark.asyncio
async def test_terminal_protocol_errors_and_ping(podium_config) -> None:
    """未知帧 / input 非字符串 / resize 非法 → error 帧且连接保持；ping → pong。"""
    async with running_podium(podium_config) as pod:
        ws, session, fail = await connect_terminal(pod)
        assert fail is None
        try:
            await recv_frame(ws)  # hello
            # ping → pong
            await ws.send_str(json.dumps({"frame": "ping"}))
            assert await recv_frame(ws) == {"frame": "pong"}
            # 未知帧
            await ws.send_str(json.dumps({"frame": "whatever"}))
            err = await recv_frame(ws)
            assert err["frame"] == "error" and err["code"] == "protocol_error"
            # 非 JSON 帧
            await ws.send_str("not-json")
            err = await recv_frame(ws)
            assert err["frame"] == "error" and err["code"] == "protocol_error"
            # input 的 data 非字符串
            await ws.send_str(json.dumps({"frame": "input", "data": 123}))
            err = await recv_frame(ws)
            assert err["frame"] == "error" and err["code"] == "protocol_error"
            # resize 非法值
            await ws.send_str(json.dumps({"frame": "resize", "cols": 0, "rows": 40}))
            err = await recv_frame(ws)
            assert err["frame"] == "error" and err["code"] == "protocol_error"
            await ws.send_str(json.dumps({"frame": "resize", "cols": "120", "rows": 40}))
            err = await recv_frame(ws)
            assert err["frame"] == "error" and err["code"] == "protocol_error"
            # 连接保持：错误帧之后 echo 仍可用
            await ws.send_str(json.dumps({"frame": "input", "data": "echo t10-alive\n"}))
            await read_output_until(ws, "t10-alive")
        finally:
            await ws.close()
            await session.close()


# ---- 输出环形缓冲丢旧 ----


@pytest.mark.asyncio
async def test_terminal_ring_buffer_drops_oldest(podium_config, monkeypatch) -> None:
    """环形缓冲超上限：丢弃最早输出并补一行提示（小上限 + 短暂不读快测）。"""
    from podium import terminal as terminal_module

    monkeypatch.setattr(terminal_module, "RING_BUFFER_BYTES", 4096)
    async with running_podium(podium_config) as pod:
        ws, session, fail = await connect_terminal(pod)
        assert fail is None
        try:
            await recv_frame(ws)  # hello
            # 产出远大于 4096 字节的输出（seq 1 2000 约 9 KB）；
            # 先不读让出站缓冲堆满触发丢旧（aiohttp 客户端传输层会代读，
            # 缓冲仍按环形上限截断，提示行照常出现）
            await ws.send_str(
                json.dumps({"frame": "input", "data": "seq 1 2000; echo t10-ring-end\n"})
            )
            await asyncio.sleep(2.5)
            # 回显里就含命令文本，不能以标记子串判断完成——读满全场：
            # 提示行出现之后再收到一次行尾标记（真输出在丢旧点之后）
            collected = ""
            notice_seen = False
            end_seen = False
            deadline = time.monotonic() + 20.0
            while not (notice_seen and end_seen):
                remain = deadline - time.monotonic()
                assert remain > 0, f"超时（已收 {len(collected)} 字符）"
                frame = await recv_frame(ws, timeout=remain)
                if frame["frame"] != "output":
                    continue
                data = frame["data"]
                collected += data
                if "已丢弃最早的" in data and "字节输出" in data:
                    notice_seen = True
                elif notice_seen and "t10-ring-end" in data:
                    end_seen = True
            assert notice_seen
        finally:
            await ws.close()
            await session.close()


# ---- 慢消费者保护 ----


@pytest.mark.asyncio
async def test_terminal_slow_consumer_stall_disconnect(podium_config, monkeypatch) -> None:
    """发送停滞超时即断开并回收子进程；客户端重连是新终端。

    aiohttp 客户端传输层会持续把入站数据读进内存（不等 receive()），
    真实 TCP 背压在测试里构建不出来——改为把服务端 send_str 打桩成
    发送停滞（hello 之后的帧全部写不出），走同一条「停滞 → 超时 →
    断开回收」路径。
    """
    from podium import terminal as terminal_module

    monkeypatch.setattr(terminal_module, "SEND_STALL_SECONDS", 0.5)
    original_send_str = terminal_module.web.WebSocketResponse.send_str
    sent = {"count": 0}

    async def stuck_send_str(self, data, compress=None):
        sent["count"] += 1
        if sent["count"] >= 2:  # hello 放行，其后的帧全部写不出（模拟停滞对端）
            await asyncio.sleep(60)
        return await original_send_str(self, data, compress=compress)

    monkeypatch.setattr(terminal_module.web.WebSocketResponse, "send_str", stuck_send_str)
    async with running_podium(podium_config) as pod:
        manager = pod.app[KEY_TERMINAL]
        ws, session, fail = await connect_terminal(pod)
        assert fail is None
        hello = await asyncio.wait_for(recv_frame(ws), timeout=10)
        pid = hello["pid"]
        try:
            await ws.send_str(json.dumps({"frame": "input", "data": "echo t10-stall\n"}))
            # 等服务端断开（慢消费者断开，close 1013）
            deadline = time.monotonic() + 15
            closed = False
            while time.monotonic() < deadline and not closed:
                try:
                    msg = await asyncio.wait_for(ws.receive(), timeout=1.0)
                except TimeoutError:
                    continue
                if msg.type != aiohttp.WSMsgType.TEXT:
                    closed = True
            assert closed, "慢消费者未被断开"
            await wait_pid_gone(pid)
            deadline = time.monotonic() + 10
            while manager.active_count != 0 and time.monotonic() < deadline:
                await asyncio.sleep(0.05)
            assert manager.active_count == 0
            # 重连即新终端：新 pid、shell 可用（打桩只影响旧实例所在的会话）
            monkeypatch.setattr(
                terminal_module.web.WebSocketResponse, "send_str", original_send_str
            )
            ws2, session2, fail2 = await connect_terminal(pod)
            assert fail2 is None
            hello2 = await recv_frame(ws2)
            assert hello2["pid"] != pid
            await ws2.send_str(json.dumps({"frame": "input", "data": "echo t10-reconnect\n"}))
            await read_output_until(ws2, "t10-reconnect")
            await ws2.close()
            await session2.close()
        finally:
            await ws.close()
            await session.close()
