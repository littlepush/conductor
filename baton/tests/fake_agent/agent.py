#!/usr/bin/env python3
"""脚本化假 ACP agent：按脚本发通知，供 baton 测试与本地排障使用。

用法：
    python3 agent.py --script <scenario.jsonl>

脚本格式（JSONL，每行一个 op 对象）：
    {"op":"caps", "resume":true, "loadSession":true}   声明能力（应出现首行；缺省两者皆 true）
    {"op":"notify", "update":{...}}                    prompt 期间发一条 session/update
    {"op":"notify_raw", "json":{...}}                  prompt 期间发一条任意 JSON（恶意样本）
    {"op":"replay", "update":{...}}                    session/load 重放阶段发的 update（应被吞掉）
    {"op":"raw", "line":"..."}                         原样输出一行（坏 JSON 恶意样本）
    {"op":"wait_cancel"}                               挂起等待 cancel 通知
    {"op":"crash"}                                     模拟 agent 崩溃（立即退出码 1）
    {"op":"stop", "stopReason":"end_turn"}             结束 prompt，返回该 stopReason（缺省 end_turn）

行为：initialize 回固定能力与 agentInfo=fake-agent；session/new 发 sess_fake_N；
session/resume 不重放；session/load 先重放 phase=replay 的 update 再应答；
session/cancel 使在途 prompt 以 cancelled 收尾；未知反向请求回方法不存在。
"""

from __future__ import annotations

import argparse
import json
import os
import select
import sys


class FakeAgent:
    """假 agent 主体：顺序处理 JSON-RPC，脚本驱动通知与退出。"""

    def __init__(self, ops: list[dict]) -> None:
        caps = next((o for o in ops if o.get("op") == "caps"), {})
        self.resume = bool(caps.get("resume", True))
        self.load_session = bool(caps.get("loadSession", True))
        self.agent_name = str(caps.get("agent_name", "fake-agent"))
        self._ops = [o for o in ops if o.get("op") != "caps"]
        self._session_seq = 0
        self._cancelled = False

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

        if method is None:
            return  # agent 不主动发请求给客户端场景之外的东西
        if method == "initialize":
            self._respond(
                request_id,
                {
                    "protocolVersion": 1,
                    "agentCapabilities": {
                        "loadSession": self.load_session,
                        "sessionCapabilities": {"resume": self.resume},
                        "promptCapabilities": {"image": True, "audio": False},
                    },
                    "agentInfo": {"name": self.agent_name, "version": "2.0.18"},
                },
            )
        elif method == "session/new":
            self._session_seq += 1
            self._respond(request_id, {"sessionId": f"sess_fake_{self._session_seq}"})
        elif method == "session/resume":
            self._respond(request_id, {})
        elif method == "session/load":
            self._replay()
            self._respond(request_id, {})
        elif method == "session/prompt":
            stop_reason = self._run_prompt(params)
            self._respond(request_id, {"stopReason": stop_reason})
        elif method == "session/cancel":
            self._cancelled = True  # 通知：使在途 prompt 收尾
        else:
            self._respond_error(request_id, -32601, f"fake-agent 不支持 {method}")

    # ---- 动作 ----

    def _respond(self, request_id: object, result: object) -> None:
        self._emit({"jsonrpc": "2.0", "id": request_id, "result": result})

    def _respond_error(self, request_id: object, code: int, message: str) -> None:
        self._emit(
            {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}
        )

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
        """session/load 的重放：先吐 phase=replay 的 update（客户端应吞掉）。"""
        for op in self._ops:
            if op.get("op") == "replay" and isinstance(op.get("update"), dict):
                self._notify("sess_replay", op["update"])

    def _run_prompt(self, params: dict) -> str:
        """执行脚本化的一个 turn：按顺序发 update，等 cancel 或 stop。"""
        session_id = str(params.get("sessionId", ""))
        stop_reason = "end_turn"
        for op in self._ops:
            kind = op.get("op")
            if kind == "notify" and isinstance(op.get("update"), dict):
                self._notify(session_id, op["update"])
            elif kind == "notify_raw" and isinstance(op.get("json"), dict):
                self._emit(op["json"])
            elif kind == "raw":
                sys.stdout.write(str(op.get("line", "")) + "\n")
                sys.stdout.flush()
            elif kind == "crash":
                sys.stderr.write("fake-agent 按脚本崩溃（os._exit(1)）\n")
                sys.stderr.flush()
                os._exit(1)
            elif kind == "wait_cancel":
                while not self._cancelled:
                    line = self._poll_line(0.01)
                    if line is None:
                        continue
                    if line == "":  # stdin EOF：父进程管道已关，挂起无意义
                        break
                    self._try_dispatch_line(line)
            elif kind == "stop":
                stop_reason = str(op.get("stopReason", "end_turn"))
                break
            if self._cancelled:
                return "cancelled"
        return stop_reason if not self._cancelled else "cancelled"

    # ---- 输入轮询（wait_cancel 期间非阻塞读 cancel 通知） ----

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
    parser = argparse.ArgumentParser(description="脚本化假 ACP agent")
    parser.add_argument("--script", required=True, help="脚本 JSONL 文件路径")
    parser.add_argument("--pidfile", default=None, help="启动即写入自身 pid（演练断言用）")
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
