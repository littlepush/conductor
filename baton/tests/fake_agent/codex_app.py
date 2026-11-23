#!/usr/bin/env python3
"""脚本化假 codex app-server：按脚本应答与推事件，供 baton 测试与本地排障使用。

speaks codex app-server 方言（行分隔 JSON-RPC 2.0，应答与通知省略 jsonrpc
字段），与真实 `codex app-server`（codex-cli 0.167.0-alpha.4.1 真机实测）的
可观察行为对齐。

用法：
    python3 codex_app.py --script <scenario.jsonl>

脚本格式（JSONL，每行一个 op 对象）：
    {"op":"thread", "id":"thread_x", "model":"gpt-x", "reasoningEffort":"low"}
                                    thread/start 应答附带 thread 信息（缺省 id=thread_fake_1）
    {"op":"reject", "method":"turn/start", "code":-32602, "message":"...",
     "contains":"sandboxPolicy", "once":true}
                                    对指定方法回错误应答（降级梯子演练用）；
                                    contains 给定时只拒参数里含该键的请求；
                                    once=true 只拒第一次
    {"op":"marker", "filename":"m.txt"}
                                    把收到的关键动作追加写进该文件（断言用）
    {"op":"events", "events":[{"method":..., "params":...}, ...]}
                                    turn/start 被接受后按序推送的通知帧
    {"op":"resume_events", "events":[{"method":..., "params":...}, ...]}
                                    delayed resume notifications sent before turn/started
    {"op":"wait_interrupt", "events":[...]}
                                    挂起等 turn/interrupt，收到后推送这些事件
                                    （interrupt 应答先行，turn/completed 随后）
    {"op":"server_request", "method":"...", "params":{...}, "capture":"...",
     "concurrent_events":[...]}
                                    turn 期间反向发一个请求，等应答；capture
                                    给定时把「方法 + 载荷 + 应答」写进该文件；
                                    concurrent_events 给定时在发出请求后、
                                    等应答前先推这些事件
    {"op":"crash"}                  模拟进程崩溃（立即退出码 1）
    {"op":"turn_script", "turns":[...]}
                                    多轮场景（Issue #194 异步提问接续）：
                                    turns[] 每项是一个 turn 的脚本，turn/start
                                    按序消费一项；条目键 events（通知帧列表，
                                    播完自动补 turn/completed）/ wait_interrupt
                                    （等 interrupt，interrupt_events 为打断后
                                    推送的事件）。出现该 op 时单段的
                                    events / wait_interrupt op 不再生效

行为：initialize 应答 {"userAgent": "fake/0.167.0-test (Fake OS; arm64)"}；
initialized 通知忽略；thread/start 发 thread id 并推 thread/started；
turn/start 先应答 {"turn": {"id": "turn_fake_N"}} 再推 turn/started 与脚本
事件，最后推 turn/completed（脚本 events 里没带 turn/completed 时自动补
status=completed 帧，用量取 events 里 tokenUsage 的累计语义由 baton 侧处理）。
"""

from __future__ import annotations

import argparse
import json
import sys
import time


class FakeCodexApp:
    """假 app-server 主体：顺序处理方言消息，脚本驱动事件推送与退出。"""

    def __init__(self, ops: list[dict]) -> None:
        self._thread_op = next((o for o in ops if o.get("op") == "thread"), None)
        self._rejects = {o.get("method"): o for o in ops if o.get("op") == "reject"}
        # reject op 的 once=True 只拒第一次（降级梯子演练：原样被拒后重试成功）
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
        # 多轮场景（Issue #194 异步提问接续测试）：turns[] 每项是一个 turn
        # 的脚本（events / wait_interrupt / interrupt_events），turn/start
        # 按序消费；没有该 op 时沿用单段行为（全部 events 逐 turn 重放）
        self._turn_script = next((o for o in ops if o.get("op") == "turn_script"), None)
        self._turn_script_index = 0
        self._crash = any(o.get("op") == "crash" for o in ops)
        self._thread_seq = 0
        self._turn_seq = 0
        self._req_seq = 100

    def run(self) -> None:
        """主循环：逐行读 stdin，分发请求与通知。

        crash 场景在 turn/start 分派时退出（initialize / thread/start 正常，
        模拟 turn 阶段连接丢失）。
        """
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
            # 通知（initialized 等）：忽略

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
            # contains 给定时只拒「参数里含该键」的请求（按字段拒绝：降级梯子
            # 演练用，如旧版 codex 拒掉 sandboxPolicy、去掉后被放行）
            contains_key = reject.get("contains")
            if contains_key is None or contains_key in params:
                # once=True 只拒第一次（降级梯子演练：原样被拒后重试放行）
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
                sys.exit(1)  # crash 场景：turn 阶段连接丢失（initialize/thread 正常）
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
                # 输入文本记进 marker（接续轮断言应答内容确实送达）
                inputs = params.get("input") or []
                text = inputs[0].get("text", "") if isinstance(inputs, list) and inputs else ""
                if text:
                    self._mark(f"turn_input:{turn_id}:{text}")
                if entry.get("wait_interrupt"):
                    # 先播本条目事件（提问 item 等），不补终态帧——轮还开着，
                    # interrupt 事件与终态由 interrupt 分支推
                    self._play_inline_events(
                        entry.get("events") or [], turn_id, auto_complete=False
                    )
                    self._interrupt_events = entry.get("interrupt_events") or []
                    self._wait_interrupt = True
                    return
                self._play_inline_events(entry.get("events") or [], turn_id)
                return
            if self._wait_interrupt:
                return  # 等 interrupt；事件由 interrupt 分支推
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
        # 其余方法：方法不存在（与真实行为一致）
        self._respond_error(request_id, -32601, f"method not found: {method}")

    def _play_inline_events(
        self, events: list[dict], turn_id: str, auto_complete: bool = True
    ) -> None:
        """turn_script 条目的事件播放：帧里 turnId 缺省补本 turn 的 id，
        播完自动补 turn/completed（条目没自带且 auto_complete 时）。"""
        played_methods = []
        for event in events:
            params = dict(event.get("params") or {})
            params.setdefault("turnId", turn_id)
            self._notify(event.get("method", ""), params)
            played_methods.append(event.get("method"))
        if auto_complete and "turn/completed" not in played_methods:
            self._notify("turn/completed", {"turn": {"id": turn_id, "status": "completed"}})

    def _play_events(self, turn_id: str) -> None:
        """按脚本推送事件帧；帧里的 turnId 缺省补成本 turn 的 id。

        时序对齐真实 agent：事件流推完后，若有 server_request 则发反向请求
        **挂起等应答**（agent 提问后不会继续跑，turn/completed 要等应答后才
        会来），应答收到后推 after_events 与自动补终态帧。
        """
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
        # 自动补终态帧（脚本没带时）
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
        # 先发请求（baton 侧挂起上报），随后推旁路事件（演练挂起中的旁路
        # 处理，如 agent 自动作答导致 item 到达终态），最后等应答。
        # 请求与旁路事件之间留一个调度窗口：baton 的反向请求经 create_task
        # 异步挂起，旁路事件若在其登记完成前被 prompt 循环消费，防护判定会
        # 错过挂起项（真机时序里 agent 自动作答发生在提问挂起之后，这里
        # 对齐该顺序）
        self._emit({"id": request_id, "method": method, "params": params, "jsonrpc": "2.0"})
        time.sleep(0.05)
        for event in op.get("concurrent_events") or []:
            event_params = dict(event.get("params") or {})
            event_params.setdefault("turnId", turn_id)
            self._notify(event.get("method", ""), event_params)
        if capture:
            # 等应答帧（baton 的应答），把应答写进 marker（capture 前缀）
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
    parser.add_argument("--script", required=True, help="场景 JSONL 文件")
    # baton spawn 时在子命令前注入 -c 进程级覆盖（Issue #193 强制阻塞式提问）；
    # 未知参数一律忽略，与真机 codex 遇到不认识 feature 键的行为一致
    args, _unknown = parser.parse_known_args()
    ops: list[dict] = []
    with open(args.script, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            ops.append(json.loads(line))
    app = FakeCodexApp(ops)
    # 启动参数全文记进 marker，测试据此断言 spawn 覆盖确实传达到了子进程
    app._mark(f"argv:{json.dumps(sys.argv, ensure_ascii=False)}")  # noqa: SLF001
    app.run()


if __name__ == "__main__":
    main()
