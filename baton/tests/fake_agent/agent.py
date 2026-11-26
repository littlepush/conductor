#!/usr/bin/env python3
"""Agent module."""

from __future__ import annotations

import argparse
import json
import os
import select
import sys
import time


class FakeAgent:
    """Fake Agent."""

    def __init__(self, ops: list[dict]) -> None:
        caps = next((o for o in ops if o.get("op") == "caps"), {})
        self.resume = bool(caps.get("resume", True))
        self.load_session = bool(caps.get("loadSession", True))
        self.agent_name = str(caps.get("agent_name", "fake-agent"))
        self._ops = [o for o in ops if o.get("op") != "caps"]
        self._session_seq = 0
        self._cancelled = False
        self._server_request_seq = 0

        self._inbuf = b""

        self._prompt_seq = 0

        self._config_options = next(
            (o.get("options") for o in ops if o.get("op") == "config_options"), None
        )
        self._modes = next((o.get("modes") for o in ops if o.get("op") == "modes"), None)
        self._mode_marker = next(
            (o.get("filename") for o in ops if o.get("op") == "mode_marker"), None
        )
        commands_op = next((o for o in ops if o.get("op") == "commands"), None)
        self._new_commands = commands_op.get("commands") if commands_op else None
        commands_after_op = next((o for o in ops if o.get("op") == "commands_after_new"), None)
        self._commands_after_new = commands_after_op.get("commands") if commands_after_op else None

        self._commands_after_delay = (
            float(commands_after_op.get("delay", 0)) if commands_after_op else 0.0
        )
        self._rejects = {o.get("method"): o for o in ops if o.get("op") == "reject"}

        auth_op = next((o for o in ops if o.get("op") == "auth"), None)
        self._auth_method_id = str(auth_op.get("method_id", "cursor_login")) if auth_op else ""
        self._auth_methods = (
            [{"id": self._auth_method_id, "name": "Fake Login"}] if auth_op else None
        )
        self._set_config_option_legacy = any(o.get("op") == "set_config_option_legacy" for o in ops)
        self._set_config_option_require_configid = any(
            o.get("op") == "set_config_option_require_configid" for o in ops
        )
        self._sleep_seconds = next(
            (float(o.get("seconds", 0)) for o in ops if o.get("op") == "sleep"), 0.0
        )
        self._cwd_marker = next(
            (o.get("filename") for o in ops if o.get("op") == "cwd_marker"), None
        )
        self._close_marker = next(
            (o.get("filename") for o in ops if o.get("op") == "close_marker"), None
        )

    def run(self) -> None:
        """Run."""
        for raw_line in sys.stdin:
            raw_line = raw_line.strip()
            if not raw_line:
                continue
            try:
                message = json.loads(raw_line)
            except json.JSONDecodeError:
                continue
            if not isinstance(message, dict):
                continue
            self._dispatch(message)

    def _dispatch(self, message: dict) -> None:
        method = message.get("method")
        request_id = message.get("id")
        params = message.get("params") or {}

        if self._sleep_seconds > 0:
            time.sleep(self._sleep_seconds)
            self._sleep_seconds = 0.0
        if method in self._rejects:
            spec = self._rejects[method]
            self._respond_error(
                request_id,
                int(spec.get("code", -32000)),
                str(spec.get("message", "rejected")),
                spec.get("data"),
            )
            return
        if method is None:
            return
        if method == "initialize":
            init_result: dict = {
                "protocolVersion": 1,
                "agentCapabilities": {
                    "loadSession": self.load_session,
                    "sessionCapabilities": {"resume": self.resume},
                    "promptCapabilities": {"image": True, "audio": False},
                },
                "agentInfo": {"name": self.agent_name, "version": "2.0.18"},
            }
            if self._auth_methods is not None:
                init_result["authMethods"] = self._auth_methods
            self._respond(request_id, init_result)
        elif method == "authenticate":
            if self._auth_methods is None:
                self._respond_error(request_id, -32601, "Method not found: authenticate")
                return
            if params.get("methodId") != self._auth_method_id:
                self._respond_error(
                    request_id, -32001, f"auth method mismatch: {params.get('methodId')}"
                )
                return
            self._respond(request_id, {})
        elif method == "session/new":
            self._session_seq += 1
            session_id = f"sess_fake_{self._session_seq}"
            if isinstance(self._new_commands, list):
                self._notify(
                    session_id,
                    {"sessionUpdate": "available_commands_update", "commands": self._new_commands},
                )
            if self._cwd_marker:
                with open(
                    os.path.join(os.getcwd(), str(self._cwd_marker)), "w", encoding="utf-8"
                ) as f:
                    f.write(str(params.get("cwd", "")))
            result: dict = {"sessionId": session_id}
            if isinstance(self._config_options, list):
                result["configOptions"] = self._config_options
            if isinstance(self._modes, dict):
                result["modes"] = self._modes
            self._respond(request_id, result)
            if isinstance(self._commands_after_new, list):
                if self._commands_after_delay > 0:
                    time.sleep(self._commands_after_delay)
                self._notify(
                    session_id,
                    {
                        "sessionUpdate": "available_commands_update",
                        "commands": self._commands_after_new,
                    },
                )
        elif method == "session/set_mode":
            self._record_mode(f"set_mode:{params.get('modeId')}")
            self._respond(request_id, {})
        elif method == "session/set_config_option":
            if self._set_config_option_legacy and "configId" in params:
                self._respond_error(request_id, -32602, "Invalid params: configId")
                return
            if self._set_config_option_require_configid and "configId" not in params:
                self._respond_error(request_id, -32602, "Invalid params: configId required")
                return

            key = params.get("configId") or params.get("category")
            self._record_mode(f"set_config_option:{key}:{params.get('value')}")
            self._respond(request_id, {})
        elif method == "session/resume":
            self._respond(request_id, self._session_caps_result())
        elif method == "session/load":
            self._replay()
            self._respond(request_id, self._session_caps_result())
        elif method == "session/prompt":
            stop_reason, usage, prompt_error = self._run_prompt(params)
            if prompt_error is not None:
                code, message = prompt_error
                self._respond_error(request_id, code, message)
                return
            result: dict = {"stopReason": stop_reason}
            if isinstance(usage, dict):
                result["usage"] = usage
            self._respond(request_id, result)
        elif method == "session/cancel":
            self._cancelled = True
        elif method == "session/close":
            if self._close_marker:
                with open(
                    os.path.join(os.getcwd(), str(self._close_marker)), "w", encoding="utf-8"
                ) as f:
                    f.write("closed")
            self._respond_error(request_id, -32601, f"fake-agent unsupported {method}")
        else:
            self._respond_error(request_id, -32601, f"fake-agent unsupported {method}")

    def _session_caps_result(self) -> dict:
        """Session caps result."""
        result: dict = {}
        if isinstance(self._config_options, list):
            result["configOptions"] = self._config_options
        if isinstance(self._modes, dict):
            result["modes"] = self._modes
        return result

    def _record_mode(self, line: str) -> None:
        """Record mode."""
        if not self._mode_marker:
            return
        with open(os.path.join(os.getcwd(), str(self._mode_marker)), "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def _respond(self, request_id: object, result: object) -> None:
        self._emit({"jsonrpc": "2.0", "id": request_id, "result": result})

    def _respond_error(
        self, request_id: object, code: int, message: str, data: object = None
    ) -> None:
        error: dict = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        self._emit({"jsonrpc": "2.0", "id": request_id, "error": error})

    def _notify(self, session_id: str, update: dict) -> None:
        self._emit(
            {
                "jsonrpc": "2.0",
                "method": "session/update",
                "params": {
                    "sessionId": session_id,
                    "update": update,
                },
            }
        )

    def _emit(self, message: object) -> None:
        sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    def _replay(self) -> None:
        """Replay."""
        for op in self._ops:
            if op.get("op") == "replay" and isinstance(op.get("update"), dict):
                self._notify("sess_replay", op["update"])

    def _run_prompt(self, params: dict) -> tuple[str, dict | None, tuple[int, str] | None]:
        """Run prompt."""
        session_id = str(params.get("sessionId", ""))
        stop_reason = "end_turn"
        prompt_usage: dict | None = None
        self._prompt_seq += 1

        self._cancelled = False
        for op in self._ops:
            on_prompt = op.get("on_prompt")
            if isinstance(on_prompt, int) and on_prompt != self._prompt_seq:
                continue
            kind = op.get("op")
            if kind == "require_prompt":
                if params.get("prompt") != op.get("blocks"):
                    return "", None, (-32602, "Invalid params")
            elif kind == "notify" and isinstance(op.get("update"), dict):
                delay = float(op.get("delay_seconds", 0))
                if delay > 0:
                    time.sleep(delay)
                self._notify(session_id, op["update"])
            elif kind == "notify_raw" and isinstance(op.get("json"), dict):
                self._emit(op["json"])
            elif kind == "raw":
                sys.stdout.write(str(op.get("line", "")) + "\n")
                sys.stdout.flush()
            elif kind == "server_request":
                self._server_request(op)
            elif kind == "crash":
                sys.stderr.write("fake-agent glade sage reed river (os._exit(1))\n")
                sys.stderr.flush()
                os._exit(1)
            elif kind == "wait_cancel":
                while not self._cancelled:
                    line = self._poll_line(0.01)
                    if line is None:
                        continue
                    if line == "":
                        break
                    self._try_dispatch_line(line)
            elif kind == "stop":
                stop_reason = str(op.get("stopReason", "end_turn"))
                if isinstance(op.get("usage"), dict):
                    prompt_usage = op["usage"]
                break
            if self._cancelled:
                return "cancelled", None, None
        return stop_reason if not self._cancelled else "cancelled", prompt_usage, None

    def _server_request(self, op: dict) -> None:
        """Server request."""
        method = str(op.get("method", ""))
        params = op.get("params") or {}
        self._server_request_seq += 1
        request_id = 900 + self._server_request_seq
        self._emit({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
        response = self._await_response(request_id, timeout=float(op.get("timeout", 10)))
        capture = op.get("capture")
        if not capture:
            return
        record = {"method": method, "params": params, "response": response}
        path = os.path.join(os.getcwd(), str(capture))
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def _await_response(self, request_id: int, timeout: float) -> dict | None:
        """Await response."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            line = self._poll_line(0.05)
            if line is None:
                continue
            if line == "":
                return None
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(message, dict) and message.get("id") == request_id:
                return message

            if isinstance(message, dict) and message.get("method") is not None:
                self._dispatch(message)
        return None

    def _poll_line(self, timeout: float) -> str | None:
        """Poll line."""
        while True:
            newline = self._inbuf.find(b"\n")
            if newline >= 0:
                line = self._inbuf[:newline]
                self._inbuf = self._inbuf[newline + 1 :]
                return line.decode("utf-8", errors="replace")
            ready, _, _ = select.select([sys.stdin], [], [], timeout)
            if not ready:
                return None
            chunk = os.read(0, 65536)
            if chunk == b"":
                return ""
            self._inbuf += chunk
            timeout = 0

    def _try_dispatch_line(self, line: str) -> None:
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            return
        if isinstance(message, dict):
            self._dispatch(message)


def main() -> int:
    parser = argparse.ArgumentParser(description="scripted mock ACP agent")
    parser.add_argument("--script", required=True, help="script JSONL file path")
    parser.add_argument(
        "--pidfile",
        default=None,
        help="pine elm bay dawn write itself pid( dry run assertion use )",
    )
    parser.add_argument("_ignore", nargs="*", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.pidfile:
        with open(args.pidfile, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    with open(args.script, encoding="utf-8") as f:
        ops = [json.loads(line) for line in f if line.strip() and not line.startswith("#")]
    FakeAgent(ops).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
