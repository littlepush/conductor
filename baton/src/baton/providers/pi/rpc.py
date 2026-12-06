"""Native Pi JSONL RPC connection."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
from typing import Any

from baton.providers.acp.transport import AgentTransport


class PiRpcError(Exception):
    """A Pi command failed."""

    def __init__(self, command: str, message: str) -> None:
        self.command = command
        self.message = message
        super().__init__(f"{command} failed: {message}")


class PiProtocolError(ConnectionError):
    """The Pi subprocess emitted an invalid protocol record."""


class PiRpcConnection:
    """Correlate Pi command responses while delivering events independently."""

    def __init__(self, transport: AgentTransport) -> None:
        self.transport = transport
        self.events: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._pending: dict[str, tuple[str, asyncio.Future[dict[str, Any]]]] = {}
        self._ids = itertools.count(1)
        self._closed = False
        self._failure: Exception | None = None

    @property
    def closed(self) -> bool:
        """Whether the native connection has closed."""
        return self._closed

    @property
    def failure(self) -> Exception | None:
        """The protocol or connection failure, when one was observed."""
        return self._failure

    async def start(self) -> None:
        """Start the child transport."""
        await self.transport.start()

    async def request(self, command: str, **fields: Any) -> dict[str, Any]:
        """Send one command and await its correlated response data."""
        if self._closed:
            raise ConnectionError("the Pi RPC connection is closed")
        request_id = f"baton-{next(self._ids)}"
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[request_id] = (command, future)
        try:
            await self.transport.send({"id": request_id, "type": command, **fields})
            response = await future
        finally:
            self._pending.pop(request_id, None)
        if response.get("success") is not True:
            message = response.get("error")
            raise PiRpcError(command, str(message or "Pi returned no error description"))
        data = response.get("data")
        return data if isinstance(data, dict) else {}

    async def send_extension_response(self, request_id: str, **fields: Any) -> None:
        """Answer one native extension dialog."""
        if self._closed:
            raise ConnectionError("the Pi RPC connection is closed")
        await self.transport.send({"type": "extension_ui_response", "id": request_id, **fields})

    def handle_message(self, message: dict[str, Any]) -> None:
        """Route one parsed JSON object from stdout."""
        if message.get("type") != "response":
            self.events.put_nowait(message)
            return
        request_id = message.get("id")
        if not isinstance(request_id, str) or not request_id:
            self._fail(PiProtocolError("Pi emitted a command response without an id"))
            return
        pending = self._pending.get(request_id)
        if pending is None:
            self.transport.stderr_tail.append(
                f"[baton:pi-rpc] ignored an unknown or late response id: {request_id}"
            )
            return
        expected, future = pending
        actual = message.get("command")
        if actual != expected:
            error = PiProtocolError(
                f"Pi response command mismatch for {request_id}: expected {expected}, got {actual}"
            )
            if not future.done():
                future.set_exception(error)
            return
        if not future.done():
            future.set_result(message)

    def handle_malformed(self, raw: str) -> None:
        """Fail the connection after malformed protocol output."""
        self._fail(PiProtocolError("Pi emitted malformed JSON on stdout"))

    def handle_overlong_line(self, limit: int) -> None:
        """Fail the connection after an overlong protocol record."""
        self._fail(PiProtocolError(f"Pi emitted a protocol record larger than {limit} bytes"))

    def handle_exit(self, code: int | None) -> None:
        """Fail outstanding commands when stdout closes."""
        self._closed = True
        if self._failure is None:
            self._failure = ConnectionError(
                f"the Pi process closed its protocol stream (exit code {code})"
            )
        self._reject_pending(self._failure)
        self.events.put_nowait({"type": "_baton_eof", "exitCode": code})

    def _fail(self, error: Exception) -> None:
        if self._failure is None:
            self._failure = error
        self._reject_pending(error)
        self.events.put_nowait({"type": "_baton_protocol_error", "error": str(error)})

    def _reject_pending(self, error: Exception) -> None:
        for _command, future in self._pending.values():
            if not future.done():
                future.set_exception(error)

    async def close(self) -> None:
        """Request orderly shutdown and reap the child process."""
        if not self._closed:
            with contextlib.suppress(ConnectionError):
                await self.transport.close_stdin()
            try:
                await asyncio.wait_for(self.transport.wait(), timeout=5)
            except TimeoutError:
                await self.transport.stop()
        else:
            await self.transport.stop()
        self._closed = True
        self._reject_pending(ConnectionError("the Pi RPC connection was closed"))

    def kill_child(self) -> None:
        """Kill the child synchronously for process-exit cleanup."""
        self.transport.kill_child()
