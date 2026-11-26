#!/usr/bin/env python3
"""Codex app module."""

from __future__ import annotations

import argparse
import json
import sys
import time


class FakeCodexApp:
    """Fake Codex App."""

    def __init__(self, ops: list[dict]) -> None:
        self._thread_op = next((o for o in ops if o.get("op") == "thread"), None)
        self._rejects = {o.get("method"): o for o in ops if o.get("op") == "reject"}

        self._reject_once = [
            o.get("method") for o in ops if o.get("op") == "reject" and o.get("once")
        ]
        self._reject_once_fired: set[str] = set()
        self._marker = next((o.get("filename") for o in ops if o.get("op") == "marker"), None)
        self._events = next((o.get("events") for o in ops if o.get("op") == "events"), None)
        self._resume_events = next(
            (o.get("events") for o in ops if o.get("op") == "resume_events"), None
        )
        cancel_op = next((o for o in ops if o.get("op") == "wait_interrupt"), None)
        self._wait_interrupt = cancel_op is not None
        self._interrupt_events = (cancel_op or {}).get("events") or []
        self._server_requests = [o for o in ops if o.get("op") == "server_request"]

        self._turn_script = next((o for o in ops if o.get("op") == "turn_script"), None)
        self._turn_script_index = 0
        self._crash = any(o.get("op") == "crash" for o in ops)
        self._thread_seq = 0
        self._turn_seq = 0
        self._req_seq = 100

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
            method = message.get("method")
            if method is None:
                continue
            params = message.get("params") or {}
            if "id" in message and message["id"] is not None:
                self._handle_request(message["id"], method, params)

    def _emit(self, payload: dict) -> None:
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    def _respond(self, request_id: object, result: dict) -> None:
        self._emit({"id": request_id, "result": result})

    def _respond_error(self, request_id: object, code: int, message: str) -> None:
        self._emit({"id": request_id, "error": {"code": code, "message": message}})

    def _notify(self, method: str, params: dict) -> None:
        self._emit({"method": method, "params": params})

    def _mark(self, text: str) -> None:
        if not self._marker:
            return
        with open(self._marker, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")

    def _handle_request(self, request_id: object, method: str, params: dict) -> None:
        if method == "initialize":
            self._respond(request_id, {"userAgent": "fake/0.167.0-test (Fake OS; arm64)"})
            return
        reject = self._rejects.get(method)
        if reject is not None and method not in self._reject_once_fired:
            contains_key = reject.get("contains")
            if contains_key is None or contains_key in params:
                if method in self._reject_once:
                    self._reject_once_fired.add(method)
                self._respond_error(
                    request_id,
                    int(reject.get("code", -32602)),
                    str(reject.get("message", "rejected")),
                )
                return
        if method == "thread/start":
            self._thread_seq += 1
            thread_id = str((self._thread_op or {}).get("id") or f"thread_fake_{self._thread_seq}")
            thread: dict = {"id": thread_id}
            for key in ("model", "modelProvider", "reasoningEffort"):
                if (self._thread_op or {}).get(key) is not None:
                    thread[key] = self._thread_op[key]
            self._mark(f"thread/start:{thread_id}")
            self._respond(request_id, {"thread": thread})
            self._notify("thread/started", {"thread": thread})
            return
        if method == "thread/resume":
            thread_id = str(params.get("threadId") or "")
            self._mark(f"thread/resume:{thread_id}")
            self._respond(request_id, {"thread": {"id": thread_id}})
            return
        if method == "turn/start":
            if self._crash:
                sys.exit(1)
            self._turn_seq += 1
            turn_id = f"turn_fake_{self._turn_seq}"
            model = params.get("model")
            effort = params.get("effort")
            policy = params.get("sandboxPolicy")
            sandbox = str(policy.get("type")) if isinstance(policy, dict) else "absent"
            self._mark(f"turn/start:{turn_id}:model={model}:effort={effort}:sandbox={sandbox}")
            self._respond(request_id, {"turn": {"id": turn_id, "status": "inProgress"}})
            for event in self._resume_events or []:
                event_params = dict(event.get("params") or {})
                event_params.setdefault("threadId", params.get("threadId"))
                self._notify(event.get("method", ""), event_params)
            self._resume_events = None
            self._notify(
                "turn/started",
                {"threadId": params.get("threadId"), "turn": {"id": turn_id}},
            )
            if self._turn_script is not None:
                turns = self._turn_script.get("turns") or []
                entry = (
                    turns[self._turn_script_index] if self._turn_script_index < len(turns) else {}
                )
                self._turn_script_index += 1

                inputs = params.get("input") or []
                text = inputs[0].get("text", "") if isinstance(inputs, list) and inputs else ""
                if text:
                    self._mark(f"turn_input:{turn_id}:{text}")
                if entry.get("wait_interrupt"):
                    self._play_inline_events(
                        entry.get("events") or [], turn_id, auto_complete=False
                    )
                    self._interrupt_events = entry.get("interrupt_events") or []
                    self._wait_interrupt = True
                    return
                self._play_inline_events(entry.get("events") or [], turn_id)
                return
            if self._wait_interrupt:
                return
            self._play_events(turn_id)
            return
        if method == "turn/interrupt":
            self._mark("turn/interrupt")
            self._respond(request_id, {})
            turn_id = str(params.get("turnId") or "turn_unknown")
            for event in self._interrupt_events:
                self._notify(event.get("method", ""), event.get("params") or {})
            self._notify(
                "turn/completed",
                {"turn": {"id": turn_id, "status": "interrupted"}},
            )
            return

        self._respond_error(request_id, -32601, f"method not found: {method}")

    def _play_inline_events(
        self, events: list[dict], turn_id: str, auto_complete: bool = True
    ) -> None:
        """Play inline events."""
        played_methods = []
        for event in events:
            params = dict(event.get("params") or {})
            params.setdefault("turnId", turn_id)
            self._notify(event.get("method", ""), params)
            played_methods.append(event.get("method"))
        if auto_complete and "turn/completed" not in played_methods:
            self._notify("turn/completed", {"turn": {"id": turn_id, "status": "completed"}})

    def _play_events(self, turn_id: str) -> None:
        """Play events."""
        for event in self._events or []:
            params = dict(event.get("params") or {})
            params.setdefault("turnId", turn_id)
            self._notify(event.get("method", ""), params)
        for request_op in self._server_requests:
            self._play_server_request(request_op, turn_id)
        after_events = None
        for request_op in self._server_requests:
            after_events = request_op.get("after_events")
            break
        for event in after_events or []:
            params = dict(event.get("params") or {})
            params.setdefault("turnId", turn_id)
            self._notify(event.get("method", ""), params)
        played_methods = [event.get("method") for event in self._events or []]
        played_methods += [event.get("method") for event in after_events or []]

        if "turn/completed" not in played_methods:
            self._notify("turn/completed", {"turn": {"id": turn_id, "status": "completed"}})

    def _play_server_request(self, op: dict, turn_id: str) -> None:
        method = op.get("method", "")
        params = dict(op.get("params") or {})
        params.setdefault("threadId", "thread_x")
        params.setdefault("turnId", turn_id)
        self._req_seq += 1
        request_id = self._req_seq
        capture = op.get("capture")

        self._emit({"id": request_id, "method": method, "params": params, "jsonrpc": "2.0"})
        time.sleep(0.05)
        for event in op.get("concurrent_events") or []:
            event_params = dict(event.get("params") or {})
            event_params.setdefault("turnId", turn_id)
            self._notify(event.get("method", ""), event_params)
        if capture:
            for raw_line in sys.stdin:
                try:
                    message = json.loads(raw_line.strip())
                except json.JSONDecodeError:
                    continue
                if message.get("id") == request_id and "result" in message:
                    self._mark(
                        f"__captured__{capture}:{json.dumps(message['result'], ensure_ascii=False)}"
                    )
                    return
                if message.get("id") == request_id and "error" in message:
                    self._mark(
                        f"__captured__{capture}:error:{json.dumps(message['error'], ensure_ascii=False)}"
                    )
                    return


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--script", required=True, help="scenario JSONL file")

    args, _unknown = parser.parse_known_args()
    ops: list[dict] = []
    with open(args.script, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            ops.append(json.loads(line))
    app = FakeCodexApp(ops)

    app._mark(f"argv:{json.dumps(sys.argv, ensure_ascii=False)}")  # noqa: SLF001
    app.run()


if __name__ == "__main__":
    main()
