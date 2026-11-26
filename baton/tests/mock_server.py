"""Mock server module."""

from __future__ import annotations

import asyncio
import json

from aiohttp import WSMsgType, web

PROTOCOL_VERSION = 1
WS_PATH = "/ws/baton"


class MockServer:
    """Mock Server."""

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

        self.human_request_commands: list[dict] = []

        self.ack_commands: list[dict] = []

        self.bindings: dict[tuple[str, str], str] = {}

        self.slot_bindings: dict[tuple[str, str, str], str] = {}
        self.events: list[dict] = []
        self.event_ids: set[str] = set()
        self.raw_event_count = 0
        self.attach_count = 0
        self.commands_sent: list[dict] = []
        self.instances: dict[str, str] = {}
        self._active: dict[str, str] = {}
        self.put_binding_status = list(put_binding_status or [])
        self._dropped = False
        self._hung = False

        self.ws_reject_403 = 0
        self.binding_reject_401 = 0

        self._runner: web.AppRunner | None = None
        self._port = 0

    def _authorized(self, request: web.Request) -> bool:
        """Authorized."""
        if not self.auth_token:
            return True
        header = request.headers.get("Authorization", "")
        return header == f"Bearer {self.auth_token}"

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get(WS_PATH, self._ws_handler)
        app.router.add_get("/sessions/{session_id}/providers/{provider}/binding", self._get_binding)
        app.router.add_put("/sessions/{session_id}/providers/{provider}/binding", self._put_binding)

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
        assert site._server is not None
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
        """Maybe resolve human request."""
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

        if not self._authorized(request):
            self.ws_reject_403 += 1
            return web.Response(status=403, text="unauthorized")
        ws = web.WebSocketResponse()
        await ws.prepare(request)

        try:
            first = json.loads((await asyncio.wait_for(ws.receive(), timeout=10)).data)
        except Exception:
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

        prompted = False
        turn_finished = False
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

                if message.get("event") == "human_request":
                    await self._maybe_resolve_human_request(message, session_id, ws)
                event_id = message.get("event_id")
                if event_id in self.event_ids:
                    continue
                self.event_ids.add(event_id)
                self.events.append(message)

                if self.ack_after_persist:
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
                    self._active.pop(session_id, None)

                if (
                    self.hang_after_events is not None
                    and not self._hung
                    and len(self.events) >= self.hang_after_events
                ):
                    self._hung = True
                    self._active.pop(session_id, None)
                    await asyncio.Event().wait()

                if (
                    self.drop_after_events is not None
                    and not self._dropped
                    and len(self.events) >= self.drop_after_events
                ):
                    self._dropped = True
                    if request.transport:
                        request.transport.abort()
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
            if not turn_finished:
                self._active.pop(session_id, None)
        return ws
