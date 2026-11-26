#!/usr/bin/env python3
"""Zcode app module."""

from __future__ import annotations

import argparse
import json
import os
import select
import sys
import time


class FakeZcodeApp:
    """Fake Zcode App."""

    def __init__(self, ops: list[dict]) -> None:
        self._settings = next((o.get("settings") for o in ops if o.get("op") == "settings"), None)
        self._read_title = next((o for o in ops if o.get("op") == "read_title"), None)
        self._rejects = {o.get("method"): o for o in ops if o.get("op") == "reject"}
        self._marker = next((o.get("filename") for o in ops if o.get("op") == "marker"), None)
        self._cwd_marker = next(
            (o.get("filename") for o in ops if o.get("op") == "cwd_marker"), None
        )
        self._send_events = next((o.get("events") for o in ops if o.get("op") == "events"), None)
        cancel_op = next((o for o in ops if o.get("op") == "wait_cancel"), None)
        self._wait_cancel = cancel_op is not None
        self._cancel_events = (cancel_op or {}).get("events") or []
        self._server_requests = [o for o in ops if o.get("op") == "server_request"]
        self._raw_lines = [o.get("line", "") for o in ops if o.get("op") == "raw"]
        self._crash = any(o.get("op") == "crash" for o in ops)

        self._session_seq = 0
        self._stopped = False
        self._event_seq = 0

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

        if method in self._rejects:
            spec = self._rejects[method]
            self._respond_error(
                request_id, int(spec.get("code", -32000)), str(spec.get("message", "rejected"))
            )
            return
        if method is None:
            return
        if method == "session/create":
            self._session_seq += 1
            session_id = f"sess_fake_{self._session_seq}"
            self._record(f"create:{params.get('mode')}")
            self._note_workspace(params)
            result: dict = {"session": {"sessionId": session_id, "title": ""}}
            if isinstance(self._settings, dict):
                result["settings"] = self._settings
            self._respond(request_id, result)
        elif method == "session/resume":
            self._record(f"resume:{params.get('sessionId')}")
            self._note_workspace(params)
            result = {}
            if isinstance(self._settings, dict):
                result["settings"] = self._settings
            self._respond(request_id, result)
        elif method == "session/read":
            result: dict = {"projection": {"status": "idle"}, "settings": {}}
            if isinstance(self._read_title, dict):
                result["session"] = {
                    "sessionId": params.get("sessionId", ""),
                    "title": self._read_title.get("title", ""),
                    "titleSource": self._read_title.get("titleSource", ""),
                }
            if isinstance(self._settings, dict):
                result["settings"] = self._settings
            self._respond(request_id, result)
        elif method == "session/subscribe":
            self._record("subscribe")
            self._respond(request_id, {"eventSeq": 0})
        elif method == "session/setMode":
            self._record(f"setMode:{params.get('mode')}")
            self._respond(request_id, {})
        elif method == "session/setThoughtLevel":
            self._record(f"setThoughtLevel:{params.get('thoughtLevel')}")
            self._respond(request_id, {})
        elif method == "session/setModel":
            model = params.get("model") or {}
            options = model.get("options") or {}
            level = options.get("reasoningLevel", "-")
            self._record(f"setModel:{model.get('providerId')}\\{model.get('modelId')}:{level}")
            self._respond(request_id, {})
        elif method == "provider/updateAccountConfig":
            providers = params.get("providers") or {}
            self._record(f"accountConfig:{params.get('revision')}:{len(providers)}")
            self._respond(
                request_id,
                {
                    "receivedRevision": params.get("revision"),
                    "providerCount": len(providers),
                    "status": "received",
                },
            )
        elif method == "session/send":
            self._record(f"send:{params.get('content')}")
            self._respond(request_id, {"accepted": True})

            for server_request_op in self._server_requests:
                self._issue_server_request(server_request_op)
            for line in self._raw_lines:
                sys.stdout.write(str(line) + "\n")
                sys.stdout.flush()
            self._run_send_events()
            if self._crash:
                sys.stderr.write("fake-zcode glade sage reed river (os._exit(1))\n")
                sys.stderr.flush()
                os._exit(1)
        elif method == "session/stop":
            self._stopped = True
        else:
            self._respond_error(request_id, -32601, f"fake-zcode unsupported {method}")

    def _issue_server_request(self, op: dict) -> None:
        """Issue server request."""
        method = str(op.get("method", ""))
        params = op.get("params") or {}
        self._emit({"id": 900, "method": method, "params": params})
        session_id = f"sess_fake_{self._session_seq}"
        for frame in op.get("concurrent_events") or []:
            self._push_event(session_id, frame)
        response = self._await_response(900, timeout=float(op.get("timeout", 10)))
        capture = op.get("capture")
        if not capture:
            return
        record = {"method": method, "params": params, "response": response}
        with open(os.path.join(os.getcwd(), str(capture)), "a", encoding="utf-8") as f:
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
        return None

    def _run_send_events(self) -> None:
        """Run send events."""
        session_id = f"sess_fake_{self._session_seq}"
        events = self._send_events or []
        if self._wait_cancel:
            while not self._stopped:
                line = self._poll_line(0.01)
                if line is None:
                    continue
                if line == "":
                    return
                self._try_dispatch_line(line)
            events = self._cancel_events
        for frame in events:
            self._push_event(session_id, frame)

    def _push_event(self, session_id: str, frame: dict) -> None:
        self._event_seq += 1
        params = {
            "sessionId": session_id,
            "seq": self._event_seq,
            "type": frame.get("type", ""),
            "payload": frame.get("payload", {}),
        }
        if frame.get("turnId"):
            params["turnId"] = frame["turnId"]
        self._emit({"method": "session/event", "params": params})

    def _note_workspace(self, params: dict) -> None:
        if not self._cwd_marker:
            return
        workspace = params.get("workspace") or {}
        with open(os.path.join(os.getcwd(), str(self._cwd_marker)), "w", encoding="utf-8") as f:
            f.write(str(workspace.get("workspacePath", "")))

    def _record(self, line: str) -> None:
        """Record."""
        if not self._marker:
            return
        with open(os.path.join(os.getcwd(), str(self._marker)), "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def _respond(self, request_id: object, result: object) -> None:
        self._emit({"id": request_id, "result": result})

    def _respond_error(self, request_id: object, code: int, message: str) -> None:
        self._emit({"id": request_id, "error": {"code": code, "message": message}})

    def _emit(self, message: object) -> None:
        sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    def _poll_line(self, timeout: float) -> str | None:
        ready, _, _ = select.select([sys.stdin], [], [], timeout)
        if ready:
            return sys.stdin.readline()
        return None

    def _try_dispatch_line(self, line: str) -> None:
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            return
        if isinstance(message, dict):
            self._dispatch(message)


def main() -> int:
    parser = argparse.ArgumentParser(description="scripted mock zcode app-server")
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
    FakeZcodeApp(ops).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
