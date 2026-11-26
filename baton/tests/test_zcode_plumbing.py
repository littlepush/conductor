"""Test zcode plumbing module."""

import asyncio
import sys

import pytest

from baton.providers.acp.rpc import RpcConnection
from baton.providers.acp.transport import AgentTransport


class FakeTransport:
    """Fake Transport."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.stderr_tail: list[str] = []

    async def start(self) -> None: ...

    async def send(self, message: dict) -> None:
        self.sent.append(message)

    async def stop(self) -> None: ...


def make_rpc(omit_jsonrpc: bool) -> tuple[RpcConnection, FakeTransport]:
    """Make rpc."""
    transport = FakeTransport()
    rpc = RpcConnection(
        transport=transport,
        notification_handler=lambda method, params: None,
        server_request_handler=None,
        omit_jsonrpc=omit_jsonrpc,
    )
    return rpc, transport


@pytest.mark.asyncio
async def test_request_frame_keeps_jsonrpc_by_default() -> None:
    """Test that request frame keeps jsonrpc by default."""
    rpc, transport = make_rpc(omit_jsonrpc=False)
    task = asyncio.create_task(rpc.request("session/new", {"cwd": "/tmp"}))
    await asyncio.sleep(0)
    rpc.handle_message({"jsonrpc": "2.0", "id": 1, "result": {"sessionId": "s1"}})
    assert await task == {"sessionId": "s1"}
    assert transport.sent[0].get("jsonrpc") == "2.0"


@pytest.mark.asyncio
async def test_request_and_notify_frames_omit_jsonrpc() -> None:
    """Test that request and notify frames omit jsonrpc."""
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
    """Test that server request response omits jsonrpc."""
    transport = FakeTransport()
    rpc = RpcConnection(
        transport=transport,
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
    """Spawn and capture env."""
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

    code = await transport.wait()

    deadline = asyncio.get_running_loop().time() + 5
    while not pieces and asyncio.get_running_loop().time() < deadline:
        await asyncio.sleep(0.05)
    return "".join(pieces) or None, code


@pytest.mark.asyncio
async def test_transport_env_injection_reaches_child() -> None:
    """Test that transport env injection reaches child."""
    value, code = await _spawn_and_capture_env({"BATON_TEST_MARKER": "hello"}, "BATON_TEST_MARKER")
    assert value == "hello"
    assert code == 0


@pytest.mark.asyncio
async def test_oversized_stdout_line_does_not_kill_reader() -> None:
    """Test that oversized stdout line does not kill reader."""
    lines: list[dict] = []
    malformed: list[str] = []
    exited: list[int | None] = []
    script = (
        "import sys; w = sys.stdout.write; "
        "w('x' * (17 * 1024 * 1024) + chr(10));"
        'w(\'{"after": "big"}\' + chr(10));'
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
    """Test that transport env none keeps inherited env."""
    value, code = await _spawn_and_capture_env(None, "BATON_TEST_MARKER_UNSET_BY_TEST")
    assert value == "missing"
    assert code == 0
