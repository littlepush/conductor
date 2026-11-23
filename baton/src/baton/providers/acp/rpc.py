"""ACP JSON-RPC 层：请求 / 通知分发、Future 关联。

纯协议层，不含归一化：
- request() 发出带自增 id 的请求，返回等待应答的 Future；
- agent 的响应 / 错误按 id 关联回对应 Future；
- 通知交 notification_handler；
- agent 反向发起的请求（session/request_permission 等）交 server_request_handler，
  由它给出应答；
- server_request_handler 可以是协程：人工请求会挂起等待 server 的决定命令，
  决定到了才给出应答（挂起期间不答复 agent）；
- 子进程退出时所有挂起请求一起失败（连接错误），不悬挂。
"""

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

# agent 反向请求我们暂不支持的统一错误码（JSON-RPC：方法不存在）
ERR_METHOD_NOT_FOUND = -32601

# 超长应答错误的稳定标记（Issue #289）：这段文字随「agent session setup
# failed: <原因>」打到 stdout，被 podium 采集进 error_message。podium 判定
# 「恢复已存会话失败 → 一次新建会话备用尝试」时按此标记识别本故障形态
# （quota / 登录等其它建立失败不带该标记，不触发备用尝试）。两侧共用同一
# 常量，podium 直接导入，避免各自硬编码后失配。
RESPONSE_LINE_TOO_LARGE_MARKER = "the agent sent a line beyond"


class ResponseLineTooLarge(ConnectionError):
    """一条合法的 JSON-RPC 应答超过 stdio 单行读入上限，被传输层丢弃。

    丢弃意味着等待中的请求永远收不到应答：本异常立即喂给挂起的请求，
    让建立失败的分支当场收场（进程终止 + 退出码 4），而不是空等到
    外层的建立时限才失败（Issue #289 的故障形态）。继承 ConnectionError
    是为了沿用 run 主流程既有的会话建立失败处理（打印 + 清理 + 退出码）。
    消息文本以 RESPONSE_LINE_TOO_LARGE_MARKER 开头（podium 侧识别用）。
    """


def _render_error_data(data: object) -> str:
    """把 agent 错误应答的 data 字段渲染成消息尾巴，让错误文本直接带上详情。

    data 为 None（agent 没带详情）返回空串，消息保持既有形态；dict / list
    等 JSON 结构直接序列化；序列化失败（循环引用等）回退 repr；连 repr
    都失败就什么都不附加——任何情况下不得因渲染抛新异常。
    """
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
    """agent 返回的错误应答。"""

    def __init__(self, code: int, message: str, data: object = None) -> None:
        self.code = code
        self.message = message
        self.data = data
        # data 详情拼进消息：错误事件与日志直接能看到 agent 指出的具体问题
        # （如"第 0 个块缺 name 字段"），不再只有干巴巴的 message 本文
        super().__init__(f"agent error response code={code}: {message}{_render_error_data(data)}")


class RpcConnection:
    """一条 stdio JSON-RPC 连接的会话端。"""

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
        # 反向请求的处理任务：handler 挂起等待决定命令时，任务一直活着
        self._server_request_tasks: set[asyncio.Task] = set()
        # 超长行触发的进程终止任务：回调上下文里不能 await，持引用防被回收
        self._stop_tasks: set[asyncio.Task] = set()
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
        self._fail_pending(ConnectionError("the agent connection is closed"))
        self._cancel_server_requests()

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

    def handle_overlong_line(self, limit_bytes: int) -> None:
        """超长 stdout 行被丢弃（transport 回调）：挂起请求当场失败并清理进程。

        丢掉的行可能正是某个挂起请求的应答——它永远不会再到来，等待方必须
        现在就得到明确失败（Issue #289），而不是空等到调用方自己的建立时限。
        应答丢失后连接状态不可信：标记关闭、取消反向请求、终止 agent 子进程
        （收尾动作与进程退出一致）。一条超长行会让 readline 按限值切片多次
        抛 ValueError，首次调用即关闭连接，后续调用在这里被 _closed 挡掉。
        没有挂起请求时不动连接（如执行中的大通知），保持既有「记尾巴继续读」
        的语义。
        """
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
        # 回调上下文里不能 await：调度终止任务，持引用防被垃圾回收
        stop = asyncio.get_running_loop().create_task(self._transport.stop())
        self._stop_tasks.add(stop)
        stop.add_done_callback(self._stop_tasks.discard)

    def handle_exit(self, code: int | None) -> None:
        """子进程退出：所有挂起请求一起失败。"""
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
        """agent 反向请求：起一个任务去应答（handler 可能挂起等决定命令）。"""
        task = asyncio.get_running_loop().create_task(self._serve_server_request(message))
        self._server_request_tasks.add(task)
        task.add_done_callback(self._server_request_tasks.discard)

    async def _serve_server_request(self, message: dict) -> None:
        """反向请求的应答内容。

        handler 可以是协程——人工请求会在这里挂起，直到 server 的决定命令
        到了才继续（挂起期间不答复 agent）。
        """
        method = message["method"]
        params = message.get("params") or {}
        response = await self._server_request_response(message["id"], method, params)
        await self._send_quiet(self._frame(response))

    async def _server_request_response(self, request_id: object, method: str, params: dict) -> dict:
        """算出反向请求的应答帧：正常给 result，异常给 error。"""
        if self._server_request_handler is None:
            return self._error_response(
                request_id, ERR_METHOD_NOT_FOUND, f"baton does not support {method}"
            )
        try:
            result = self._server_request_handler(method, params)
            if inspect.isawaitable(result):
                result = await result
        except HumanRequestTerminated as exc:
            # 终止语义：专用错误码让 agent 结束本轮（协议文档 §7.1.4）
            return self._error_response(request_id, exc.code, exc.message)
        except HumanRequestAnswerInvalid as exc:
            # 决定内容翻译不成该 provider 的应答格式：参数非法
            return self._error_response(request_id, ERR_INVALID_ANSWER, str(exc))
        except Exception as exc:  # noqa: BLE001 - handler 异常必须回给 agent，不能炸读循环
            return self._error_response(request_id, ERR_METHOD_NOT_FOUND, str(exc))
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    @staticmethod
    def _error_response(request_id: object, code: int, message: str) -> dict:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}

    def _cancel_server_requests(self) -> None:
        """取消在途的反向请求处理任务（连接已死或已关——不再等决定命令）。"""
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
