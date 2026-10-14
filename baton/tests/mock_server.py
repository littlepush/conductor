"""mock server：P2 联调用最小 server 实现（binding HTTP + WS attach/命令/事件）。

单端口同时承载两类流量：
- binding HTTP（websockets 的 process_request 钩子处理非 WS 请求）：
  GET /sessions/{sid}/providers/{provider}/binding → 200 / 404；
  PUT 同路径 + query 参数 agent_session_id → 204（语义与设计 §2.3 一致：
  PUT 同路径写回 → 204；线形态 query 待 server 专项设计定稿）；
- WS（路径 /ws/baton）：attach 校验（protocol != 1 → close(1008) 拒绝）→
  attach_ack → 收到 session_started 后下发 prompt（§2.2 时机）。

实现 server 侧三前提（设计文档 §2.11 末）：
- binding 持久化（内存 dict，键 = (chat_session_id, provider)）；
- turn ↔ baton_instance 映射（内存）；
- event_id 去重集合（首次出现顺序保留，重发不入库）。

故障注入（联调演练用）：reject_attach / drop_after_events（粗暴断连）/
put_binding_status（写回状态码序列）/ double_prompt（重复 prompt）/ cancel_on_event。
"""

from __future__ import annotations

import asyncio
import json
from urllib.parse import parse_qs, urlsplit

from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.http11 import Request, Response

PROTOCOL_VERSION = 1
WS_PATH = "/ws/baton"


class MockServer:
    """进程内 mock server：测试中随用随起，端口自动分配（单端口双协议）。"""

    def __init__(
        self,
        *,
        reject_attach: bool = False,
        drop_after_events: int | None = None,
        put_binding_status: list[int] | None = None,
        double_prompt: bool = False,
        cancel_on_event: str | None = None,
        auto_prompt: bool = True,
    ) -> None:
        self.reject_attach = reject_attach
        self.drop_after_events = drop_after_events
        self.double_prompt = double_prompt
        self.cancel_on_event = cancel_on_event
        self.auto_prompt = auto_prompt

        self.bindings: dict[tuple[str, str], str] = {}
        self.events: list[dict] = []  # 首次出现顺序（已按 event_id 去重，模拟落库）
        self.event_ids: set[str] = set()
        self.raw_event_count = 0  # 收到的全部事件帧（含重发，验证去重）
        self.attach_count = 0
        self.commands_sent: list[dict] = []
        self.instances: dict[str, str] = {}  # session_id -> baton_instance（turn 映射）
        self.put_binding_status = list(put_binding_status or [])
        self._dropped = False  # drop_after_events 只断一次

        self._server = None
        self._port = 0

    # ---- 生命周期 ----

    async def start(self) -> None:
        self._server = await serve(
            self._ws_handler,
            "127.0.0.1",
            0,
            process_request=self._process_http,
        )
        self._port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    @property
    def http_url(self) -> str:
        return f"http://127.0.0.1:{self._port}"

    @property
    def ws_url(self) -> str:
        return f"ws://127.0.0.1:{self._port}{WS_PATH}"

    def event_types(self) -> list[str]:
        return [event.get("event") for event in self.events]

    def reset_events(self) -> None:
        self.events.clear()
        self.event_ids.clear()
        self.raw_event_count = 0
        self.commands_sent.clear()

    # ---- binding HTTP（process_request 钩子） ----

    async def _process_http(
        self, connection: ServerConnection, request: Request
    ) -> Response | None:
        """非 WS 请求：binding 端点；其余路径返回 None 走 WS 升级。"""
        split = urlsplit(request.path)
        parts = [p for p in split.path.split("/") if p]
        # /sessions/{sid}/providers/{provider}/binding → 5 段
        if (
            len(parts) != 5
            or parts[0] != "sessions"
            or parts[2] != "providers"
            or parts[4] != "binding"
        ):
            return None  # 非 binding 路径：交给 WS 升级
        session_id, provider = parts[1], parts[3]

        if request.method == "GET":
            agent_session_id = self.bindings.get((session_id, provider))
            if agent_session_id is None:
                return Response(404, "Not Found", Headers([]))
            body = json.dumps({"agent_session_id": agent_session_id}).encode()
            return Response(
                200,
                "OK",
                Headers([("Content-Type", "application/json"), ("Content-Length", str(len(body)))]),
                body,
            )

        if request.method == "PUT":
            query = parse_qs(split.query)
            agent_session_id = (query.get("agent_session_id") or [""])[0]
            if self.put_binding_status:
                status = self.put_binding_status.pop(0)
                if status == 204:
                    self.bindings[(session_id, provider)] = agent_session_id
                return Response(status, "mock", Headers([]))
            self.bindings[(session_id, provider)] = agent_session_id
            return Response(204, "No Content", Headers([]))

        return Response(405, "Method Not Allowed", Headers([]))

    # ---- WS 处理 ----

    async def _ws_handler(self, ws: ServerConnection) -> None:
        try:
            first_raw = await asyncio.wait_for(ws.recv(), timeout=10)
            first = json.loads(first_raw)
        except Exception:  # noqa: BLE001 - mock：握手异常直接断
            ws.abort()
            return
        if (
            first.get("frame") != "attach"
            or self.reject_attach
            or first.get("protocol") != PROTOCOL_VERSION
        ):
            await ws.close(code=1008, reason="attach rejected")
            return

        session_id = str(first.get("session_id"))
        self.attach_count += 1
        self.instances[session_id] = str(first.get("baton_instance"))
        await ws.send(
            json.dumps(
                {
                    "frame": "command",
                    "cmd": "attach_ack",
                    "cmd_id": None,
                    "server_version": "mock",
                    "protocol": PROTOCOL_VERSION,
                }
            )
        )

        prompted = False  # 每个连接（= 每 turn）只下发一次 prompt
        try:
            async for raw in ws:
                message = json.loads(raw)
                if message.get("frame") != "event":
                    continue
                self.raw_event_count += 1
                event_id = message.get("event_id")
                if event_id in self.event_ids:
                    continue  # 重发去重：不入库
                self.event_ids.add(event_id)
                self.events.append(message)

                if (
                    self.drop_after_events is not None
                    and not self._dropped
                    and len(self.events) >= self.drop_after_events
                ):
                    self._dropped = True  # 只断一次：后续连接放行（模拟瞬时断线）
                    ws.abort()  # 粗暴断连，模拟断线
                    return
                if (
                    self.cancel_on_event is not None
                    and message.get("event") == self.cancel_on_event
                ):
                    await ws.send(
                        json.dumps(
                            {
                                "frame": "command",
                                "cmd": "cancel_turn",
                                "cmd_id": "cmd_cancel",
                                "session_id": session_id,
                            }
                        )
                    )
                    self.commands_sent.append({"cmd": "cancel_turn"})
                    continue
                if self.auto_prompt and message.get("event") == "session_started" and not prompted:
                    prompted = True
                    prompt_frame = {
                        "frame": "command",
                        "cmd": "prompt",
                        "cmd_id": "cmd_p1",
                        "session_id": session_id,
                        "prompt": [{"type": "text", "text": "mock prompt"}],
                    }
                    await ws.send(json.dumps(prompt_frame))
                    self.commands_sent.append({"cmd": "prompt"})
                    if self.double_prompt:
                        await ws.send(json.dumps(dict(prompt_frame, cmd_id="cmd_p2")))
                        self.commands_sent.append({"cmd": "prompt"})
        except Exception:  # noqa: BLE001 - mock：客户端断开等异常结束本连接
            return
