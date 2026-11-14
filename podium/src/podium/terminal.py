"""The server terminal channel /ws/terminal (W9 / G9, api.md §16).

A connection creates a pseudo-terminal (PTY) subprocess immediately (`$SHELL`,
defaulting to `/bin/sh`; the working directory is `$HOME`; server-level, not
bound to a session — shared across sessions and not varying with workdir,
consistent with the terminal panel of design draft S2.7).

The frame protocol (aligned with the style of /ws/client):

- C→S `{"frame":"input","data":"…"}`: keystrokes are written into the subprocess; data must be a non-empty
  string (an empty string is ignored as a no-op, no error);
- C→S `{"frame":"resize","cols":N,"rows":M}`: resize the PTY window
  (ioctl TIOCSWINSZ; cols / rows are integers of 1–999);
- C→S `{"frame":"ping"}` -> S→C `{"frame":"pong"}`;
- S→C `{"frame":"hello","version":…,"protocol":1,"pid":…}`: sent as soon as the connection is established
  (pid is the PTY subprocess id, for the client to display and troubleshoot);
- S→C `{"frame":"output","data":…}`: PTY output (forwarded in read-chunk slices);
- S→C `{"frame":"exit","code":N}`: the subprocess exited (the server closes the connection afterwards);
- S→C `{"frame":"error","code":…,"message":…}`: protocol error (the connection stays open,
  same shape as /ws/client).

Auth: no terminal-specific restriction; it follows the global public endpoint
policy — the auth middleware validates /ws/* paths by Basic / Bearer /
`?token=`, and allows everything when no credential is configured (fully
identical to the other /api and /ws endpoints). See the server.py startup
warning for the terminal risk notice when no credential is configured.

Resource management (resource caps, not security restrictions):

- the concurrent terminal connection cap MAX_TERMINALS (default 4); beyond it,
  the WS handshake is rejected (503, error code `terminal_limit`);
- the output ring buffer cap RING_BUFFER_BYTES (default 1 MiB, counted by the
  whole-frame JSON bytes — enqueue / drop-oldest / pump deduction share the
  same reading): beyond it, the earliest output frames are dropped, and a
  notice line is added at the drop position;
- slow-consumer protection (not reusing the subscription queue mechanism of
  /ws/client): a single outbound send failing to write for SEND_STALL_SECONDS
  consecutive seconds (default 30) drops the connection and reaps the
  subprocess — a client reconnect gets a new terminal;
- a connection drop or subprocess exit reaps immediately: close the master fd
  + SIGHUP / SIGTERM, then SIGKILL after REAP_GRACE_SECONDS if still running
  (the last resort), and waitpid reaps with no orphan processes left (the
  close-out approach aligns with the baton supplementary channel: signal
  reap + the fallback kill after a timeout).

The per-frame cap follows the 16 MiB of api.md §1.4 (WS_MAX_MSG_SIZE, same as
/ws/baton and /ws/client): output is forwarded in PTY read-chunk slices and
input is submitted in single requests, both far below the cap in practice; an
over-limit frame is dropped at the transport layer by aiohttp (a form of
protocol error).

Platform: the POSIX (macOS / Linux) standard library pty module; Windows is
out of this phase — the handler answers 501 directly on a non-POSIX platform
(stated explicitly in api.md §16).
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import json
import logging
import os
import signal
import struct
import sys
from collections import deque

from aiohttp import WSMsgType, web

from podium import __version__
from podium.appkeys import KEY_TERMINAL
from podium.ws_shutdown import WS_CLOSE_CODE, WS_CLOSE_REASON, WS_CLOSE_TIMEOUT_SECONDS

if sys.platform == "win32":  # fcntl / termios are POSIX-only; None placeholders on Windows
    fcntl = None  # type: ignore[assignment]
    termios = None  # type: ignore[assignment]
else:
    import fcntl
    import termios

logger = logging.getLogger("podium.terminal")

PROTOCOL_VERSION = 1
# The per-frame cap (api.md §1.4, same as /ws/baton and /ws/client)
WS_MAX_MSG_SIZE = 16 * 1024 * 1024
# The concurrent terminal connection cap (rejected with 503 at the handshake stage beyond it)
MAX_TERMINALS = 4
# The output ring buffer cap (in bytes, counted by the data bytes of pending output frames; drop-oldest beyond it)
RING_BUFFER_BYTES = 1 * 1024 * 1024
# Slow-consumer protection: the seconds of a single outbound send failing to write consecutively before dropping the connection and reaping the subprocess
SEND_STALL_SECONDS = 30.0
# The reap grace: SIGHUP / SIGTERM first, then SIGKILL when still running after REAP_GRACE_SECONDS
REAP_GRACE_SECONDS = 3.0
# A single PTY read chunk (output is forwarded in these slices; actual frames are far below the 16 MiB cap)
PTY_READ_CHUNK = 65536
# The valid window size range of resize
MIN_WINSIZE = 1
MAX_WINSIZE = 999


def register_routes(app: web.Application) -> None:
    """Mount the /ws/terminal route and create the terminal session manager on the app."""
    app[KEY_TERMINAL] = TerminalManager()
    app.router.add_get("/ws/terminal", terminal_handler)


class TerminalManager:
    """The terminal session registry: the concurrency cap judgment and active session queries (for tests and troubleshooting)."""

    def __init__(self, max_terminals: int | None = None) -> None:
        # The default takes the module constant at runtime: tests can monkeypatch MAX_TERMINALS into effect
        self._max = max_terminals if max_terminals is not None else MAX_TERMINALS
        self._active: set[TerminalSession] = set()

    @property
    def max_terminals(self) -> int:
        """The concurrency cap (rejected at the handshake beyond it; shown in the message)."""
        return self._max

    def try_acquire(self, session: TerminalSession) -> bool:
        """Register a new session: False at the cap (the caller rejects the connection)."""
        if len(self._active) >= self._max:
            return False
        self._active.add(session)
        return True

    def release(self, session: TerminalSession) -> None:
        """Deregister the session (the close path must reach this; called in a finally)."""
        self._active.discard(session)

    @property
    def active_count(self) -> int:
        """The number of currently connected terminals."""
        return len(self._active)

    def child_pids(self) -> list[int]:
        """The subprocess ids of the connected terminals (for the process-reap assertions of tests)."""
        return [s.pid for s in self._active if s.pid is not None]

    async def close_all(self) -> None:
        """Actively close every active terminal connection at shutdown (code 1001 Going Away + a readable reason).

        Snapshot the set before iterating: the close makes each handler's finally run
        manager.release(session) concurrently, and iterating the set while it shrinks
        would raise "Set changed size during iteration". Each close is capped at
        WS_CLOSE_TIMEOUT_SECONDS on its own (a slow client's TCP write buffer can
        block the close frame and must not stall the whole round), and all closes run
        concurrently. Exceptions are only counted and logged, never raised
        (on_shutdown requires one failing step not to block the rest).

        Only the WS close happens here: after the disconnect each handler's receive
        loop exits and its existing finally performs session.close() — closing the
        master fd, SIGHUP / SIGTERM, task cancellation — so the PTY subprocess reaping
        is reused as-is and not duplicated here.
        """
        snapshot = list(self._active)
        if not snapshot:
            return

        async def _close_one(session: TerminalSession) -> None:
            async with asyncio.timeout(WS_CLOSE_TIMEOUT_SECONDS):
                await session.ws.close(code=WS_CLOSE_CODE, message=WS_CLOSE_REASON.encode("utf-8"))

        results = await asyncio.gather(*(_close_one(s) for s in snapshot), return_exceptions=True)
        failures = [r for r in results if isinstance(r, BaseException)]
        for failure in failures:
            logger.warning("terminal shutdown close of one connection failed: %r", failure)
        logger.info(
            "terminal shutdown close: %s connection(s) closed, %s failure(s)",
            len(snapshot) - len(failures),
            len(failures),
        )


class _SessionClosed(Exception):
    """The terminal-state signal of a session: a send failure / a slow-consumer timeout / the subprocess already reaped.

    Raised inside the reaping task and the outbound pump within their own
    tasks — the handler catching it is the normal close-out, and close()
    swallows it when taking the task results; it does not count as an
    unretrieved exception.
    """


class TerminalSession:
    """The lifecycle of one terminal connection: the PTY subprocess + bidirectional forwarding + the outbound ring buffer.

    Three event sources: the client receive loop (input / resize / ping), the
    PTY read callback (output), and the waitpid reaping task (exit). All three
    converge into close(), guaranteeing the reap actions (signals + fd close +
    reap) happen exactly once.
    """

    def __init__(self, ws: web.WebSocketResponse) -> None:
        self.ws = ws
        self.pid: int | None = None
        self.master_fd: int | None = None
        # The input buffer pending to be written into the subprocess (a non-blocking fd + add_writer draining)
        self._stdin_pending: deque[bytearray] = deque()
        self._writer_armed = False
        # The outbound ring buffer of pending WS frames (frame JSON strings) and the byte counter — counting,
        # dropping the oldest, and the send pump deduction all count by the whole-frame JSON bytes
        # (the same reading, so the counter is not inflated)
        self._outbound: deque[str] = deque()
        self._outbound_bytes = 0
        self._dropped_bytes = 0
        self._last_frame_is_notice = False
        self._exit_frame_text: str | None = None
        self._outbound_event = asyncio.Event()
        # PTY output is decoded incrementally as UTF-8: multibyte characters are not split across read chunks
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._loop = asyncio.get_running_loop()
        self._closed = False
        self._reap_task: asyncio.Task | None = None
        self._pump_task: asyncio.Task | None = None
        self._kill_tasks: list[asyncio.Task] = []

    # ---- lifecycle ----

    def spawn(self) -> None:
        """Fork the PTY subprocess and start the three event paths (the concurrency cap must be passed before calling)."""
        import pty  # POSIX-only: deferred to runtime (the module does not exist on Windows)
        import warnings

        shell = os.environ.get("SHELL") or "/bin/sh"
        home = os.environ.get("HOME") or "/"
        if not os.path.isdir(home):
            # When $HOME does not exist (e.g. a test isolation environment), fall back to the root directory:
            # the cwd semantics take the "available home", and a missing directory must not prevent the subprocess from starting
            home = "/"
        # The child process only does chdir + execvpe (no breakpoints and no locks after fork); podium is a
        # multithreaded process (baton spawns / executor threads), and 3.12+ emits a deprecation warning for
        # fork at this point — an existing usage of this scenario, ignored in place to keep it from flooding the log
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            pid, master_fd = pty.fork()
        if pid == 0:  # child: only the minimal actions before exec are allowed after fork
            try:
                os.chdir(home)
                env = dict(os.environ)
                env.setdefault("TERM", "xterm-256color")
                # argv[0] with a leading dash = the login shell convention (dash(1) states explicitly that the
                # shell inspects argument 0 and treats a leading - as a login shell; bash(1) INVOCATION and
                # zsh(1) state the same): /etc/profile, ~/.profile, ~/.zprofile and other login startup files
                # are executed, and $PATH matches a system terminal (Issue #5)
                os.execvpe(shell, ["-" + os.path.basename(shell)], env)
            except BaseException:  # pragma: no cover - exit on an exec failure
                os._exit(127)
        # Parent: non-blocking + read callback + reaping task + outbound pump
        os.set_blocking(master_fd, False)
        self.pid = pid
        self.master_fd = master_fd
        self._loop.add_reader(master_fd, self._on_pty_readable)
        self._reap_task = self._loop.create_task(self._reap())
        self._pump_task = self._loop.create_task(self._pump_outbound())

    async def run_client_loop(self) -> None:
        """The client receive loop: input / resize / ping; frame errors send an error frame (the connection stays open)."""
        async for msg in self.ws:
            if msg.type != WSMsgType.TEXT:
                if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.ERROR):
                    break
                continue
            try:
                frame = json.loads(msg.data)
            except (json.JSONDecodeError, TypeError):
                frame = None
            if not isinstance(frame, dict) or not isinstance(frame.get("frame"), str):
                await self._send_error(
                    "protocol_error", "frame is missing the frame field or is not a JSON object"
                )
                continue
            action = frame["frame"]
            if action == "ping":
                await self._send_frame({"frame": "pong"})
            elif action == "input":
                self._handle_input(frame)
            elif action == "resize":
                self._handle_resize(frame)
            else:
                await self._send_error("protocol_error", f"unknown frame: {action}")

    async def close(self) -> None:
        """The unified close-out (idempotent): reap the subprocess, detach callbacks, stop tasks.

        Both the connection-drop path and the subprocess-exit path reach here;
        the reap actions run only once.
        """
        if self._closed:
            return
        self._closed = True
        if self.master_fd is not None:
            with contextlib.suppress(OSError):
                self._loop.remove_reader(self.master_fd)
            self._disarm_writer()
            # Closing the master fd makes the terminal side of the subprocess read EOF
            # (one of the SIGHUP semantics); the signals and the last-resort kill guarantee no orphan processes
            with contextlib.suppress(OSError):
                os.close(self.master_fd)
            self.master_fd = None
        if self.pid is not None:
            self._reap_with_grace(self.pid)
            self.pid = None
        # Take the task results: _SessionClosed is the normal terminal-state signal, swallowed;
        # the kill tasks are cancelled directly (the close-out only sends signals; the reaping belongs to waitpid)
        for task in [self._reap_task, self._pump_task]:
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, _SessionClosed):
                    await task
        for task in self._kill_tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    # ---- C→S ----

    def _handle_input(self, frame: dict) -> None:
        """The input frame: write into the pending-send buffer, drained by the writer callback (an empty string is a no-op)."""
        data = frame.get("data")
        if not isinstance(data, str):
            asyncio.ensure_future(
                self._send_error(
                    "protocol_error", "the data field of an input frame must be a string"
                )
            )
            return
        if not data:
            return
        if self.master_fd is None:
            return
        self._stdin_pending.append(bytearray(data.encode("utf-8")))
        if not self._writer_armed:
            self._writer_armed = True
            self._loop.add_writer(self.master_fd, self._drain_stdin)

    def _drain_stdin(self) -> None:
        """The writer callback: write the PTY master fd non-blockingly, detaching the writer when done."""
        if self.master_fd is None:
            return
        while self._stdin_pending:
            buf = self._stdin_pending[0]
            try:
                n = os.write(self.master_fd, buf)
            except BlockingIOError:
                return  # the kernel buffer is full: keep the writer registered, drain again when writable
            except OSError:
                self._disarm_writer()
                return
            if n <= 0:
                return
            del buf[:n]
            if not buf:
                self._stdin_pending.popleft()
        self._disarm_writer()

    def _disarm_writer(self) -> None:
        """Detach the writer callback and clear the input buffer (the close-out when the subprocess is no longer writable)."""
        if self._writer_armed and self.master_fd is not None:
            with contextlib.suppress(OSError):
                self._loop.remove_writer(self.master_fd)
        self._writer_armed = False
        self._stdin_pending.clear()

    def _handle_resize(self, frame: dict) -> None:
        """The resize frame: ioctl TIOCSWINSZ to resize the PTY window."""
        cols, rows = frame.get("cols"), frame.get("rows")
        valid = (
            isinstance(cols, int)
            and isinstance(rows, int)
            and not isinstance(cols, bool)
            and not isinstance(rows, bool)
            and MIN_WINSIZE <= cols <= MAX_WINSIZE
            and MIN_WINSIZE <= rows <= MAX_WINSIZE
        )
        if not valid:
            asyncio.ensure_future(
                self._send_error(
                    "protocol_error", "cols / rows of a resize frame must be integers in 1-999"
                )
            )
            return
        if self.master_fd is None or fcntl is None:
            return
        winsize = struct.pack("HHHH", rows, cols, 0, 0)
        with contextlib.suppress(OSError):
            fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ, winsize)

    # ---- S→C ----

    def _on_pty_readable(self) -> None:
        """The read callback: drain the readable data of the PTY master fd this round, decode it, and enqueue it into the outbound ring buffer."""
        if self.master_fd is None:
            return
        while True:
            try:
                chunk = os.read(self.master_fd, PTY_READ_CHUNK)
            except BlockingIOError:
                return
            except OSError:
                chunk = b""
            if not chunk:
                # EOF: the subprocess is about to exit (the exit frame is sent uniformly by the reaping task); detach the read callback
                with contextlib.suppress(OSError):
                    self._loop.remove_reader(self.master_fd)
                return
            text = self._decoder.decode(chunk)
            if text:
                self._enqueue_output(text)

    def _enqueue_frame(self, frame_text: str) -> None:
        """Enqueue a frame and count it into the buffer by the whole-frame JSON bytes (drop-oldest and the send pump deduction share the same reading)."""
        self._outbound.append(frame_text)
        self._outbound_bytes += len(frame_text.encode("utf-8"))
        self._outbound_event.set()

    def _enqueue_output(self, text: str) -> None:
        """The outbound ring buffer: drop the earliest frames beyond the cap and add a notice line at the drop position.

        The counting is by the whole-frame JSON bytes (the same reading as
        drop-oldest and the send pump deduction). The drop notice line guards
        against back-to-back bursts: _last_frame_is_notice only guarantees at
        least one data frame between two notices — a data frame resets it on
        enqueue, allowing another notice on the next drop round.
        """
        frame_text = json.dumps({"frame": "output", "data": text}, ensure_ascii=False)
        data_len = len(frame_text.encode("utf-8"))
        while self._outbound and self._outbound_bytes + data_len > RING_BUFFER_BYTES:
            oldest = self._outbound.popleft()
            self._outbound_bytes -= len(oldest.encode("utf-8"))
            self._dropped_bytes += len(oldest.encode("utf-8"))
        # When a single frame is larger than the cap itself (in practice a 64 KiB read chunk is far below 1 MiB; only
        # triggerable with a small cap in tests): after all old frames are dropped, the large frame is still enqueued
        # whole, bounded by the single frame
        if self._dropped_bytes and not self._last_frame_is_notice:
            if RING_BUFFER_BYTES >= 1024 * 1024:
                limit_desc = f"{RING_BUFFER_BYTES // (1024 * 1024)} MiB"
            else:
                limit_desc = f"{RING_BUFFER_BYTES} bytes"
            notice = (
                f"[podium] terminal output buffer exceeded {limit_desc}, "
                f"dropped the oldest {self._dropped_bytes} bytes of output"
            )
            notice_text = json.dumps({"frame": "output", "data": notice}, ensure_ascii=False)
            self._outbound.append(notice_text)
            self._outbound_bytes += len(notice_text.encode("utf-8"))
            self._last_frame_is_notice = True
            self._dropped_bytes = 0
        self._enqueue_frame(frame_text)
        self._last_frame_is_notice = False

    async def _pump_outbound(self) -> None:
        """The outbound pump: send the outbound buffer in order; a consecutive SEND_STALL_SECONDS write failure -> drop and reap.

        The exit frame is sent through the same queue as ordinary frames — after
        the exit is sent, the connection closes (the exit strictly sits behind
        all output / notice lines, not jumping the queue under backpressure).
        """
        try:
            while True:
                while self._outbound:
                    frame_text = self._outbound[0]
                    await asyncio.wait_for(self.ws.send_str(frame_text), timeout=SEND_STALL_SECONDS)
                    self._outbound.popleft()
                    self._outbound_bytes -= len(frame_text.encode("utf-8"))
                    if self._exit_frame_text is not None and frame_text == self._exit_frame_text:
                        with contextlib.suppress(Exception):
                            await self.ws.close()
                        raise _SessionClosed
                self._outbound_event.clear()
                await self._outbound_event.wait()
        except (TimeoutError, ConnectionError, OSError):
            # A slow consumer / the connection already dropped: close the connection and let the handler go down the unified close-out (drop and reap the subprocess)
            logger.info(
                "terminal connection stalled or dropped, reaping the corresponding PTY subprocess"
            )
            with contextlib.suppress(Exception):
                await self.ws.close(code=1013)
            raise _SessionClosed from None

    async def _send_frame(self, frame: dict) -> None:
        """Send one frame directly (hello / pong / error; not through the ring buffer)."""
        await self.ws.send_str(json.dumps(frame, ensure_ascii=False))

    async def _send_error(self, code: str, message: str) -> None:
        with contextlib.suppress(ConnectionError, OSError):
            await self._send_frame({"frame": "error", "code": code, "message": message})

    # ---- subprocess reaping ----

    async def _reap(self) -> None:
        """The reaping task: the blocking waitpid runs in the thread executor; after the subprocess exits, send the exit frame.

        Before exiting, drain the residual output in the PTY first (when
        waitpid returns, the subprocess is already dead and the remaining data
        in the buffer is readable at once); the exit frame enters the same
        outbound queue as the output and is sent in order by the pump — under
        backpressure the exit also strictly sits behind all output, and the
        pump closes the connection after sending the exit, closing out the
        reaping task.
        """
        assert self.pid is not None
        pid = self.pid
        loop = asyncio.get_running_loop()
        _, status = await loop.run_in_executor(None, os.waitpid, pid, 0)
        self._drain_remaining_output()
        code = os.waitstatus_to_exitcode(status)
        if (
            code < 0
        ):  # terminated by a signal: report 128 + the signal number per the shell convention
            code = 128 + (-code)
        self._exit_frame_text = json.dumps({"frame": "exit", "code": code})
        self._enqueue_frame(self._exit_frame_text)
        if self._pump_task is not None:
            # Wait for the pump to finish sending the exit frame (same queue as the output, including the backpressure wait) before closing out
            await self._pump_task
        raise _SessionClosed

    def _drain_remaining_output(self) -> None:
        """The final drain before reaping: read non-blockingly to EOF and add the residual output into the ring buffer."""
        if self.master_fd is None:
            return
        while True:
            try:
                chunk = os.read(self.master_fd, PTY_READ_CHUNK)
            except (BlockingIOError, OSError):
                return
            if not chunk:
                return
            text = self._decoder.decode(chunk)
            if text:
                self._enqueue_output(text)

    def _reap_with_grace(self, pid: int) -> None:
        """The connection-drop-side reap: SIGHUP + SIGTERM, then SIGKILL after the grace period.

        The reaping is still done by the waitpid of the _reap task (waitpid
        exists only there in the whole process); SIGKILL is the last resort,
        preventing a signal-blocking shell from deadlocking the reap.
        """
        self._kill_tasks.append(self._loop.create_task(self._kill_with_grace(pid)))

    @staticmethod
    async def _kill_with_grace(pid: int) -> None:
        for sig in (signal.SIGHUP, signal.SIGTERM):
            with contextlib.suppress(OSError):
                os.kill(pid, sig)
        await asyncio.sleep(REAP_GRACE_SECONDS)
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)


async def terminal_handler(request: web.Request) -> web.StreamResponse:
    """The /ws/terminal entry: the concurrency cap -> fork the PTY -> hello -> bidirectional forwarding.

    Auth is not done here: the auth middleware has already validated /ws/*
    paths per the global public policy.
    """
    manager: TerminalManager = request.app[KEY_TERMINAL]
    if sys.platform == "win32" or not hasattr(os, "fork"):
        return web.json_response(
            {
                "error": {
                    "code": "not_implemented",
                    "message": "the terminal channel supports POSIX platforms only (macOS / Linux)",
                }
            },
            status=501,
        )
    session = TerminalSession(web.WebSocketResponse(max_msg_size=WS_MAX_MSG_SIZE))
    if not manager.try_acquire(session):
        return web.json_response(
            {
                "error": {
                    "code": "terminal_limit",
                    "message": f"concurrent terminal connections reached the limit ({manager.max_terminals}), close other terminals and try again",
                }
            },
            status=503,
        )
    try:
        try:
            session.spawn()
        except OSError:
            manager.release(session)
            logger.exception("failed to create the terminal subprocess")
            return web.json_response(
                {
                    "error": {
                        "code": "internal_error",
                        "message": "failed to create the terminal subprocess",
                    }
                },
                status=500,
            )
        ws = session.ws
        await ws.prepare(request)
        await session._send_frame(
            {
                "frame": "hello",
                "version": __version__,
                "protocol": PROTOCOL_VERSION,
                "pid": session.pid,
            }
        )
        try:
            await session.run_client_loop()
        except _SessionClosed:
            # The outbound pump / the reaping task reached the terminal state first (a slow-consumer drop or a subprocess exit);
            # the receive loop exits quietly here
            pass
        finally:
            await session.close()
    finally:
        manager.release(session)
    return session.ws
