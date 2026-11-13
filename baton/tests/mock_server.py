"""mock server：P2 联调用最小 server 实现（binding HTTP + WS attach/命令/事件）。

单端口（aiohttp）同时承载两类流量，生产契约不变（--server-url 一个地址两用）：
- binding HTTP（设计 §2.3）：
  GET /sessions/{sid}/providers/{provider}/binding → 200 {"agent_session_id":…} / 404；
  PUT 同路径，body {"agent_session_id":…} → 204；
- WS（路径 /ws/baton）：attach 校验（protocol != 1 → close 1008 拒绝）→
  attach_ack → 收到 session_started 后下发 prompt（§2.2 时机）。

实现 server 侧三前提（设计文档 §2.11 末）：
- binding 持久化（内存 dict，键 = (chat_session_id, provider)）；
- turn ↔ baton_instance 映射（内存，且做活跃校验：同一 session 存在在途 turn 时，
  attach 携带不同 instance → close 1008 拒绝；同 instance → 重连映射回原 turn）；
- event_id 去重集合（首次出现顺序保留，重发不入库）。

故障注入（联调演练用）：
- reject_attach：拒绝所有 attach；
- drop_after_events：收到第 N 条（首次出现的）事件后粗暴断连（模拟瞬时断线）。
  ⚠ 取值约束：须避开 session_started 当帧（取 ≥2）——若恰好在 session_started
  断连，重连后的重发帧会被去重跳过、prompt 不会补发，baton 将一直等待 prompt；
- put_binding_status：binding PUT 返回的 HTTP 状态码序列（模拟写回失败）；
- double_prompt：session_started 后连发两条 prompt（模拟协议违反）；
- cancel_on_event：收到指定事件类型后下发 cancel_turn；
- human_request_decisions：收到 human_request 事件时下发的决定列表（按序取用）；
- human_request_decide_from_attach：从第几次 attach 开始下发决定（默认第 1 次）——
  取 2 表示第一次连接只收决定不发（配合 drop_after_events 演练断线重连）；
- command_on_event：收到指定事件类型时下发的命令帧列表（按序发出）；
- ack_after_persist：每确认一条新事件后下发 ack 命令（携带该帧 event_id，
  模拟 podium 的确认应答；baton 收到即释放对应暂存帧）；
- attach_ack_last_event_id：attach_ack 携带 server 已确认的最大 event_id
  （重连时 baton 只补发该位置之后的帧）。

传输层鉴权（协议 v1「传输层鉴权」节，D16 配套）：构造时传 auth_token 即开启——
- /ws/baton 握手无 Authorization / 错 token → 直接回 HTTP 403（终态拒绝）；
- binding GET/PUT 无 Authorization / 错 token → HTTP 401；
- 正确 token 放行；重连（同 token）放行。缺省 None = 不校验（既有用例不变）。
"""

from __future__ import annotations

import asyncio
import json

from aiohttp import WSMsgType, web

PROTOCOL_VERSION = 1
WS_PATH = "/ws/baton"


class MockServer:
    """进程内 mock server：测试中随用随起，端口自动分配（单端口双协议）。"""

    def __init__(
        self,
        *,
        reject_attach: bool = False,
        drop_after_events: int | None = None,
        hang_after_events: int | None = None,
        put_binding_status: list[int] | None = None,
        double_prompt: bool = False,
        cancel_on_event: str | None = None,
        auto_prompt: bool = True,
        auth_token: str | None = None,
        human_request_decisions: list[dict] | None = None,
        human_request_decide_from_attach: int = 1,
        command_on_event: dict[str, list[dict]] | None = None,
        ack_after_persist: bool = False,
        attach_ack_last_event_id: bool = False,
        shutdown_timeout: float = 60.0,
    ) -> None:
        self.reject_attach = reject_attach
        self.drop_after_events = drop_after_events
        self.double_prompt = double_prompt
        self.cancel_on_event = cancel_on_event
        self.auto_prompt = auto_prompt
        self.hang_after_events = hang_after_events
        self.auth_token = auth_token
        self.human_request_decisions = list(human_request_decisions or [])
        self.human_request_decide_from_attach = human_request_decide_from_attach
        self.command_on_event = dict(command_on_event or {})
        self.ack_after_persist = ack_after_persist
        self.attach_ack_last_event_id = attach_ack_last_event_id
        self.shutdown_timeout = shutdown_timeout
        # 已下发的人工请求决定命令（测试断言用）
        self.human_request_commands: list[dict] = []
        # 已下发的 ack 确认命令（测试断言用）
        self.ack_commands: list[dict] = []

        self.bindings: dict[tuple[str, str], str] = {}
        # 对话槽位 binding（键 = (chat_session_id, provider, conversation)，设计 §4.7）
        self.slot_bindings: dict[tuple[str, str, str], str] = {}
        self.events: list[dict] = []  # 首次出现顺序（已按 event_id 去重，模拟落库）
        self.event_ids: set[str] = set()
        self.raw_event_count = 0  # 收到的全部事件帧（含重发，验证去重）
        self.attach_count = 0
        self.commands_sent: list[dict] = []
        self.instances: dict[str, str] = {}  # session_id -> 最近一次 attach 的 instance
        self._active: dict[str, str] = {}  # session_id -> 在途 turn 的 instance（活跃映射）
        self.put_binding_status = list(put_binding_status or [])
        self._dropped = False  # drop_after_events 只断一次
        self._hung = False  # hang_after_events 只挂一次
        # 传输层鉴权观测计数（测试断言用）
        self.ws_reject_403 = 0  # WS 握手 403 次数
        self.binding_reject_401 = 0  # binding 401 次数

        self._runner: web.AppRunner | None = None
        self._port = 0

    # ---- 传输层鉴权 ----

    def _authorized(self, request: web.Request) -> bool:
        """校验 Authorization: Bearer <token>（未开鉴权恒 True）。"""
        if not self.auth_token:
            return True
        header = request.headers.get("Authorization", "")
        return header == f"Bearer {self.auth_token}"

    # ---- 生命周期 ----

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get(WS_PATH, self._ws_handler)
        app.router.add_get("/sessions/{session_id}/providers/{provider}/binding", self._get_binding)
        app.router.add_put("/sessions/{session_id}/providers/{provider}/binding", self._put_binding)
        # 对话槽位形态（设计 §4.7，C2）：键 = (session_id, provider, conversation)
        app.router.add_get(
            "/sessions/{session_id}/providers/{provider}/conversations/{conversation}/binding",
            self._get_slot_binding,
        )
        app.router.add_put(
            "/sessions/{session_id}/providers/{provider}/conversations/{conversation}/binding",
            self._put_slot_binding,
        )
        self._runner = web.AppRunner(app, shutdown_timeout=self.shutdown_timeout)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        assert site._server is not None  # noqa: SLF001 - aiohttp 内部字段，取分配端口
        self._port = site._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()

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

    # ---- binding HTTP ----

    async def _get_binding(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            self.binding_reject_401 += 1
            return web.json_response({"error": "unauthorized"}, status=401)
        key = (request.match_info["session_id"], request.match_info["provider"])
        agent_session_id = self.bindings.get(key)
        if agent_session_id is None:
            return web.json_response({"error": "not found"}, status=404)
        return web.json_response({"agent_session_id": agent_session_id})

    async def _put_binding(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            self.binding_reject_401 += 1
            return web.json_response({"error": "unauthorized"}, status=401)
        key = (request.match_info["session_id"], request.match_info["provider"])
        payload = await request.json()
        if self.put_binding_status:
            status = self.put_binding_status.pop(0)
            if status == 204:
                self.bindings[key] = str(payload.get("agent_session_id"))
            return web.Response(status=status)
        self.bindings[key] = str(payload.get("agent_session_id"))
        return web.Response(status=204)

    # ---- binding HTTP（对话槽位形态，设计 §4.7）----

    async def _get_slot_binding(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            self.binding_reject_401 += 1
            return web.json_response({"error": "unauthorized"}, status=401)
        key = self._slot_key(request)
        agent_session_id = self.slot_bindings.get(key)
        if agent_session_id is None:
            return web.json_response({"error": "not found"}, status=404)
        return web.json_response({"agent_session_id": agent_session_id})

    async def _put_slot_binding(self, request: web.Request) -> web.Response:
        if not self._authorized(request):
            self.binding_reject_401 += 1
            return web.json_response({"error": "unauthorized"}, status=401)
        key = self._slot_key(request)
        payload = await request.json()
        self.slot_bindings[key] = str(payload.get("agent_session_id"))
        return web.Response(status=204)

    def _slot_key(self, request: web.Request) -> tuple[str, str, str]:
        return (
            request.match_info["session_id"],
            request.match_info["provider"],
            request.match_info["conversation"],
        )

    async def _maybe_resolve_human_request(
        self, message: dict, session_id: str, ws: web.WebSocketResponse
    ) -> None:
        """收到 human_request 事件时下发决定命令（human_request_resolve）。

        决定按配置列表取用；决定发完就从列表里去掉（一次决定只对应一次请求）。
        """
        if not self.human_request_decisions:
            return
        if self.attach_count < self.human_request_decide_from_attach:
            return
        decision = self.human_request_decisions.pop(0)
        data = message.get("data") or {}
        frame = {
            "frame": "command",
            "cmd": "human_request_resolve",
            "cmd_id": f"cmd_hr_{len(self.human_request_commands) + 1}",
            "session_id": session_id,
            # job_id 只对 server 内部路由有用，baton 不感知（协议文档 §3）
            "job_id": "job_mock",
            "request_id": data.get("request_id"),
            "action": decision.get("action", "terminate"),
            "choice": decision.get("choice", ""),
            "text": decision.get("text", ""),
        }
        await ws.send_str(json.dumps(frame))
        self.human_request_commands.append(frame)

    # ---- WS ----

    async def _ws_handler(self, request: web.Request) -> web.WebSocketResponse:
        # 传输层鉴权：握手期校验（发生在 WebSocket 升级之前），失败直接 HTTP 403
        if not self._authorized(request):
            self.ws_reject_403 += 1
            return web.Response(status=403, text="unauthorized")
        ws = web.WebSocketResponse()
        await ws.prepare(request)

        try:
            first = json.loads((await asyncio.wait_for(ws.receive(), timeout=10)).data)
        except Exception:  # noqa: BLE001 - mock：握手异常直接断
            if request.transport:
                request.transport.abort()
            return ws
        instance = str(first.get("baton_instance"))
        if (
            first.get("frame") != "attach"
            or self.reject_attach
            or first.get("protocol") != PROTOCOL_VERSION
        ):
            await ws.close(code=1008, message=b"attach rejected")
            return ws

        session_id = str(first.get("session_id"))
        # 活跃映射校验：同 session 在途 turn 只接受同一 instance 的重连
        if session_id in self._active:
            if self._active[session_id] != instance:
                await ws.close(code=1008, message=b"baton_instance mismatch")
                return ws
        else:
            self._active[session_id] = instance
        self.attach_count += 1
        self.instances[session_id] = instance

        attach_ack: dict = {
            "frame": "command",
            "cmd": "attach_ack",
            "cmd_id": None,
            "server_version": "mock",
            "protocol": PROTOCOL_VERSION,
        }
        if self.attach_ack_last_event_id and self.events:
            attach_ack["last_event_id"] = str(self.events[-1].get("event_id", ""))
        await ws.send_str(json.dumps(attach_ack))

        prompted = False  # 每个连接（= 每 turn）只下发一次 prompt
        turn_finished = False  # 退出码对账建模：本连接是否走完 turn
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.ERROR):
                        break
                    continue
                message = json.loads(msg.data)
                if message.get("frame") != "event":
                    continue
                self.raw_event_count += 1
                # 人工请求：按配置下发决定命令（放在去重之前——重连后重发的
                # 同一事件也要能触发决定，否则挂起的请求永远等不到答复）
                if message.get("event") == "human_request":
                    await self._maybe_resolve_human_request(message, session_id, ws)
                event_id = message.get("event_id")
                if event_id in self.event_ids:
                    continue  # 重发去重：不入库
                self.event_ids.add(event_id)
                self.events.append(message)

                if self.ack_after_persist:
                    # 确认应答：告知 baton 该帧已持久化（baton 收到即释放对应暂存帧）
                    ack_frame = {
                        "frame": "command",
                        "cmd": "ack",
                        "cmd_id": f"cmd_ack_{len(self.ack_commands) + 1}",
                        "session_id": session_id,
                        "last_event_id": str(event_id),
                    }
                    await ws.send_str(json.dumps(ack_frame))
                    self.ack_commands.append(ack_frame)

                if message.get("event") == "turn_finished":
                    turn_finished = True
                    self._active.pop(session_id, None)  # turn 收尾，活跃映射解除

                if (
                    self.hang_after_events is not None
                    and not self._hung
                    and len(self.events) >= self.hang_after_events
                ):
                    # 连接停滞建模：server 不再读取该连接（确定性）；
                    # 停滞的 turn 视为失效——释放活跃映射，允许重派新 turn
                    self._hung = True
                    self._active.pop(session_id, None)
                    await asyncio.Event().wait()  # 永久挂起（不读写）

                if (
                    self.drop_after_events is not None
                    and not self._dropped
                    and len(self.events) >= self.drop_after_events
                ):
                    self._dropped = True  # 只断一次：后续连接放行（模拟瞬时断线）
                    if request.transport:
                        request.transport.abort()  # 粗暴断连，模拟断线
                    return ws
                if (
                    self.cancel_on_event is not None
                    and message.get("event") == self.cancel_on_event
                ):
                    await ws.send_str(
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
                for frame in self.command_on_event.get(str(message.get("event")), []):
                    payload = dict(frame)
                    payload.setdefault("frame", "command")
                    payload.setdefault("session_id", session_id)
                    await ws.send_str(json.dumps(payload))
                    self.commands_sent.append({"cmd": payload.get("cmd")})
                if self.auto_prompt and message.get("event") == "session_started" and not prompted:
                    prompted = True
                    prompt_frame = {
                        "frame": "command",
                        "cmd": "prompt",
                        "cmd_id": "cmd_p1",
                        "session_id": session_id,
                        "prompt": [{"type": "text", "text": "mock prompt"}],
                    }
                    await ws.send_str(json.dumps(prompt_frame))
                    self.commands_sent.append({"cmd": "prompt"})
                    if self.double_prompt:
                        await ws.send_str(json.dumps(dict(prompt_frame, cmd_id="cmd_p2")))
                        self.commands_sent.append({"cmd": "prompt"})
        finally:
            # 退出码对账（§2.11）：连接死亡且未收到 turn_finished → 该 turn 标记失败，
            # 释放活跃映射（server 可重派新 turn / 新 instance，binding 接续上下文）
            if not turn_finished:
                self._active.pop(session_id, None)
        return ws
