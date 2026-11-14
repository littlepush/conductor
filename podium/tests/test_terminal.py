"""/ws/terminal server terminal channel tests (W9 / G9, api.md §16).

Coverage (mapping to the T10 verification checklist):
- the full flow of input / echo / resize (verified with stty size) / exit
  (exit frame + exit code);
- no leftover child processes: after disconnect, process reaping is asserted
  (the pid from the hello frame disappears);
- the global auth matrix: allowed when unconfigured; after configuring a
  token, Bearer / ?token= / Basic are allowed, missing or wrong credentials
  get 401 — consistent with all other external endpoints, no terminal-specific
  restrictions;
- startup without credentials: the startup log contains a terminal-specific
  risk line in addition to the existing "auth disabled" warning;
- concurrency limit: 4 connections by default, the 5th handshake gets 503
  (terminal_limit);
- protocol error shapes: unknown frames / non-string input / invalid resize
  values -> error frames (the connection stays up); ping -> pong;
- output ring buffer dropping oldest: heavy output under a small cap triggers
  the "N oldest bytes dropped" notice line;
- slow-consumer protection: a send stall beyond the timeout disconnects and
  reaps the child process.

Platform: POSIX only; skipped on Windows (the module itself returns 501 on
non-POSIX platforms).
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

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="terminal channel is POSIX only")

USER = "alice"
PASSWORD = "wonderland"
TOKEN = "api-token-0123456789abcdef"


def authed_config(podium_config):
    """Config with both Basic and API Token configured."""
    return replace(podium_config, auth_user=USER, auth_password=PASSWORD, api_token=TOKEN)


async def connect_terminal(pod, *, headers: dict | None = None, params: dict | None = None):
    """Connect to /ws/terminal; on success returns (ws, session, None), on a rejected handshake returns (None, session, status).

    The caller must close the returned ClientSession.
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
    assert msg.type == aiohttp.WSMsgType.TEXT, f"expected a text frame, got {msg.type}"
    return json.loads(msg.data)


async def read_output_until(ws, needle: str, timeout: float = 15.0) -> str:
    """Collect output frames into text until it contains needle (fails on timeout)."""
    collected = ""
    deadline = time.monotonic() + timeout
    while needle not in collected:
        remain = deadline - time.monotonic()
        assert remain > 0, (
            f"timed out waiting for {needle!r} ({len(collected)} characters received)"
        )
        frame = await recv_frame(ws, timeout=remain)
        if frame["frame"] == "output":
            collected += frame["data"]
    return collected


async def recv_error_until(ws, timeout: float = 15.0) -> dict:
    """Read until an error frame (skipping unrelated output frames — shell prompts can interleave at any time)."""
    deadline = time.monotonic() + timeout
    while True:
        remain = deadline - time.monotonic()
        assert remain > 0, "timed out waiting for the error frame"
        frame = await recv_frame(ws, timeout=remain)
        if frame["frame"] == "error":
            return frame


async def wait_pid_gone(pid: int, timeout: float = 10.0) -> None:
    """Poll until the child process is really gone (after the signal is delivered and waitpid reaps it)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return
        await asyncio.sleep(0.05)
    raise AssertionError(f"child process {pid} was not reaped within {timeout}s")


# ---- Full flow: input / echo / resize / exit ----


@pytest.mark.asyncio
async def test_terminal_echo_resize_exit_full_flow(podium_config) -> None:
    """hello -> input echo -> resize takes effect (stty size) -> exit frame + exit code 0."""
    async with running_podium(podium_config) as pod:
        ws, session, fail = await connect_terminal(pod)
        assert fail is None, f"handshake failed: {fail}"
        try:
            hello = await recv_frame(ws)
            assert hello["frame"] == "hello"
            assert hello["protocol"] == 1
            assert isinstance(hello["pid"], int) and hello["pid"] > 0
            pid = hello["pid"]
            os.kill(pid, 0)  # the child process is alive

            # Input / echo (both the pty line echo and the echo output are received)
            await ws.send_str(json.dumps({"frame": "input", "data": "echo t10-marker-42\n"}))
            echoed = await read_output_until(ws, "t10-marker-42")
            assert "echo t10-marker-42" in echoed  # line echo

            # Resize the window and verify: stty size prints "rows cols"
            await ws.send_str(json.dumps({"frame": "resize", "cols": 120, "rows": 40}))
            await ws.send_str(json.dumps({"frame": "input", "data": "stty size\n"}))
            sized = await read_output_until(ws, "40 120")
            assert "40 120" in sized

            # Exit: the exit frame, code 0
            await ws.send_str(json.dumps({"frame": "input", "data": "exit\n"}))
            exit_frame = await recv_frame(ws, timeout=15)
            # The remaining output is drained before the child exits (_drain_remaining_output),
            # so output frames may still precede the exit frame — just receive until exit
            while exit_frame["frame"] != "exit":
                assert exit_frame["frame"] == "output"
                exit_frame = await recv_frame(ws, timeout=15)
            assert exit_frame["code"] == 0
            # The server closes the connection afterwards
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
    """Exit codes are reported faithfully: exit 7 -> 7; killed by a signal -> 128 + the signal number."""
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


# ---- login shell semantics (Issue #5) ----


@pytest.mark.asyncio
async def test_terminal_spawn_is_login_shell(podium_config, monkeypatch) -> None:
    r"""The PTY child process starts as a login shell: $0 carries a leading dash (common across shells).

    A leading dash in argv[0] is the login-shell convention all shells follow (dash(1)
    documents that an argument 0 starting with - is treated as a login shell; bash(1)
    INVOCATION and zsh(1) say the same) — login startup files such as /etc/profile,
    ~/.profile and ~/.zprofile get executed.

    SHELL is pinned to /bin/sh (the one shell POSIX guarantees to exist): the ambient
    SHELL of a CI container is environment-specific (unset, or pointing at shells whose
    login-mode output differs), which the test must not depend on. /bin/sh is bash-as-sh
    on macOS (prints -sh) and dash on Debian (prints -sh) — verified on both.
    """
    monkeypatch.setenv("SHELL", "/bin/sh")
    async with running_podium(podium_config) as pod:
        ws, session, fail = await connect_terminal(pod)
        assert fail is None
        try:
            await recv_frame(ws)  # hello
            # Marker probe: the marker travels with the $0 expansion in one output token,
            # so the assertion does not depend on prompt lines or line-buffering quirks
            # (an exact-line match on bare $0 broke when prompt output interleaved).
            await ws.send_str(json.dumps({"frame": "input", "data": 'printf "M0[%s]\\n" "$0"\n'}))
            collected = ""
            deadline = time.monotonic() + 30
            # The tty echoes the typed command back verbatim (containing the literal
            # `M0[%s]`); only the real execution output renders the expansion, so a
            # match on `M0[-` is inherently immune to the echo — and its presence is
            # exactly the login-shell contract: $0 starts with a dash.
            while "M0[-" not in collected:
                remain = deadline - time.monotonic()
                assert remain > 0, (
                    f"timed out waiting for the login shell $0 (received {collected!r})"
                )
                frame = await recv_frame(ws, timeout=remain)
                if frame["frame"] == "output":
                    collected += frame["data"]
            assert "M0[-" in collected
        finally:
            await ws.close()
            await session.close()


# ---- Child reaping: no leftovers after disconnect ----


@pytest.mark.asyncio
async def test_terminal_child_reaped_on_disconnect(podium_config) -> None:
    """Client disconnect -> reaped via SIGHUP / SIGTERM -> the child disappears and the manager registry is cleared."""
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
        # Unregistration finishes asynchronously in the server event loop: poll until it reaches zero (independent of the reap race)
        deadline = time.monotonic() + 10
        while manager.active_count != 0 and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        assert manager.active_count == 0
        assert manager.child_pids() == []


# ---- Auth matrix (follows the global external policy, no terminal-specific restrictions) ----


@pytest.mark.asyncio
async def test_terminal_no_credentials_allowed(podium_config) -> None:
    """Without credentials configured: the terminal is allowed as usual (same policy as /api and /ws/client)."""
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
        ({"Authorization": "Bearer api-token-0123456789abcdef"}, None, True),  # Bearer correct
        ({"Authorization": "Bearer wrong"}, None, False),  # Bearer wrong
        (None, {"token": "api-token-0123456789abcdef"}, True),  # ?token= correct
        (None, {"token": "wrong"}, False),  # ?token= wrong
        (
            {"Authorization": "Basic " + base64.b64encode(b"alice:wonderland").decode()},
            None,
            True,
        ),  # Basic correct
        (
            {"Authorization": "Basic " + base64.b64encode(b"alice:wrong").decode()},
            None,
            False,
        ),  # Basic wrong password
        (None, None, False),  # credentials configured but none provided
    ],
)
async def test_terminal_auth_matrix(podium_config, headers, params, expected_ok) -> None:
    """Auth matrix: after configuring a token / Basic, the terminal endpoint validates per the global policy."""
    async with running_podium(authed_config(podium_config)) as pod:
        ws, session, fail = await connect_terminal(pod, headers=headers, params=params)
        try:
            if expected_ok:
                assert fail is None, f"expected to be allowed, handshake rejected: {fail}"
                hello = await recv_frame(ws)
                assert hello["frame"] == "hello"
            else:
                assert fail == 401, f"expected 401, got {fail}"
        finally:
            if ws is not None:
                await ws.close()
            await session.close()


# ---- Startup log risk notice ----


@pytest.mark.asyncio
async def test_terminal_risk_warning_logged_without_auth(podium_config, caplog) -> None:
    """Startup without credentials: the terminal-specific risk line appears in addition to the existing "auth disabled" warning."""
    import logging

    with caplog.at_level(logging.WARNING, logger="podium"):
        async with running_podium(podium_config):
            pass
    texts = [record.getMessage() for record in caplog.records]
    assert any("auth is disabled" in text for text in texts), (
        "missing the existing auth-disabled warning"
    )
    assert any(
        "/ws/terminal" in text and "arbitrary command execution" in text for text in texts
    ), "missing the terminal-specific risk notice line"


@pytest.mark.asyncio
async def test_terminal_no_risk_warning_with_auth(podium_config, caplog) -> None:
    """With credentials configured: the terminal risk line does not appear (the risk is already covered by the credentials)."""
    import logging

    with caplog.at_level(logging.WARNING, logger="podium"):
        async with running_podium(authed_config(podium_config)):
            pass
    texts = [record.getMessage() for record in caplog.records]
    assert not any("/ws/terminal" in text for text in texts)


# ---- Concurrency limit ----


@pytest.mark.asyncio
async def test_terminal_concurrency_limit(podium_config, monkeypatch) -> None:
    """4 connections by default: the 5th handshake gets 503 terminal_limit; closing one frees a slot."""
    from podium import terminal as terminal_module

    monkeypatch.setattr(terminal_module, "MAX_TERMINALS", 2)  # a small cap for a fast check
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
            # Closing one connection -> a slot frees up, the new connection succeeds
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


# ---- Protocol error shapes ----


@pytest.mark.asyncio
async def test_terminal_protocol_errors_and_ping(podium_config) -> None:
    """Unknown frames / non-string input / invalid resize -> error frames with the connection kept up; ping -> pong."""
    async with running_podium(podium_config) as pod:
        ws, session, fail = await connect_terminal(pod)
        assert fail is None
        try:
            await recv_frame(ws)  # hello
            # ping -> pong (pong is sent directly, on the same channel as errors; a shell prompt does not jump ahead of this frame)
            await ws.send_str(json.dumps({"frame": "ping"}))
            frame = await recv_frame(ws)
            while frame["frame"] != "pong":
                assert frame["frame"] == "output"  # the shell prompt seen when the connection opens
                frame = await recv_frame(ws)
            assert frame == {"frame": "pong"}
            # Unknown frame
            await ws.send_str(json.dumps({"frame": "whatever"}))
            err = await recv_error_until(ws)
            assert err["code"] == "protocol_error"
            # Non-JSON frame
            await ws.send_str("not-json")
            err = await recv_error_until(ws)
            assert err["code"] == "protocol_error"
            # input data not a string
            await ws.send_str(json.dumps({"frame": "input", "data": 123}))
            err = await recv_error_until(ws)
            assert err["code"] == "protocol_error"
            # Invalid resize values
            await ws.send_str(json.dumps({"frame": "resize", "cols": 0, "rows": 40}))
            err = await recv_error_until(ws)
            assert err["code"] == "protocol_error"
            await ws.send_str(json.dumps({"frame": "resize", "cols": "120", "rows": 40}))
            err = await recv_error_until(ws)
            assert err["code"] == "protocol_error"
            # The connection stays up: echo still works after the error frames
            await ws.send_str(json.dumps({"frame": "input", "data": "echo t10-alive\n"}))
            await read_output_until(ws, "t10-alive")
        finally:
            await ws.close()
            await session.close()


# ---- Output ring buffer drops oldest ----


@pytest.mark.asyncio
async def test_terminal_ring_buffer_drops_oldest(monkeypatch) -> None:
    """Ring buffer over its cap: the oldest frames are dropped and a notice line is appended (the buffer logic tested directly with a small cap).

    _enqueue_output is exercised directly: in the integration path the relative
    speed of the send pump and the child output decides how much the buffer
    accumulates, so the drop timing is not controllable; the buffer truncation
    and the notice line are verified deterministically here (the end-to-end
    forwarding of output frames is covered by the full-flow case).
    """
    from aiohttp import web

    from podium import terminal as terminal_module

    monkeypatch.setattr(terminal_module, "RING_BUFFER_BYTES", 4096)
    session = terminal_module.TerminalSession(web.WebSocketResponse())
    for _ in range(
        10
    ):  # about 10 KB in total (including the whole-frame JSON overhead), over the 4096 cap
        session._enqueue_output("x" * 1000)
    payloads = [json.loads(frame)["data"] for frame in session._outbound]
    notices = [
        data for data in payloads if "dropped the oldest" in data and "bytes of output" in data
    ]
    assert len(notices) >= 1, f"a notice line is expected after drops: {payloads[:3]!r}"
    # The counter and the queue contents use the same accounting: enqueue counts the whole-frame
    # JSON bytes, and the buffer stays under the cap (the slack for an over-limit single frame is bounded by that frame's size)
    assert session._outbound_bytes == sum(len(f.encode("utf-8")) for f in session._outbound)
    assert session._outbound_bytes <= 4096 + 1100
    kept_x = sum(len(data.encode("utf-8")) for data in payloads if set(data) == {"x"})
    # The drop count reported by the notice line is truthful (reported <= actually dropped)
    reported = sum(int(data.split("dropped the oldest ")[1].split(" bytes")[0]) for data in notices)
    assert kept_x + reported <= 10 * len(json.dumps({"frame": "output", "data": "x" * 1000}))


@pytest.mark.asyncio
async def test_terminal_ring_buffer_counter_consistent_through_pump(monkeypatch) -> None:
    """Regression (review 1): counting / dropping / pump deduction use the same accounting; after the send pump the counter returns to zero without going negative.

    The old implementation counted only the data bytes on enqueue while the
    pump deducted the whole-frame JSON bytes, so the counter kept sinking below
    zero as sending went on and the drop protection stopped working; this case
    drives the real _pump_outbound path and verifies the counter matches the
    queue's actual bytes at every moment.
    """
    import contextlib

    from podium import terminal as terminal_module

    monkeypatch.setattr(terminal_module, "RING_BUFFER_BYTES", 4096)
    sent: list[str] = []

    class FakeWs:
        """A fake connection that receives without backpressure: send_str records the frames sent."""

        async def send_str(self, data, compress=None):
            sent.append(data)

    session = terminal_module.TerminalSession(FakeWs())  # type: ignore[arg-type]
    for i in range(20):  # about 11 KB (including frame overhead), triggering drops and notice lines
        session._enqueue_output(f"chunk-{i:02d}-" + "x" * 500)
    # Before the pump starts: the counter matches the queue contents byte for byte
    assert session._outbound_bytes == sum(len(f.encode("utf-8")) for f in session._outbound)
    pump = asyncio.create_task(session._pump_outbound())
    try:
        deadline = time.monotonic() + 10
        while session._outbound and time.monotonic() < deadline:
            await asyncio.sleep(0.02)
        assert not session._outbound, (
            f"the pump did not finish sending: {len(session._outbound)} frames left"
        )
        frames = [json.loads(f) for f in sent]
        assert frames and all(f["frame"] == "output" for f in frames)
        assert any("dropped the oldest" in f["data"] for f in frames), (
            "a drop notice line should be sent"
        )
    finally:
        pump.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await pump
    # After the pump: the counter returns to zero without going negative (under the old accounting it went negative here and drops stopped working)
    assert session._outbound_bytes == 0
    assert session._dropped_bytes == 0


# ---- Slow-consumer protection ----


@pytest.mark.asyncio
async def test_terminal_slow_consumer_stall_disconnect(podium_config, monkeypatch) -> None:
    """A send stall beyond the timeout disconnects and reaps the child process; a client reconnect is a new terminal.

    The aiohttp client transport keeps reading inbound data into memory (it
    does not wait for receive()), so real TCP backpressure cannot be built in a
    test — instead the server's send_str is stubbed into a send stall (every
    frame after hello fails to be written), exercising the same
    "stall -> timeout -> disconnect and reap" path.
    """
    from podium import terminal as terminal_module

    monkeypatch.setattr(terminal_module, "SEND_STALL_SECONDS", 0.5)
    original_send_str = terminal_module.web.WebSocketResponse.send_str
    sent = {"count": 0}

    async def stuck_send_str(self, data, compress=None):
        sent["count"] += 1
        if (
            sent["count"] >= 2
        ):  # hello goes through, every frame after it fails to be written (simulating a stalled peer)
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
            # Wait for the server to disconnect (slow-consumer disconnect, close 1013)
            deadline = time.monotonic() + 15
            closed = False
            while time.monotonic() < deadline and not closed:
                try:
                    msg = await asyncio.wait_for(ws.receive(), timeout=1.0)
                except TimeoutError:
                    continue
                if msg.type != aiohttp.WSMsgType.TEXT:
                    closed = True
            assert closed, "the slow consumer was not disconnected"
            await wait_pid_gone(pid)
            deadline = time.monotonic() + 10
            while manager.active_count != 0 and time.monotonic() < deadline:
                await asyncio.sleep(0.05)
            assert manager.active_count == 0
            # Reconnecting is a new terminal: a new pid, the shell works (the stub only affects the session of the old instance)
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
