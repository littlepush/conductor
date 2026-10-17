"""ACP JSON-RPC 层：请求 / 通知分发、Future 关联。

纯协议层，不含归一化：
- request() 发出带自增 id 的请求，返回等待应答的 Future；
- agent 的响应 / 错误按 id 关联回对应 Future；
- 通知交 notification_handler；
- agent 反向发起的请求（session/request_permission 等）交 server_request_handler，
  由它给出应答；
- 子进程退出时所有挂起请求一起失败（连接错误），不悬挂。
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
from collections.abc import Callable

from baton.providers.acp.transport import AgentTransport

# agent 反向请求我们暂不支持的统一错误码（JSON-RPC：方法不存在）
ERR_METHOD_NOT_FOUND = -32601


class RpcError(Exception):
    """agent 返回的错误应答。"""

    def __init__(self, code: int, message: str, data: object = None) -> None:
        self.code = code
        self.message = message
        self.data = data
        super().__init__(f"agent 错误应答 code={code}: {message}")


class RpcConnection:
    """一条 stdio JSON-RPC 连接的会话端。"""

    def __init__(
        self,
        transport: AgentTransport,
        notification_handler: Callable[[str, dict], None],
        server_request_handler: Callable[[str, dict], dict] | None = None,
        omit_jsonrpc: bool = False,
    ) -> None:
        self._transport = transport
        self._notification_handler = notification_handler
        self._server_request_handler = server_request_handler
        self._pending: dict[object, asyncio.Future] = {}
        self._id_counter = itertools.count(1)
        self._closed = False
        # 出站帧省略 jsonrpc 字段的方言开关：zcode app-server 的入站校验器
        # 严格拒绝 jsonrpc 字段（成员只能出现在它认识的清单里），对接它时置 True。
        # 入站解析不受影响——jsonrpc 字段的有无不参与响应/请求/通知的判别。
        self._omit_jsonrpc = omit_jsonrpc

    def _frame(self, message: dict) -> dict:
        """出站帧加工：方言要求省略 jsonrpc 字段时剥掉该键，其余原样。"""
        if self._omit_jsonrpc:
            return {key: value for key, value in message.items() if key != "jsonrpc"}
        return message

    async def start(self) -> None:
        """启动底层传输，接线回调。"""
        await self._transport.start()

    @property
    def closed(self) -> bool:
        """连接是否已关闭（进程退出 / close 调用后为 True）。"""
        return self._closed

    @property
    def transport(self) -> AgentTransport:
        return self._transport

    async def request(self, method: str, params: dict) -> dict:
        """发出请求并等应答。返回 result；错误应答抛 RpcError。"""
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
        """发出通知（无应答）。"""
        await self._transport.send(
            self._frame({"jsonrpc": "2.0", "method": method, "params": params})
        )

    async def close(self) -> None:
        """关连接：终止子进程并失败所有挂起请求。"""
        self._closed = True
        await self._transport.stop()
        self._fail_pending(ConnectionError("agent 连接已关闭"))

    # ---- 内部：按行分发 ----

    def handle_message(self, message: dict) -> None:
        """transport 回调：按「响应 / 请求 / 通知」三类分发。"""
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
        """坏行：恶意样本不炸进程，记排障尾巴即弃。"""
        self._transport.stderr_tail.append(f"[baton:malformed] {raw_line[:200]}")

    def handle_exit(self, code: int | None) -> None:
        """子进程退出：所有挂起请求一起失败。"""
        self._closed = True
        self._fail_pending(ConnectionError(f"agent 子进程退出（exit={code}）"))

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
        """agent 反向请求：交 handler 出应答；无 handler 或 handler 炸了回方法不存在。"""
        method = message["method"]
        params = message.get("params") or {}
        response: dict = {
            "jsonrpc": "2.0",
            "id": message["id"],
            "error": {"code": ERR_METHOD_NOT_FOUND, "message": f"baton 不支持 {method}"},
        }
        if self._server_request_handler is not None:
            try:
                response = {
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "result": self._server_request_handler(method, params),
                }
            except Exception as exc:  # noqa: BLE001 - handler 异常必须回给 agent，不能炸读循环
                response = {
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "error": {"code": ERR_METHOD_NOT_FOUND, "message": str(exc)},
                }
        asyncio.get_running_loop().create_task(self._send_quiet(self._frame(response)))

    async def _send_quiet(self, message: dict) -> None:
        with contextlib.suppress(ConnectionError):
            await self._transport.send(message)

    def _fail_pending(self, exc: Exception) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_exception(exc)
        self._pending.clear()
