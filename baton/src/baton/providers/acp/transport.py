"""Transport module."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
from collections import deque
from collections.abc import Callable

from baton.turn import _preexec_set_pdeathsig

_STDERR_MAX_LINES = 200


_STDIO_LINE_LIMIT = 16 * 1024 * 1024


class AgentTransport:
    """Agent Transport."""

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

        self._on_overlong = on_overlong

        self._env = env
        self._process: asyncio.subprocess.Process | None = None
        self._reader_task: asyncio.Task | None = None
        self.stderr_tail: deque[str] = deque(maxlen=_STDERR_MAX_LINES)

    @property
    def argv(self) -> list[str]:
        """Argv."""
        return [self._command, *self._args]

    async def start(self) -> None:
        """Start."""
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
        """Send."""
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
        """Wait."""
        process = self._process
        if process is None:
            return None
        return await process.wait()

    async def close_stdin(self) -> None:
        """Close stdin so an agent can perform an orderly shutdown."""
        process = self._process
        if process is None or process.stdin is None or process.stdin.is_closing():
            return
        process.stdin.close()
        with contextlib.suppress(BrokenPipeError, ConnectionResetError):
            await process.stdin.wait_closed()

    async def stop(self) -> None:
        """Stop."""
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
        """Kill child."""
        process = self._process
        if process is not None and process.returncode is None:
            process.kill()

    async def _read_stdout(self) -> None:
        """Read stdout."""
        process = self._process
        assert process is not None and process.stdout is not None
        try:
            while True:
                try:
                    raw = await process.stdout.readline()
                except ValueError:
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
        """Drain stderr."""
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
