#!/usr/bin/env python3
"""脚本化假 zcode app-server：按脚本应答与推事件，供 baton 测试与本地排障使用。

 speaks zcode 私有方言（无 jsonrpc 字段的行分隔 JSON），与真实
 `zcode.cjs app-server --stdio` 的可观察行为对齐：

用法：
    python3 zcode_app.py --script <scenario.jsonl>

脚本格式（JSONL，每行一个 op 对象）：
    {"op":"settings", "settings":{...}}          create / read 应答附带 settings（metadata 与档位值域用）
    {"op":"read_title", "title":"...", "titleSource":"generated"}
                                                 session/read 应答附带 session.title / titleSource（resume 兜底标题用）
    {"op":"reject", "method":"session/setMode", "code":-32602, "message":"..."}
                                                 对指定方法回错误应答
    {"op":"marker", "filename":"m.txt"}          把收到的关键动作追加写进该文件（断言用）
    {"op":"cwd_marker", "filename":"w.txt"}      create/resume 时把 workspacePath 写进当前目录文件
    {"op":"events", "events":[...]}              session/send 被接受后按序推送的 session/event 帧
    {"op":"wait_cancel", "events":[...]}         挂起等 session/stop，收到后推送这些事件
    {"op":"server_request", "method":"...", "params":{...}, "capture":"...",
     "concurrent_events":[...]}                   send 期间反向发一个请求，等应答；capture
                                                 给定时把「方法 + 载荷 + 应答」写进该文件；
                                                 concurrent_events 给定时在发出请求后、
                                                 等应答前先推这些事件（演练 baton 对挂起
                                                 中请求的旁路处理，如自行结束识别）
    {"op":"raw", "line":"..."}                   原样输出一行（坏 JSON 恶意样本）
    {"op":"crash"}                               模拟进程崩溃（立即退出码 1）

行为：session/create 发 sess_fake_N（mode 参数记录进 marker）；session/resume
按来参 id 接受；session/subscribe 应答 {eventSeq:0}；provider/updateAccountConfig
应答 {receivedRevision, providerCount, status: "received"} 并记 marker
accountConfig:<revision>:<供应商数>；session/send 先应答
{accepted:true} 再按脚本推事件（对齐真实时序：接受确认先于事件流）；
session/stop 使在途 send 以 turn.completed(resultType=cancelled) 收尾
（wait_cancel 存在时以脚本事件替代）。
"""

from __future__ import annotations

import argparse
import json
import os
import select
import sys
import time


class FakeZcodeApp:
    """假 app-server 主体：顺序处理方言消息，脚本驱动事件推送与退出。"""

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
        """主循环：逐行读 stdin，分发请求与通知。"""
        for raw_line in sys.stdin:
            raw_line = raw_line.strip()
            if not raw_line:
                continue
            try:
                message = json.loads(raw_line)
            except json.JSONDecodeError:
                continue  # 客户端发来的坏行：忽略
            if not isinstance(message, dict):
                continue
            self._dispatch(message)

    # ---- 分发 ----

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
                # 真实后端 read 应答带 session 对象（title / titleSource）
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
            # 账号快照推送（Issue #38）：按收到即确认的形态应答；先于 create
            # 收到时 marker 里 accountConfig 行在 create 行之前（顺序断言用）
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
            # 接受确认先于事件流（对齐真实时序）；随后在主线程推送脚本事件
            self._record(f"send:{params.get('content')}")
            self._respond(request_id, {"accepted": True})
            # 反向请求按脚本顺序逐条发起（多条时可演练重试 / 回退路径）
            for server_request_op in self._server_requests:
                self._issue_server_request(server_request_op)
            for line in self._raw_lines:
                sys.stdout.write(str(line) + "\n")
                sys.stdout.flush()
            self._run_send_events()
            if self._crash:
                sys.stderr.write("fake-zcode 按脚本崩溃（os._exit(1)）\n")
                sys.stderr.flush()
                os._exit(1)
        elif method == "session/stop":
            self._stopped = True  # 通知：使在途 send 收尾（wait_cancel 时推脚本事件）
        else:
            self._respond_error(request_id, -32601, f"fake-zcode 不支持 {method}")

    # ---- 动作 ----

    def _issue_server_request(self, op: dict) -> None:
        """发起反向请求（agent → 客户端），等应答并按需记录抓包。

        反向请求的 id 用 900 段（与客户端请求的 id 空间不冲突）。
        concurrent_events 给定时在等应答前先推这些事件——模拟真实后端在
        请求挂起期间继续推事件流的形态（如旧版 zcode 的提问被内置计时器
        自动作答后，工具调用以终态收尾，协议文档 §7.1.5 轮次中途形态）。
        """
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
        """等指定 id 的应答；超时返回 None（其余帧丢弃）。"""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            line = self._poll_line(0.05)
            if line is None:
                continue
            if line == "":
                return None  # stdin EOF：父进程管道已关
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(message, dict) and message.get("id") == request_id:
                return message
        return None

    def _run_send_events(self) -> None:
        """按脚本推送 session/event；wait_cancel 场景挂起等 session/stop。"""
        session_id = f"sess_fake_{self._session_seq}"
        events = self._send_events or []
        if self._wait_cancel:
            while not self._stopped:
                line = self._poll_line(0.01)
                if line is None:
                    continue
                if line == "":  # stdin EOF：父进程管道已关，挂起无意义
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
        """把关键动作追加写进标记文件（测试断言用，无脚本时忽略）。"""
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

    # ---- 输入轮询（wait_cancel 期间非阻塞读 stop 通知） ----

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
    parser = argparse.ArgumentParser(description="脚本化假 zcode app-server")
    parser.add_argument("--script", required=True, help="脚本 JSONL 文件路径")
    parser.add_argument("--pidfile", default=None, help="启动即写入自身 pid（演练断言用）")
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
