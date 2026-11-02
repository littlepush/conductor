"""zcode 对接的两处协议层扩展测试：transport 注入环境变量 / rpc 出站帧省略 jsonrpc。

zcode app-server 的两个方言要求（见 baton/docs/providers.md 的 zcode 节）：
- spawn 时必须注入 provider 表两个环境变量，否则启动即退出；
- 出站帧不能带 jsonrpc 字段（入站校验器严格拒绝未知成员）。
"""

import asyncio
import sys

import pytest

from baton.providers.acp.rpc import RpcConnection
from baton.providers.acp.transport import AgentTransport


class FakeTransport:
    """内存传输层：记录出站帧，测试用（不走子进程）。"""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.stderr_tail: list[str] = []

    async def start(self) -> None: ...

    async def send(self, message: dict) -> None:
        self.sent.append(message)

    async def stop(self) -> None: ...


def make_rpc(omit_jsonrpc: bool) -> tuple[RpcConnection, FakeTransport]:
    """构建一条内存 RPC 连接（通知直接丢弃，反向请求不支持）。"""
    transport = FakeTransport()
    rpc = RpcConnection(
        transport=transport,  # type: ignore[arg-type] - 测试桩只需满足传输层鸭子类型
        notification_handler=lambda method, params: None,
        server_request_handler=None,
        omit_jsonrpc=omit_jsonrpc,
    )
    return rpc, transport


@pytest.mark.asyncio
async def test_request_frame_keeps_jsonrpc_by_default() -> None:
    """默认行为不变：出站请求带 jsonrpc 字段（既有 acp 链路回归）。"""
    rpc, transport = make_rpc(omit_jsonrpc=False)
    task = asyncio.create_task(rpc.request("session/new", {"cwd": "/tmp"}))
    await asyncio.sleep(0)
    rpc.handle_message({"jsonrpc": "2.0", "id": 1, "result": {"sessionId": "s1"}})
    assert await task == {"sessionId": "s1"}
    assert transport.sent[0].get("jsonrpc") == "2.0"


@pytest.mark.asyncio
async def test_request_and_notify_frames_omit_jsonrpc() -> None:
    """方言开关置位：请求与通知的出站帧都不含 jsonrpc 字段。"""
    rpc, transport = make_rpc(omit_jsonrpc=True)
    task = asyncio.create_task(rpc.request("session/create", {"mode": "yolo"}))
    await asyncio.sleep(0)
    rpc.handle_message({"id": 1, "result": {"session": {"sessionId": "s1"}}})
    assert await task == {"session": {"sessionId": "s1"}}
    await rpc.notify("session/stop", {"sessionId": "s1"})

    assert transport.sent[0] == {"id": 1, "method": "session/create", "params": {"mode": "yolo"}}
    assert transport.sent[1] == {"method": "session/stop", "params": {"sessionId": "s1"}}


@pytest.mark.asyncio
async def test_server_request_response_omits_jsonrpc() -> None:
    """agent 反向请求的应答帧同样不含 jsonrpc 字段。"""
    transport = FakeTransport()
    rpc = RpcConnection(
        transport=transport,  # type: ignore[arg-type] - 测试桩只需满足传输层鸭子类型
        notification_handler=lambda method, params: None,
        server_request_handler=lambda method, params: {"answer": 42},
        omit_jsonrpc=True,
    )
    rpc.handle_message({"id": 9, "method": "interaction/requestPermission", "params": {}})
    await asyncio.sleep(0.05)
    assert transport.sent == [{"id": 9, "result": {"answer": 42}}]


async def _spawn_and_capture_env(
    env: dict[str, str] | None, marker: str
) -> tuple[str | None, int | None]:
    """spawn 一个打印环境变量标记值的 python 子进程，返回 (标记值, 退出码)。

    子进程输出是裸文本不是 JSON 行，走 on_malformed 回调，从那里收集。
    """
    pieces: list[str] = []
    exit_holder: list[int | None] = []

    script = f"import os,sys; sys.stdout.write(os.environ.get({marker!r}, 'missing'))"
    transport = AgentTransport(
        command=sys.executable,
        args=["-c", script],
        cwd=".",
        on_line=lambda message: None,
        on_malformed=lambda raw: pieces.append(raw),
        on_exit=lambda code: exit_holder.append(code),
        env=env,
    )
    await transport.start()
    # 退出码以 wait() 的返回值为准：on_exit 回调读的 returncode 在 Linux 上
    # 可能早于 wait() 完成回收（EOF 先于回收被观察到），会拿到 None
    code = await transport.wait()
    # 进程退出后读循环还要把最后一段输出交出来（EOF 收尾），轮询等它送达
    deadline = asyncio.get_running_loop().time() + 5
    while not pieces and asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.05)
    return "".join(pieces) or None, code


@pytest.mark.asyncio
async def test_transport_env_injection_reaches_child() -> None:
    """注入的环境变量在子进程可见（zcode provider 表注入的前提行为）。"""
    value, code = await _spawn_and_capture_env({"BATON_TEST_MARKER": "hello"}, "BATON_TEST_MARKER")
    assert value == "hello"
    assert code == 0


@pytest.mark.asyncio
async def test_oversized_stdout_line_does_not_kill_reader() -> None:
    """stdout 单行超长：读任务不炸，后续正常行照常送达（真机 zcode resume 回放）。

    asyncio 子进程管道缺省 64 KiB 行上限——真机 zcode 在 resume 回放会话历史时
    发过超限的超长行，读任务当场炸掉、整个会话跟着断（Issue #51 阶段 E 实测）。
    传输层把行上限提到 16 MiB，并对残余的超限抛错做丢弃守护。
    """
    lines: list[dict] = []
    malformed: list[str] = []
    exited: list[int | None] = []
    script = (
        "import sys; w = sys.stdout.write; "
        "w('x' * (17 * 1024 * 1024) + chr(10));"  # 超过 16 MiB 行上限：守护路径丢弃
        'w(\'{"after": "big"}\' + chr(10));'  # 后续正常行必须照常送达
        "sys.stdout.flush()"
    )
    transport = AgentTransport(
        command=sys.executable,
        args=["-c", script],
        cwd=".",
        on_line=lines.append,
        on_malformed=malformed.append,
        on_exit=exited.append,
    )
    await transport.start()
    code = await transport.wait()
    deadline = asyncio.get_running_loop().time() + 5
    while not lines and asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.05)
    await transport.stop()

    assert lines == [{"after": "big"}]
    assert code == 0 or exited == [0]


@pytest.mark.asyncio
async def test_transport_env_none_keeps_inherited_env() -> None:
    """不注入时走纯继承（既有行为回归）：标记变量取缺省值 missing。"""
    value, code = await _spawn_and_capture_env(None, "BATON_TEST_MARKER_UNSET_BY_TEST")
    assert value == "missing"
    assert code == 0
