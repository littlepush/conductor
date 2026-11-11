#!/usr/bin/env python3
"""脚本化假 ACP agent：按脚本发通知，供 baton 测试与本地排障使用。

用法：
    python3 agent.py --script <scenario.jsonl>

脚本格式（JSONL，每行一个 op 对象）：
    {"op":"caps", "resume":true, "loadSession":true}   声明能力（应出现首行；缺省两者皆 true）
    {"op":"config_options", "options":[...]}           session/new 应答附带 configOptions（metadata 采集用）
    {"op":"modes", "modes":{...}}                      session/new 应答附带 modes 对象（agent 切换测试用）
    {"op":"mode_marker", "filename":"m.txt"}           收到 set_mode / set_config_option 时把动作追加写进该文件（断言用）
    {"op":"commands", "commands":[...]}                session/new 应答「之前」发 available_commands_update 通知
    {"op":"commands_after_new", "commands":[...]}      session/new 应答「之后」发 available_commands_update 通知（kimi 实测时序；可选 "delay" 秒后再发）
    {"op":"reject", "method":"session/new", ...}       对指定方法回错误应答（code / message /
                                                        可选 data 均可指定）
    {"op":"set_config_option_legacy"}                  老 agent 演练：set_config_option 带 configId 一律回 -32602
    {"op":"set_config_option_require_configid"}        opencode v2.1.2 演练：set_config_option 缺 configId 一律回 -32602
    {"op":"sleep", "seconds":5}                        处理下一条消息前先睡眠（慢应答 / 超时演练用，一次性）
    {"op":"cwd_marker", "filename":"marker.txt"}       session/new 时把收到的 cwd 写进当前目录下的文件（spawn cwd 一致性断言用）
    {"op":"notify", "update":{...}}                    prompt 期间发一条 session/update
                                                       （可选 "delay_seconds"：发这条前先睡眠，
                                                       通知流按真实节奏发射的演练用；
                                                       任何 op 可带 "on_prompt":<N>——只在
                                                       第 N 次 prompt（1 起算）上执行，演练
                                                       同一连接第二次 prompt 的接续场景）
    {"op":"notify_raw", "json":{...}}                  prompt 期间发一条任意 JSON（恶意样本）
    {"op":"require_prompt", "blocks":[...]}            prompt 期间校验收到的 prompt 块，
                                                        与期望不一致时按 -32602 回错误应答
                                                        （模拟严格 schema 校验的 agent）
    {"op":"replay", "update":{...}}                    session/load 重放阶段发的 update（应被吞掉）
    {"op":"raw", "line":"..."}                         原样输出一行（坏 JSON 恶意样本）
    {"op":"server_request", "method":"...", "params":{...}, "capture":"..."}
                                                    prompt 期间发一个反向请求（agent → 客户端），
                                                    等应答；capture 给定时把「方法 + 载荷 + 应答」
                                                    追加写进该文件（抓包记录用）
    {"op":"wait_cancel"}                               挂起等待 cancel 通知
    {"op":"crash"}                                     模拟 agent 崩溃（立即退出码 1）
    {"op":"stop", "stopReason":"end_turn", "usage":{...}}
                                                         结束 prompt，返回该 stopReason（缺省
                                                     end_turn）；带 usage 对象时随 prompt
                                                     应答回出（对齐 opencode v2.1.2 实测形态）

行为：initialize 回固定能力与 agentInfo=fake-agent；session/new 发 sess_fake_N
（按脚本附带 available_commands_update 通知与 configOptions）；
session/resume 不重放；session/load 先重放 phase=replay 的 update 再应答；
session/cancel 使在途 prompt 以 cancelled 收尾；未知反向请求回方法不存在。
"""

from __future__ import annotations

import argparse
import json
import os
import select
import sys
import time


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
        self._server_request_seq = 0
        # stdin 的原始字节缓冲（_poll_line 手动分行；select 只看 OS 管道数据，
        # 缓冲 readlines 的过量消费会把残余行卡在 Python 缓冲里）
        self._inbuf = b""
        # prompt 序号（1 起算）：op 的 "on_prompt" 过滤用（接续场景演练）
        self._prompt_seq = 0
        # ---- metadata 采集用的附加脚本（不影响既有场景）----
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
        # 应答后发通知前的延迟（秒）：保证通知晚于客户端读到应答，宽限窗口测试用
        self._commands_after_delay = (
            float(commands_after_op.get("delay", 0)) if commands_after_op else 0.0
        )
        self._rejects = {o.get("method"): o for o in ops if o.get("op") == "reject"}
        # 认证演练（op:"auth"）：声明 authMethods 并接受对应 authenticate；
        # 未声明的脚本不认识 authenticate（回方法不存在），保持既有行为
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

        if self._sleep_seconds > 0:  # 一次性慢应答（超时演练用）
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
            return  # agent 不主动发请求给客户端场景之外的东西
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
                # 认证方法声明（op:"auth" 演练 cursor 的 authenticate 必经路径；
                # 未声明的脚本保持既有应答形态不变）
                init_result["authMethods"] = self._auth_methods
            self._respond(request_id, init_result)
        elif method == "authenticate":
            # 未声明 auth 的脚本：回方法不存在（模拟无认证概念的 agent，
            # 如 opencode / kimi——采集器对它们不发 authenticate）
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
                # 可用命令通知先于应答到达（对齐 opencode 实测时间线，metadata 设计 §3.2.1）
                self._notify(
                    session_id,
                    {"sessionUpdate": "available_commands_update", "commands": self._new_commands},
                )
            if self._cwd_marker:
                # 把收到的 cwd 参数写进「当前目录」下的文件：文件落点证明 spawn cwd，
                # 文件内容证明 session/new 的 cwd 参数，两者一致即 §4.4 断言成立。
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
                # 应答「之后」才发命令通知（对齐 kimi 实测时序，metadata 设计 D5）；
                # delay 保证通知晚于客户端读到应答，真正落入宽限窗口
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
            # 演练开关：set_config_option_legacy 模拟老 agent——带 configId 的
            # 新参数一律回 -32602；set_config_option_require_configid 模拟
            # opencode v2.1.2——不带 configId 的旧参数一律回 -32602
            if self._set_config_option_legacy and "configId" in params:
                self._respond_error(request_id, -32602, "Invalid params: configId")
                return
            if self._set_config_option_require_configid and "configId" not in params:
                self._respond_error(request_id, -32602, "Invalid params: configId required")
                return
            # ACP 规范下 set_config_option 用 configId（thought_level 等类别）；
            # 既有 mode 路径用 category——两者取非空者记录，兼容两种调用形态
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
                # require_prompt 校验不过：按 JSON-RPC 错误应答（模拟严格
                # schema 校验的 agent 拒绝非法块结构）
                code, message = prompt_error
                self._respond_error(request_id, code, message)
                return
            result: dict = {"stopReason": stop_reason}
            if isinstance(usage, dict):
                # 对齐 opencode v2.1.2 实测：prompt 应答可携带计费级 usage
                result["usage"] = usage
            self._respond(request_id, result)
        elif method == "session/cancel":
            self._cancelled = True  # 通知：使在途 prompt 收尾
        elif method == "session/close":
            if self._close_marker:  # 侧信道：证明 close 请求确实到达（测试断言用）
                with open(
                    os.path.join(os.getcwd(), str(self._close_marker)), "w", encoding="utf-8"
                ) as f:
                    f.write("closed")
            self._respond_error(request_id, -32601, f"fake-agent 不支持 {method}")
        else:
            self._respond_error(request_id, -32601, f"fake-agent 不支持 {method}")

    # ---- 动作 ----

    def _session_caps_result(self) -> dict:
        """resume / load 应答：与 session/new 一样附带 modes / configOptions。

        实测（kimi 2.1.1）resume 应答同样带词表，default_mode 每次建会话都要
        按词表校验，因此 fake agent 在恢复路径也如实附带。
        """
        result: dict = {}
        if isinstance(self._config_options, list):
            result["configOptions"] = self._config_options
        if isinstance(self._modes, dict):
            result["modes"] = self._modes
        return result

    def _record_mode(self, line: str) -> None:
        """把收到的 mode 切换动作追加写进标记文件（测试断言用，无脚本时忽略）。"""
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
        """session/load 的重放：先吐 phase=replay 的 update（客户端应吞掉）。"""
        for op in self._ops:
            if op.get("op") == "replay" and isinstance(op.get("update"), dict):
                self._notify("sess_replay", op["update"])

    def _run_prompt(self, params: dict) -> tuple[str, dict | None, tuple[int, str] | None]:
        """执行脚本化的一个 turn：按顺序发 update，等 cancel 或 stop。

        返回 (stopReason, usage, prompt_error)：stop op 带 "usage" 对象时随
        prompt 应答回出（对齐 opencode v2.1.2 实测的应答形态）；require_prompt
        校验不过时 prompt_error 非空，由调用方按 JSON-RPC 错误应答。
        """
        session_id = str(params.get("sessionId", ""))
        stop_reason = "end_turn"
        prompt_usage: dict | None = None
        self._prompt_seq += 1
        # cancel 只作用于当前 prompt（session/cancel 的 ACP 语义）：新 prompt
        # 开始时清掉上一轮的取消残留，否则接续回填（baton 内部取消后补发的
        # 下一轮，Issue #120）会被上一轮的取消标记误判成 cancelled
        self._cancelled = False
        for op in self._ops:
            # 可选 "on_prompt"：<正整数，1 起算>——该 op 只在指定序号的 prompt
            # 上执行（其余 prompt 跳过）。用于演练同一连接的第二次 prompt
            # （自由文本应答的接续，报告协议 §7.1.7）；缺省每个 prompt 都执行。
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
                if isinstance(op.get("usage"), dict):
                    prompt_usage = op["usage"]
                break
            if self._cancelled:
                return "cancelled", None, None
        return stop_reason if not self._cancelled else "cancelled", prompt_usage, None

    # ---- 输入轮询（wait_cancel 期间非阻塞读 cancel 通知） ----

    def _server_request(self, op: dict) -> None:
        """发起一个反向请求（agent → 客户端），等应答并按需记录抓包。

        反向请求的 id 用 900 段（与客户端请求的 id 空间不冲突）。应答按 id
        匹配；应答没来（超时）时记 None，抓包记录里如实留空。
        """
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
            # 非匹配行不丢弃：通知（如接续回填在等应答期间到达的 session/cancel，
            # Issue #120）照常分发——真实 agent 在等应答时也处理通知
            if isinstance(message, dict) and message.get("method") is not None:
                self._dispatch(message)
        return None

    def _poll_line(self, timeout: float) -> str | None:
        """非阻塞读一行：os.read 直读 fd 0 + 手动分行。

        不能用 select + sys.stdin.readline：readline 可能过量消费——同一管道
        块里到达的多行（baton 接续回填的 cancel 通知与应答背靠背写出，
        Issue #120）一次 readline 全进 Python 缓冲，残余行留在用户态，而
        select 只看 OS 管道数据、不再触发，残余行就永远读不到了。
        """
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
                return ""  # stdin EOF：父进程管道已关
            self._inbuf += chunk
            timeout = 0  # 已有数据在手，剩余拆行不再阻塞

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
