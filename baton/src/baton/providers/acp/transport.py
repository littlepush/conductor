"""ACP 传输层：子进程 + stdio 换行分隔 JSON-RPC。

纯协议层，不理解任何业务语义：
- 负责把 agent 子进程 spawn 起来，stdin 写行、stdout 读行；
- 坏 JSON 行（恶意样本）不炸进程：原样交给 on_malformed 回调；
- 超过单行读入上限的行丢弃后回调 on_overlong（合法应答被丢时上层要能
  当场失败挂起请求，Issue #289）；
- stderr 收进环形缓冲，供排障（不刷屏）；
- 进程退出时回调 on_exit，上层据此收尾。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
from collections import deque
from collections.abc import Callable

from baton.turn import _preexec_set_pdeathsig

# stderr 环形缓冲行数上限：只留最近日志，防失控
_STDERR_MAX_LINES = 200

# 单行读入上限（字节）：agent 走「一行一条 JSON-RPC」的帧形态，resume 的
# 历史回放、大工具结果都可能远超 asyncio 缺省的 64 KiB 行上限——超限时
# readline 会抛 ValueError，不接住就炸掉读任务、整个会话跟着断。取值与
# 协议 WS 单帧上限（16 MiB）同量级。
_STDIO_LINE_LIMIT = 16 * 1024 * 1024


class AgentTransport:
    """agent 子进程的行帧通道。"""

    def __init__(
        self,
        command: str,
        args: list[str],
        cwd: str,
        on_line: Callable[[dict], None],
        on_malformed: Callable[[str], None],
        on_exit: Callable[[int | None], None],
        env: dict[str, str] | None = None,
        on_overlong: Callable[[int], None] | None = None,
    ) -> None:
        self._command = command
        self._args = args
        self._cwd = cwd
        self._on_line = on_line
        self._on_malformed = on_malformed
        self._on_exit = on_exit
        # 超长 stdout 行被丢弃时回调（入参为单行读入上限字节数）。合法 RPC
        # 应答被丢弃后等待方必须立即失败（Issue #289），是否致命由上层判断；
        # None = 维持旧语义（记排障尾巴后继续读），metadata 探测等短连接用。
        self._on_overlong = on_overlong
        # 追加注入的环境变量（在继承环境之上覆盖同名键）。None = 纯继承；
        # zcode 需要 provider 表两个环境变量才能完成启动，由 provider 层算好传入。
        self._env = env
        self._process: asyncio.subprocess.Process | None = None
        self._reader_task: asyncio.Task | None = None
        self.stderr_tail: deque[str] = deque(maxlen=_STDERR_MAX_LINES)

    @property
    def argv(self) -> list[str]:
        """完整启动命令行（排障展示用）。"""
        return [self._command, *self._args]

    async def start(self) -> None:
        """spawn agent 子进程并开始读 stdout。

        PDEATHSIG 双保险（内核侧）：preexec 为 agent 注册 PR_SET_PDEATHSIG(SIGTERM)——
        baton 无论以何种方式死亡（含 os._exit 跳过清理），内核都会终止 agent，不留孤儿。
        """
        spawn_env = {**os.environ, **self._env} if self._env else None
        self._process = await asyncio.create_subprocess_exec(
            self._command,
            *self._args,
            cwd=self._cwd,
            env=spawn_env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=_STDIO_LINE_LIMIT,
            preexec_fn=_preexec_set_pdeathsig,
        )
        self._reader_task = asyncio.get_running_loop().create_task(self._read_stdout())
        asyncio.get_running_loop().create_task(self._drain_stderr())

    async def send(self, message: dict) -> None:
        """把一条 JSON-RPC 消息写成一行。进程不在了就抛连接错误。"""
        process = self._process
        if process is None or process.stdin is None:
            raise ConnectionError("the agent subprocess has not started")
        line = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
        try:
            process.stdin.write((line + "\n").encode("utf-8"))
            await process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError) as exc:
            raise ConnectionError(f"the agent subprocess pipe is broken: {exc}") from exc

    async def wait(self) -> int | None:
        """等子进程退出，返回退出码。"""
        process = self._process
        if process is None:
            return None
        return await process.wait()

    async def stop(self) -> None:
        """终止子进程并收尾读任务。"""
        process = self._process
        if process is None:
            return
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except TimeoutError:
                process.kill()
                await process.wait()
        if self._reader_task is not None:
            self._reader_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._reader_task
            self._reader_task = None

    def kill_child(self) -> None:
        """同步立即终止 agent 子进程（父死路径专用，无优雅窗口、无等待）。

        场景：server（父）死亡 → baton 即将退出——没有事件循环可跑 async 清理，
        直接 SIGKILL agent；spawn 时的 PDEATHSIG 作内核级兜底。
        """
        process = self._process
        if process is not None and process.returncode is None:
            process.kill()

    async def _read_stdout(self) -> None:
        """逐行读 stdout：合法 JSON 交 on_line，坏行交 on_malformed，不炸不丢。"""
        process = self._process
        assert process is not None and process.stdout is not None
        try:
            while True:
                try:
                    raw = await process.stdout.readline()
                except ValueError:
                    # 单行超过读入上限：丢掉这条超长行继续读，不炸读任务
                    # （readline 的内部缓冲会把超长行按限值切片逐次吐出，
                    # 循环若干次后自然对齐到下一行）。被丢的可能是一条合法
                    # RPC 应答，回调上层决定是否致命（Issue #289）。
                    self.stderr_tail.append(
                        "[baton:transport] an over-long stdout line was discarded"
                    )
                    if self._on_overlong is not None:
                        self._on_overlong(_STDIO_LINE_LIMIT)
                    continue
                if not raw:
                    break
                text = raw.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    message = json.loads(text)
                except json.JSONDecodeError:
                    self._on_malformed(text)
                    continue
                if not isinstance(message, dict):
                    self._on_malformed(text)
                    continue
                self._on_line(message)
        except asyncio.CancelledError:
            raise
        finally:
            code = process.returncode
            self._on_exit(code)

    async def _drain_stderr(self) -> None:
        """收 stderr 进环形缓冲（排障用，不外泄不刷屏）。"""
        process = self._process
        assert process is not None and process.stderr is not None
        try:
            while True:
                try:
                    raw = await process.stderr.readline()
                except ValueError:
                    self.stderr_tail.append(
                        "[baton:transport] an over-long stderr line was discarded"
                    )
                    continue
                if not raw:
                    break
                self.stderr_tail.append(raw.decode("utf-8", errors="replace").rstrip())
        except asyncio.CancelledError:
            pass
