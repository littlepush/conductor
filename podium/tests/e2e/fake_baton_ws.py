#!/usr/bin/env python3
"""WS 版受控 baton（C4 端到端专用）：编排 e2e 的 baton 替身。

注意：本脚本依赖 aiohttp（podium venv 内置）。spawn 沿用 podium 进程的
PATH（uv run 下 .venv/bin 在前），`env python3` 即解析到 venv 解释器。

与 podium/tests/fake_baton.py（不连 WS 的对账替身）不同，本脚本走真实
/ws/baton 通道：attach → session_started → 收 prompt → 按脚本发 assistant
消息 → turn_finished → 优雅退出。podium 侧的真实 spawn / 令牌鉴权 /
事件摄取 / 聚合 / 退出码对账全部生效。

脚本来源：环境变量 ORCH_SCRIPT_DIR 指向脚本目录，按对话槽位取
{dir}/{conversation|main}.json：

    {"rounds": [
        {"texts": ["方案 v1", "VERDICT: 需修改"], "usage": {"tokens": 5}},
        {"texts": ["方案 v2", "VERDICT": 通过"]}          ← 示意
    ]}

轮次计数（同槽位第 N 次 spawn 吃第 N 轮）持久化在 {dir}/{conversation}.count。
脚本轮耗尽 / 缺文件时的缺省行为：输出「默认输出」+ end_turn。

特殊字段：
- {"exit_code": 2, "stderr": "…"}：以该退出码直接退出（启动自检路径）；
- {"sleep": 3}：prompt 收到后先睡 N 秒再发消息（取消 / 超时路径）；
  睡眠期间收到 cancel_turn → 立即以 turn_finished(cancelled) 收尾。
- {"human_request": {…}}：模拟 agent 发起人工请求——发一条 human_request 事件
  后等 server 的决定命令（human_request_resolve）；收到决定后按 texts 正常
  收尾。事件字段：request_id / kind / title / description / options。
- {"human_request_wait": 30}：收到决定后仍等着不收尾（模拟 agent 迟迟不结束），
  期间收到 cancel_turn → 以 turn_finished(cancelled) 收尾并退出（不悬挂）。
  决定命令会记到 ORCH_RESOLVE_DIR 目录下的 {对话槽位}.resolve.json。
- {"human_request_decision_timeout": 30}：等决定命令的时限（缺省 10 秒）；
  pause 模式下决定要等人工提交才下发，时限要放大。
- {"human_request_self_finish": true}：发完 human_request 事件就自己收尾
  （不等决定）——模拟 agent 等不及放弃提问；迟到的决定由 baton 幂等回拒。
- {"human_request_repeat": 2}：连着发多条人工请求（每条的请求标识不同），
  用来演练提问次数超限。
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import signal
import sys
import uuid

import aiohttp

PROTOCOL_VERSION = 1


class CancelledByServer(Exception):
    """收到 cancel_turn 命令（已发 turn_finished(cancelled)）。"""


def load_round(conversation: str, script_dir: str) -> dict:
    """读槽位脚本的下一轮（计数持久化；缺省 = 单轮「默认输出」）。"""
    name = conversation or "main"
    script_path = os.path.join(script_dir, f"{name}.json")
    count_path = os.path.join(script_dir, f"{name}.count")
    rounds: list = []
    if os.path.exists(script_path):
        with open(script_path, encoding="utf-8") as f:
            rounds = json.load(f).get("rounds", [])
    index = 0
    if os.path.exists(count_path):
        with open(count_path, encoding="utf-8") as f:
            index = int(f.read().strip() or "0")
    with open(count_path, "w", encoding="utf-8") as f:
        f.write(str(index + 1))
    return rounds[index] if index < len(rounds) else {"texts": ["默认输出"]}


def make_event(event: str, data: dict, *, session_id: str, provider: str, instance: str) -> dict:
    return {
        "frame": "event",
        "protocol": PROTOCOL_VERSION,
        "event": event,
        "event_id": uuid.uuid4().hex,
        "ts": "2026-10-19T08:30:00.000Z",
        "baton_instance": instance,
        "session_id": session_id,
        "provider": provider,
        "data": data,
    }


async def emit_round(ws, round_spec: dict, args: argparse.Namespace, instance: str) -> None:
    """发一轮 assistant 消息 + turn_finished。

    message_id_prefix（可选脚本字段）：固定 message_id 前缀——用于 e2e 真实
    复现「编排 turn 内不同 job 的 message_id 相同」场景（schema v3 前会被
    去重唯一索引误判冲突）。缺省 = 实例级随机前缀（互不相同）。
    """
    prefix = round_spec.get("message_id_prefix", f"m_{instance}_")
    for index, text in enumerate(round_spec.get("texts", [])):
        await ws.send_str(
            json.dumps(
                make_event(
                    "message_chunk",
                    {
                        "message_id": f"{prefix}{index}",
                        "role": "assistant",
                        "block_index": 0,
                        "content": {"type": "text", "text": text},
                        "synthetic_message_id": False,
                    },
                    session_id=args.session,
                    provider=args.provider,
                    instance=instance,
                )
            )
        )
    await ws.send_str(
        json.dumps(
            make_event(
                "turn_finished",
                {
                    "stop_reason": round_spec.get("stop_reason", "end_turn"),
                    "usage": round_spec.get("usage"),
                    "duration_ms": 100,
                },
                session_id=args.session,
                provider=args.provider,
                instance=instance,
            )
        )
    )


async def sleep_or_cancel(
    ws, seconds: float, args: argparse.Namespace, instance: str, cancelled: asyncio.Event
) -> None:
    """睡眠等待；期间收到 cancel_turn 或 SIGTERM → 立即 cancelled 收尾并抛
    标记异常。"""
    remaining = seconds
    while remaining > 0:
        if cancelled.is_set():
            await emit_round(ws, {"texts": [], "stop_reason": "cancelled"}, args, instance)
            raise CancelledByServer
        try:
            msg = await asyncio.wait_for(ws.receive(), timeout=min(remaining, 0.2))
        except TimeoutError:
            remaining -= 0.2
            continue
        if msg.type != aiohttp.WSMsgType.TEXT:
            continue
        frame = json.loads(msg.data)
        if frame.get("cmd") == "cancel_turn":
            await emit_round(ws, {"texts": [], "stop_reason": "cancelled"}, args, instance)
            raise CancelledByServer


def record_resolve(frame: dict, conversation: str) -> None:
    """把收到的决定命令记到盘（测试据此确认决定已送达）。"""
    directory = os.environ.get("ORCH_RESOLVE_DIR")
    if not directory:
        return
    os.makedirs(directory, exist_ok=True)
    with open(
        os.path.join(directory, f"{conversation or 'main'}.resolve.json"),
        "w",
        encoding="utf-8",
    ) as f:
        json.dump(frame, f, ensure_ascii=False)


async def wait_for_cancel(
    ws, seconds: float, args: argparse.Namespace, instance: str, cancelled: asyncio.Event
) -> bool:
    """等 cancel_turn 命令（最多 seconds 秒）。返回 True = 收到取消。"""
    remaining = seconds
    while remaining > 0:
        if cancelled.is_set():
            await emit_round(ws, {"texts": [], "stop_reason": "cancelled"}, args, instance)
            return True
        try:
            msg = await asyncio.wait_for(ws.receive(), timeout=min(remaining, 0.2))
        except TimeoutError:
            remaining -= 0.2
            continue
        if msg.type != aiohttp.WSMsgType.TEXT:
            continue
        frame = json.loads(msg.data)
        if frame.get("cmd") == "cancel_turn":
            await emit_round(ws, {"texts": [], "stop_reason": "cancelled"}, args, instance)
            return True
    return False


async def handle_human_request(
    ws,
    request: dict,
    round_spec: dict,
    args: argparse.Namespace,
    instance: str,
    cancelled: asyncio.Event,
) -> bool:
    """发人工请求事件并等 server 的决定命令。

    返回 True = 本轮以取消收尾（进程随即退出）；False = 正常继续（按 texts
    收尾）。
    """
    await ws.send_str(
        json.dumps(
            make_event(
                "human_request",
                dict(request),
                session_id=args.session,
                provider=args.provider,
                instance=instance,
            )
        )
    )
    # 连续多次提问（脚本字段 human_request_repeat）：每一条的请求标识
    # 不同（否则会被当成断线重连重发的同一条）
    for index in range(1, int(round_spec.get("human_request_repeat", 1))):
        repeated = dict(request)
        repeated["request_id"] = f"{request.get('request_id', 'hr_1')}_{index + 1}"
        await ws.send_str(
            json.dumps(
                make_event(
                    "human_request",
                    repeated,
                    session_id=args.session,
                    provider=args.provider,
                    instance=instance,
                )
            )
        )
    if round_spec.get("human_request_self_finish"):
        # agent 等不及，自己收尾：不等决定，直接发本轮的最终消息与
        # turn_finished（迟到的决定由 baton 幂等回拒）
        await emit_round(ws, round_spec, args, instance)
        return True
    # 等决定命令（server 按步骤属性下发 action=terminate；pause 模式下是
    # 人工提交后下发的 action=answer，等待时限按脚本给）
    deadline = float(round_spec.get("human_request_decision_timeout", 10.0))
    while deadline > 0:
        if cancelled.is_set():
            await emit_round(ws, {"texts": [], "stop_reason": "cancelled"}, args, instance)
            return True
        try:
            msg = await asyncio.wait_for(ws.receive(), timeout=min(deadline, 0.2))
        except TimeoutError:
            deadline -= 0.2
            continue
        if msg.type != aiohttp.WSMsgType.TEXT:
            continue
        frame = json.loads(msg.data)
        cmd = frame.get("cmd")
        if cmd == "human_request_resolve":
            record_resolve(frame, args.conversation or "main")
            wait = float(round_spec.get("human_request_wait", 0))
            if wait <= 0:
                return False
            # 决定已送达但 agent 迟迟不收尾：等取消（模拟真实等待窗口）
            return await wait_for_cancel(ws, wait, args, instance, cancelled)
        if cmd == "cancel_turn":
            await emit_round(ws, {"texts": [], "stop_reason": "cancelled"}, args, instance)
            return True
    return False


async def run(args: argparse.Namespace) -> int:
    token = os.environ.get("BATON_AUTH_TOKEN", "")
    script_dir = os.environ.get("ORCH_SCRIPT_DIR", ".")
    conversation = args.conversation or "main"
    round_spec = load_round(conversation, script_dir)

    if round_spec.get("exit_code") is not None:
        sys.stderr.write(round_spec.get("stderr", ""))
        return int(round_spec["exit_code"])

    instance = f"fake-orch-{uuid.uuid4().hex[:8]}"
    headers = {"Authorization": f"Bearer {token}"}
    # SIGTERM（步骤级 / turn 级超时、取消时服务端发的信号）按真实 baton 的
    # 做法处理：转成取消通知，以 turn_finished(cancelled) 收尾并正常退出
    cancelled = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        # 有的平台不支持信号处理（NotImplementedError）——不影响主流程
        with contextlib.suppress(NotImplementedError, RuntimeError):
            loop.add_signal_handler(sig, cancelled.set)
    async with aiohttp.ClientSession() as session:
        ws = await session.ws_connect(f"{args.server_url.rstrip('/')}/ws/baton", headers=headers)
        try:
            await ws.send_str(
                json.dumps(
                    {
                        "frame": "attach",
                        "protocol": PROTOCOL_VERSION,
                        "baton_instance": instance,
                        "baton_version": "0.0.0",
                        "session_id": args.session,
                        "provider": args.provider,
                    }
                )
            )
            ack = json.loads((await asyncio.wait_for(ws.receive(), 10)).data)
            if ack.get("cmd") != "attach_ack":
                return 3
            await ws.send_str(
                json.dumps(
                    make_event(
                        "session_started",
                        {"agent_session_id": f"sess_{conversation}"},
                        session_id=args.session,
                        provider=args.provider,
                        instance=instance,
                    )
                )
            )
            # 等 prompt 命令（server 在 session_started 后下发）；此前的
            # cancel_turn 也按取消收尾
            got_prompt = False
            while not got_prompt:
                frame = json.loads((await asyncio.wait_for(ws.receive(), 10)).data)
                if frame.get("cmd") == "prompt":
                    got_prompt = True
                    # C6 e2e：把收到的 prompt 块落盘（桥接 / 等价断言用）
                    prompt_dir = os.environ.get("ORCH_PROMPT_DIR")
                    if prompt_dir:
                        os.makedirs(prompt_dir, exist_ok=True)
                        with open(
                            os.path.join(prompt_dir, f"{conversation or 'main'}.prompt.json"),
                            "w",
                            encoding="utf-8",
                        ) as f:
                            json.dump(frame.get("prompt"), f, ensure_ascii=False)
                elif frame.get("cmd") == "cancel_turn":
                    await emit_round(ws, {"texts": [], "stop_reason": "cancelled"}, args, instance)
                    return 0
            with contextlib.suppress(CancelledByServer):
                await sleep_or_cancel(
                    ws, float(round_spec.get("sleep", 0)), args, instance, cancelled
                )
                request = round_spec.get("human_request")
                if request and await handle_human_request(
                    ws, request, round_spec, args, instance, cancelled
                ):
                    # agent 发起人工请求：发事件 → 等决定 → （按脚本）收尾
                    return 0
                await emit_round(ws, round_spec, args, instance)
        finally:
            await ws.close()
    return int(round_spec.get("exit_code", 0))


def main() -> int:
    parser = argparse.ArgumentParser(description="WS 版受控 baton（编排 e2e）")
    parser.add_argument("run", nargs="?", help="兼容真实 baton 的 run 子命令（忽略）")
    parser.add_argument("--provider", required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--workdir", required=True)
    parser.add_argument("--server-url", default=None)
    parser.add_argument("--agent", default=None)
    parser.add_argument("--thought-level", default=None)
    parser.add_argument("--conversation", default=None)
    args = parser.parse_args()
    args.server_url = args.server_url or os.environ.get("BATON_SERVER_URL", "")
    if not args.server_url:
        sys.stderr.write("启动自检失败：缺少 server 地址\n")
        return 2
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
