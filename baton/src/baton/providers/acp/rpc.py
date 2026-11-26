"""Rpc module."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import itertools
import json
from collections.abc import Callable
from typing import Any

from baton.providers.acp.transport import AgentTransport
from baton.providers.human_request import (
    ERR_INVALID_ANSWER,
    HumanRequestAnswerInvalid,
    HumanRequestTerminated,
)

ERR_METHOD_NOT_FOUND = -32601


RESPONSE_LINE_TOO_LARGE_MARKER = "the agent sent a line beyond"


class ResponseLineTooLarge(ConnectionError):
    """Response Line Too Large."""


def _render_error_data(data: object) -> str:
    """Render error data."""
    if data is None:
        return ""
    try:
        rendered = json.dumps(data, ensure_ascii=False, sort_keys=True, default=repr)
    except Exception:
        try:
            rendered = repr(data)
        except Exception:
            return ""
    return f"; data={rendered}"


class RpcError(Exception):
    """Rpc Error."""

    def __init__(self, code: int, message: str, data: object = None) -> None:
        self.code = code
        self.message = message
        self.data = data

        super().__init__(f"agent error response code={code}: {message}{_render_error_data(data)}")


class RpcConnection:
    """Rpc Connection."""

    def __init__(
        self,
        transport: AgentTransport,
        notification_handler: Callable[[str, dict], None],
        server_request_handler: Callable[[str, dict], Any] | None = None,
        omit_jsonrpc: bool = False,
    ) -> None:
        self._transport = transport
        self._notification_handler = notification_handler
        self._server_request_handler = server_request_handler
        self._pending: dict[object, asyncio.Future] = {}
        self._id_counter = itertools.count(1)
        self._closed = False

        self._server_request_tasks: set[asyncio.Task] = set()

        self._stop_tasks: set[asyncio.Task] = set()

        self._omit_jsonrpc = omit_jsonrpc

    def _frame(self, message: dict) -> dict:
        """Frame."""
        if self._omit_jsonrpc:
            return {key: value for key, value in message.items() if key != "jsonrpc"}
        return message

    async def start(self) -> None:
        """Start."""
        await self._transport.start()

    @property
    def closed(self) -> bool:
        """Closed."""
        return self._closed

    @property
    def transport(self) -> AgentTransport:
        return self._transport

    async def request(self, method: str, params: dict) -> dict:
        """Request."""
        request_id = next(self._id_counter)
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = future
        try:
            await self._transport.send(
                self._frame(
                    {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
                )
            )
        except BaseException:
            self._pending.pop(request_id, None)
            raise
        return await future

    async def notify(self, method: str, params: dict) -> None:
        """Notify."""
        await self._transport.send(
            self._frame({"jsonrpc": "2.0", "method": method, "params": params})
        )

    async def close(self) -> None:
        """Close."""
        self._closed = True
        await self._transport.stop()
        self._fail_pending(ConnectionError("the agent connection is closed"))
        self._cancel_server_requests()

    def handle_message(self, message: dict) -> None:
        """Handle message."""
        if self._closed:
            return
        has_id = "id" in message and message["id"] is not None
        method = message.get("method")
        if method is None and has_id:
            self._handle_response(message)
        elif method is not None and has_id:
            self._handle_server_request(message)
        elif method is not None:
            params = message.get("params") or {}
            if isinstance(params, dict):
                self._notification_handler(method, params)

    def handle_malformed(self, raw_line: str) -> None:
        """Handle malformed."""
        self._transport.stderr_tail.append(f"[baton:malformed] {raw_line[:200]}")

    def handle_overlong_line(self, limit_bytes: int) -> None:
        """Handle overlong line."""
        if self._closed or not self._pending:
            return
        self._closed = True
        self._fail_pending(
            ResponseLineTooLarge(
                f"{RESPONSE_LINE_TOO_LARGE_MARKER} the {limit_bytes} byte stdio read "
                "limit: the line was dropped, so the pending requests can never "
                "receive their responses and the connection is closed"
            )
        )
        self._cancel_server_requests()

        stop = asyncio.get_running_loop().create_task(self._transport.stop())
        self._stop_tasks.add(stop)
        stop.add_done_callback(self._stop_tasks.discard)

    def handle_exit(self, code: int | None) -> None:
        """Handle exit."""
        self._closed = True
        self._fail_pending(ConnectionError(f"the agent subprocess exited (exit={code})"))
        self._cancel_server_requests()

    def _handle_response(self, message: dict) -> None:
        future = self._pending.pop(message["id"], None)
        if future is None or future.done():
            return
        if "error" in message and message["error"] is not None:
            error = message["error"]
            future.set_exception(
                RpcError(
                    code=int(error.get("code", 0)),
                    message=str(error.get("message", "unknown")),
                    data=error.get("data"),
                )
            )
        else:
            result = message.get("result")
            future.set_result(result if isinstance(result, dict) else {})

    def _handle_server_request(self, message: dict) -> None:
        """Handle server request."""
        task = asyncio.get_running_loop().create_task(self._serve_server_request(message))
        self._server_request_tasks.add(task)
        task.add_done_callback(self._server_request_tasks.discard)

    async def _serve_server_request(self, message: dict) -> None:
        """Serve server request."""
        method = message["method"]
        params = message.get("params") or {}
        response = await self._server_request_response(message["id"], method, params)
        await self._send_quiet(self._frame(response))

    async def _server_request_response(self, request_id: object, method: str, params: dict) -> dict:
        """Server request response."""
        if self._server_request_handler is None:
            return self._error_response(
                request_id, ERR_METHOD_NOT_FOUND, f"baton does not support {method}"
            )
        try:
            result = self._server_request_handler(method, params)
            if inspect.isawaitable(result):
                result = await result
        except HumanRequestTerminated as exc:
            return self._error_response(request_id, exc.code, exc.message)
        except HumanRequestAnswerInvalid as exc:
            return self._error_response(request_id, ERR_INVALID_ANSWER, str(exc))
        except Exception as exc:
            return self._error_response(request_id, ERR_METHOD_NOT_FOUND, str(exc))
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    @staticmethod
    def _error_response(request_id: object, code: int, message: str) -> dict:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}

    def _cancel_server_requests(self) -> None:
        """Cancel server requests."""
        for task in list(self._server_request_tasks):
            task.cancel()
        self._server_request_tasks.clear()

    async def _send_quiet(self, message: dict) -> None:
        with contextlib.suppress(ConnectionError):
            await self._transport.send(message)

    def _fail_pending(self, exc: Exception) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_exception(exc)
        self._pending.clear()
