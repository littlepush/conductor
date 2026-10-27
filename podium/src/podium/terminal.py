"""服务器终端通道 /ws/terminal（W9 / G9，api.md §16）。

连接即创建伪终端（PTY）子进程（`$SHELL`，缺省 `/bin/sh`；工作目录
`$HOME`；服务器级，不绑定会话——跨会话共享、不随 workdir 变化，与设计稿
S2.7 终端面板一致）。

帧协议（对齐 /ws/client 的风格）：

- C→S `{"frame":"input","data":"…"}`：按键写入子进程；data 必须是非空
  字符串（空串按 no-op 忽略，不报错）；
- C→S `{"frame":"resize","cols":N,"rows":M}`：调整 PTY 窗口尺寸
  （ioctl TIOCSWINSZ；cols / rows 为 1–999 的整数）；
- C→S `{"frame":"ping"}` → S→C `{"frame":"pong"}`；
- S→C `{"frame":"hello","version":…,"protocol":1,"pid":…}`：连接建立即发
  （pid 为 PTY 子进程号，供客户端展示与排障）；
- S→C `{"frame":"output","data":…}`：PTY 输出（按读取块分片转发）；
- S→C `{"frame":"exit","code":N}`：子进程退出（随后服务端关连接）；
- S→C `{"frame":"error","code":…,"message":…}`：协议错误（连接保持，
  形态同 /ws/client）。

鉴权：不做终端专属限制，跟随全局对外端点策略——auth 中间件对 /ws/*
路径按 Basic / Bearer / `?token=` 校验，未配置凭证则放行（与其他 /api、
/ws 端点完全一致）。未配置凭证时的终端风险提示见 server.py 启动警告。

资源管理（资源上限，非安全限制）：

- 并发终端连接上限 MAX_TERMINALS（缺省 4），超出在 WS 握手阶段拒绝
  （503，错误码 `terminal_limit`）；
- 输出环形缓冲上限 RING_BUFFER_BYTES（缺省 1 MiB，按整帧 JSON 字节
  计——入队 / 丢旧 / 泵扣减同一口径）：超限丢弃最早的输出帧，并在丢弃
  位置补一行提示；
- 慢消费者保护（不复用 /ws/client 的订阅队列机制）：单次出站发送连续
  SEND_STALL_SECONDS（缺省 30 秒）未能写出即断开并回收子进程——
  客户端重连即新终端；
- 连接断开或子进程退出即回收：关主 fd + SIGHUP / SIGTERM，宽限
  REAP_GRACE_SECONDS 后仍未退出则 SIGKILL（最后手段），waitpid 收尸
  不留孤儿进程（收尾做法对齐 baton 补充通道：信号回收 + 超时后备用 kill）。

单帧上限适用 api.md §1.4 的 16 MiB（WS_MAX_MSG_SIZE，与 /ws/baton、
/ws/client 一致）：output 按 PTY 读取块分片转发、input 单次提交，实际
远小于上限；超限帧 aiohttp 在传输层断开（协议错误的一种形态）。

平台：POSIX（macOS / Linux）标准库 pty 模块；Windows 不在本期——
handler 对非 POSIX 平台直接返回 501（api.md §16 有明示）。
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

if sys.platform == "win32":  # fcntl / termios 仅 POSIX 有，Windows 占位 None
    fcntl = None  # type: ignore[assignment]
    termios = None  # type: ignore[assignment]
else:
    import fcntl
    import termios

logger = logging.getLogger("podium.terminal")

PROTOCOL_VERSION = 1
# 单帧上限（api.md §1.4，与 /ws/baton、/ws/client 一致）
WS_MAX_MSG_SIZE = 16 * 1024 * 1024
# 并发终端连接上限（超出在握手阶段 503 拒绝）
MAX_TERMINALS = 4
# 输出环形缓冲上限（字节，按待发 output 帧的 data 字节计；超限丢旧）
RING_BUFFER_BYTES = 1 * 1024 * 1024
# 慢消费者保护：单次出站发送连续未能写出的秒数，超时断开并回收子进程
SEND_STALL_SECONDS = 30.0
# 回收宽限：SIGHUP / SIGTERM 之后 REAP_GRACE_SECONDS 仍未退出 → SIGKILL
REAP_GRACE_SECONDS = 3.0
# PTY 单次读取块（output 按此分片转发，实际帧远小于 16 MiB 上限）
PTY_READ_CHUNK = 65536
# resize 的合法窗口尺寸范围
MIN_WINSIZE = 1
MAX_WINSIZE = 999


def register_routes(app: web.Application) -> None:
    """挂 /ws/terminal 路由，并在 app 上建终端会话管理器。"""
    app[KEY_TERMINAL] = TerminalManager()
    app.router.add_get("/ws/terminal", terminal_handler)


class TerminalManager:
    """终端会话登记处：并发上限判定与活动会话查询（测试与排障用）。"""

    def __init__(self, max_terminals: int | None = None) -> None:
        # 缺省值在运行期取模块常量：测试可 monkeypatch MAX_TERMINALS 生效
        self._max = max_terminals if max_terminals is not None else MAX_TERMINALS
        self._active: set[TerminalSession] = set()

    @property
    def max_terminals(self) -> int:
        """并发上限（超出即握手拒绝，消息里展示用）。"""
        return self._max

    def try_acquire(self, session: TerminalSession) -> bool:
        """登记新会话：达上限返回 False（调用方拒绝连接）。"""
        if len(self._active) >= self._max:
            return False
        self._active.add(session)
        return True

    def release(self, session: TerminalSession) -> None:
        """注销会话（关闭路径必须走到，finally 里调用）。"""
        self._active.discard(session)

    @property
    def active_count(self) -> int:
        """当前在连的终端数。"""
        return len(self._active)

    def child_pids(self) -> list[int]:
        """在连终端的子进程号列表（测试断言进程回收用）。"""
        return [s.pid for s in self._active if s.pid is not None]


class _SessionClosed(Exception):
    """会话终态信号：发送失败 / 慢消费者超时 / 子进程已回收。

    由收尸任务与出站泵在各自任务内抛出——handler 捕获它是正常收尾，
    close() 里取任务结果时吞掉它，不算未取回的异常。
    """


class TerminalSession:
    """一条终端连接的生命周期：PTY 子进程 + 双向转发 + 出站环形缓冲。

    事件来源三路：客户端收循环（input / resize / ping）、PTY 读回调
    （output）、waitpid 收尸任务（exit）。三路都收敛到 close()，保证
    回收动作（信号 + 关 fd + 收尸）恰好做一次。
    """

    def __init__(self, ws: web.WebSocketResponse) -> None:
        self.ws = ws
        self.pid: int | None = None
        self.master_fd: int | None = None
        # 待写子进程的输入缓冲（非阻塞 fd + add_writer 排空）
        self._stdin_pending: deque[bytearray] = deque()
        self._writer_armed = False
        # 待发 WS 的出站环形缓冲（帧 JSON 字符串）与字节计数——计数、
        # 丢旧、发送泵扣减统一按整帧 JSON 字节（同一口径，计数器才不虚）
        self._outbound: deque[str] = deque()
        self._outbound_bytes = 0
        self._dropped_bytes = 0
        self._last_frame_is_notice = False
        self._exit_frame_text: str | None = None
        self._outbound_event = asyncio.Event()
        # PTY 输出按 UTF-8 增量解码：多字节字符跨读取块不拆碎
        self._decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self._loop = asyncio.get_running_loop()
        self._closed = False
        self._reap_task: asyncio.Task | None = None
        self._pump_task: asyncio.Task | None = None
        self._kill_tasks: list[asyncio.Task] = []

    # ---- 生命周期 ----

    def spawn(self) -> None:
        """fork PTY 子进程并启动三路事件（调用前必须先过并发上限）。"""
        import pty  # POSIX 专属：延迟到运行时（Windows 不装该模块）
        import warnings

        shell = os.environ.get("SHELL") or "/bin/sh"
        home = os.environ.get("HOME") or "/"
        if not os.path.isdir(home):
            # $HOME 不存在（如测试隔离环境）时退回根目录：cwd 语义取
            # 「可用 home」，不能因为目录缺失让子进程起不来
            home = "/"
        # 子进程只做 chdir + execvpe（fork 后不打断点不碰锁），podium 是
        # 多线程进程（baton spawn / 执行器线程），3.12+ 对此时 fork 会发
        # 弃用警告——属本场景的既有用法，就地忽略不让它刷屏日志
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            pid, master_fd = pty.fork()
        if pid == 0:  # 子进程：fork 之后只许做 exec 前的最小动作
            try:
                os.chdir(home)
                env = dict(os.environ)
                env.setdefault("TERM", "xterm-256color")
                # argv[0] 带前导横杠 = login shell 约定（dash(1) 明述 shell
                # 检查参数 0，以 - 开头视为 login shell；bash(1) INVOCATION、
                # zsh(1) 同述）：/etc/profile、~/.profile、~/.zprofile 等
                # 登录启动文件会执行，$PATH 与系统终端一致（Issue #5）
                os.execvpe(shell, ["-" + os.path.basename(shell)], env)
            except BaseException:  # pragma: no cover - exec 失败即退出
                os._exit(127)
        # 父进程：非阻塞 + 读回调 + 收尸任务 + 出站泵
        os.set_blocking(master_fd, False)
        self.pid = pid
        self.master_fd = master_fd
        self._loop.add_reader(master_fd, self._on_pty_readable)
        self._reap_task = self._loop.create_task(self._reap())
        self._pump_task = self._loop.create_task(self._pump_outbound())

    async def run_client_loop(self) -> None:
        """客户端收循环：input / resize / ping；帧错误发 error 帧（连接保持）。"""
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
                await self._send_error("protocol_error", "帧缺少 frame 字段或不是 JSON 对象")
                continue
            action = frame["frame"]
            if action == "ping":
                await self._send_frame({"frame": "pong"})
            elif action == "input":
                self._handle_input(frame)
            elif action == "resize":
                self._handle_resize(frame)
            else:
                await self._send_error("protocol_error", f"未知帧：{action}")

    async def close(self) -> None:
        """统一收尾（幂等）：回收子进程、摘回调、停任务。

        连接断开与子进程退出两条路径都会走到这里；回收动作只做一次。
        """
        if self._closed:
            return
        self._closed = True
        if self.master_fd is not None:
            with contextlib.suppress(OSError):
                self._loop.remove_reader(self.master_fd)
            self._disarm_writer()
            # 关主 fd 会让子进程的终端侧读到 EOF（等价 SIGHUP 语义之一），
            # 信号与最后手段的 kill 保证不留下孤儿进程
            with contextlib.suppress(OSError):
                os.close(self.master_fd)
            self.master_fd = None
        if self.pid is not None:
            self._reap_with_grace(self.pid)
            self.pid = None
        # 取回任务结果：_SessionClosed 是正常终态信号，吞掉；
        # kill 任务直接取消（回收只负责发信号，收尸归 waitpid）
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
        """input 帧：写入待发送缓冲，由 writer 回调排空（空串按 no-op）。"""
        data = frame.get("data")
        if not isinstance(data, str):
            asyncio.ensure_future(
                self._send_error("protocol_error", "input 帧的 data 必须是字符串")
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
        """writer 回调：非阻塞写 PTY 主 fd，写完摘 writer。"""
        if self.master_fd is None:
            return
        while self._stdin_pending:
            buf = self._stdin_pending[0]
            try:
                n = os.write(self.master_fd, buf)
            except BlockingIOError:
                return  # 内核缓冲满：保持 writer 注册，下轮可写再排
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
        """摘 writer 回调并清空输入缓冲（子进程已不可写时的收尾）。"""
        if self._writer_armed and self.master_fd is not None:
            with contextlib.suppress(OSError):
                self._loop.remove_writer(self.master_fd)
        self._writer_armed = False
        self._stdin_pending.clear()

    def _handle_resize(self, frame: dict) -> None:
        """resize 帧：ioctl TIOCSWINSZ 调整 PTY 窗口尺寸。"""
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
                self._send_error("protocol_error", "resize 帧的 cols / rows 必须是 1–999 的整数")
            )
            return
        if self.master_fd is None or fcntl is None:
            return
        winsize = struct.pack("HHHH", rows, cols, 0, 0)
        with contextlib.suppress(OSError):
            fcntl.ioctl(self.master_fd, termios.TIOCSWINSZ, winsize)

    # ---- S→C ----

    def _on_pty_readable(self) -> None:
        """读回调：排空 PTY 主 fd 本次可读数据，解码后入出站环形缓冲。"""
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
                # EOF：子进程即将退出（exit 帧由收尸任务统一发），摘掉读回调
                with contextlib.suppress(OSError):
                    self._loop.remove_reader(self.master_fd)
                return
            text = self._decoder.decode(chunk)
            if text:
                self._enqueue_output(text)

    def _enqueue_frame(self, frame_text: str) -> None:
        """帧入队并按整帧 JSON 字节计入缓冲（丢旧与发送泵扣减同口径）。"""
        self._outbound.append(frame_text)
        self._outbound_bytes += len(frame_text.encode("utf-8"))
        self._outbound_event.set()

    def _enqueue_output(self, text: str) -> None:
        """出站环形缓冲：超限丢弃最早的帧并在丢弃位置补提示行。

        计数按整帧 JSON 字节（与丢旧、发送泵扣减同一口径）。丢旧提示行
        防背靠背连发：_last_frame_is_notice 只保证两次提示之间至少隔
        一个数据帧——数据帧入队即复位，下一轮丢旧事件允许再提示。
        """
        frame_text = json.dumps({"frame": "output", "data": text}, ensure_ascii=False)
        data_len = len(frame_text.encode("utf-8"))
        while self._outbound and self._outbound_bytes + data_len > RING_BUFFER_BYTES:
            oldest = self._outbound.popleft()
            self._outbound_bytes -= len(oldest.encode("utf-8"))
            self._dropped_bytes += len(oldest.encode("utf-8"))
        # 单帧本身大于上限时（实际读取块 64 KiB 远小于 1 MiB，仅小上限
        # 测试场景可触发）：旧帧丢光后该大帧仍整体入队，超出量以单帧为界
        if self._dropped_bytes and not self._last_frame_is_notice:
            if RING_BUFFER_BYTES >= 1024 * 1024:
                limit_desc = f"{RING_BUFFER_BYTES // (1024 * 1024)} MiB"
            else:
                limit_desc = f"{RING_BUFFER_BYTES} 字节"
            notice = (
                f"[podium] 终端输出缓冲超过 {limit_desc}，"
                f"已丢弃最早的 {self._dropped_bytes} 字节输出"
            )
            notice_text = json.dumps({"frame": "output", "data": notice}, ensure_ascii=False)
            self._outbound.append(notice_text)
            self._outbound_bytes += len(notice_text.encode("utf-8"))
            self._last_frame_is_notice = True
            self._dropped_bytes = 0
        self._enqueue_frame(frame_text)
        self._last_frame_is_notice = False

    async def _pump_outbound(self) -> None:
        """出站泵：顺序发出站缓冲；连续 SEND_STALL_SECONDS 写不出 → 断开回收。

        exit 帧与普通帧同队列发出——发出 exit 后即关连接（exit 严格
        排在全部 output / 提示行之后，背压场景不跳队）。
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
            # 慢消费者 / 连接已断：关闭连接，让 handler 走统一收尾（断开并回收子进程）
            logger.info("终端连接发送停滞或已断开，回收对应 PTY 子进程")
            with contextlib.suppress(Exception):
                await self.ws.close(code=1013)
            raise _SessionClosed from None

    async def _send_frame(self, frame: dict) -> None:
        """直接发送一帧（hello / pong / error；不进环形缓冲）。"""
        await self.ws.send_str(json.dumps(frame, ensure_ascii=False))

    async def _send_error(self, code: str, message: str) -> None:
        with contextlib.suppress(ConnectionError, OSError):
            await self._send_frame({"frame": "error", "code": code, "message": message})

    # ---- 子进程回收 ----

    async def _reap(self) -> None:
        """收尸任务：阻塞 waitpid 放线程执行器；子进程退出后发 exit 帧。

        退出前先把 PTY 里残留的输出排空（waitpid 返回时子进程已死，缓冲
        里剩余数据一次性可读完）；exit 帧与 output 进同一出站队列、由
        发送泵按序发出——背压场景下 exit 也严格排在全部 output 之后，
        泵发完 exit 自行关连接，收尸任务随之收尾。
        """
        assert self.pid is not None
        pid = self.pid
        loop = asyncio.get_running_loop()
        _, status = await loop.run_in_executor(None, os.waitpid, pid, 0)
        self._drain_remaining_output()
        code = os.waitstatus_to_exitcode(status)
        if code < 0:  # 被信号终止：按 shell 惯例报 128 + 信号号
            code = 128 + (-code)
        self._exit_frame_text = json.dumps({"frame": "exit", "code": code})
        self._enqueue_frame(self._exit_frame_text)
        if self._pump_task is not None:
            # 等泵发完 exit 帧（与 output 同队列，含背压等待）再收尾
            await self._pump_task
        raise _SessionClosed

    def _drain_remaining_output(self) -> None:
        """收尸前最后排空：非阻塞读到 EOF，把残留输出补进环形缓冲。"""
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
        """连接断开侧的回收：SIGHUP + SIGTERM，宽限后仍不退出则 SIGKILL。

        收尸仍由 _reap 任务的 waitpid 完成（全进程 waitpid 只此一处）；
        SIGKILL 是最后手段：防 shell 屏蔽信号后回收卡死。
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
    """/ws/terminal 入口：并发上限 → fork PTY → hello → 双向转发。

    鉴权不在这里做：auth 中间件对 /ws/* 已按全局对外策略校验完毕。
    """
    manager: TerminalManager = request.app[KEY_TERMINAL]
    if sys.platform == "win32" or not hasattr(os, "fork"):
        return web.json_response(
            {
                "error": {
                    "code": "not_implemented",
                    "message": "终端通道仅支持 POSIX 平台（macOS / Linux）",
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
                    "message": f"并发终端连接已达上限（{manager.max_terminals}），请关闭其他终端后重试",
                }
            },
            status=503,
        )
    try:
        try:
            session.spawn()
        except OSError:
            manager.release(session)
            logger.exception("终端子进程创建失败")
            return web.json_response(
                {"error": {"code": "internal_error", "message": "终端子进程创建失败"}},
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
            # 出站泵 / 收尸任务先走到终态（慢消费者断开或子进程退出），
            # 收循环这里安静退出
            pass
        finally:
            await session.close()
    finally:
        manager.release(session)
    return session.ws
