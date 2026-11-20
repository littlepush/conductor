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
- {"human_request_disconnect_wait": 5}：发完 human_request 事件就断开 WS
  连接，等 N 秒再连回来并重发同一条请求（同一事件标识）——演练「WS 断开
  期间提交答案 → 重连后补发」。断开时会往 ORCH_RESOLVE_DIR 写
  {对话槽位}.disconnected 标记文件，测试据此确认断开已发生。
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import re
import signal
import sys
import uuid
from pathlib import Path

import aiohttp

PROTOCOL_VERSION = 1


class CancelledByServer(Exception):
    """A cancel_turn command was received (turn_finished(cancelled) already sent)."""


class AttachRejected(Exception):
    """The attach was rejected (the server replied with a frame other than attach_ack)."""


def load_round(conversation: str, script_dir: str) -> dict:
    """Read the next round of the slot script (the count is persisted; default = a single round of "默认输出")."""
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


def make_event(
    event: str,
    data: dict,
    *,
    session_id: str,
    provider: str,
    instance: str,
    event_id: str | None = None,
) -> dict:
    return {
        "frame": "event",
        "protocol": PROTOCOL_VERSION,
        "event": event,
        "event_id": event_id or uuid.uuid4().hex,
        "ts": "2026-10-19T08:30:00.000Z",
        "baton_instance": instance,
        "session_id": session_id,
        "provider": provider,
        "data": data,
    }


async def emit_round(ws, round_spec: dict, args: argparse.Namespace, instance: str) -> None:
    """Send one round of assistant messages + turn_finished.

    message_id_prefix (optional script field): a fixed message_id prefix — used by e2e to
    faithfully reproduce the "different jobs of one orchestrated turn share the same message_id" scenario
    (before schema v3 it was misjudged as a conflict by the dedup unique index). Default = a per-instance
    random prefix (all distinct).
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


def _prompt_text(prompt_frame: dict | None) -> str:
    """The full text of a prompt frame's blocks (the submit url / token are embedded in it)."""
    blocks = (prompt_frame or {}).get("prompt") or []
    return "".join(
        str(b.get("text", "")) for b in blocks if isinstance(b, dict) and b.get("type") == "text"
    )


def default_submit_value(prompt_text: str, own_text: str):
    """模拟一个服从要求的 agent 的默认提交：enum 取提示词枚举行首值；object 取「任务已有输出」段
    （或自己输出文本）的最后一个 ```json 围栏块；再退到类型占位（string/number/boolean/list）。"""
    import json as _json
    import re as _re

    match = _re.search(r"one of the following enum values: (.+)", prompt_text)
    if match:
        first = match.group(1).split(",")[0].strip()
        return first or None

    def _from(source: str):
        blocks = _re.findall(r"```json\s*\n(.*?)```", source or "", _re.DOTALL)
        if not blocks:
            return None
        try:
            return _json.loads(blocks[-1])
        except ValueError:
            return None

    value = _from(own_text)
    if value is not None:
        return value
    # formatter 提示词里就带完整输出文本：从「任务已有输出」段提取
    section = _re.search(
        r"\[Existing Task Output\]\n(.*?)\n\n\[Your Task\]", prompt_text, _re.DOTALL
    )
    return _from(section.group(1) if section else "")
    if "a JSON array" in prompt_text:
        return []
    if "a boolean" in prompt_text:
        return True
    if "a number" in prompt_text:
        return 0
    if "a string" in prompt_text:
        return "text"
    return None


_SESSION_BASE = ""


def session_api_base(session) -> str:
    """The podium base url from --server-url (cached; the correction prompt of a rerun carries no URL)."""
    return _SESSION_BASE


def _token_cache_path(conversation: str) -> str:
    """The submit token cache file of a slot (the rerun round's correction prompt carries no URL;
    the token parsed by the first round is reused across processes)."""
    safe = (conversation or "main").replace("/", "_")
    return os.path.join(os.environ.get("ORCH_SCRIPT_DIR", "."), f".{safe}.token")


def cache_submit_token(prompt_frame: dict | None, conversation: str) -> None:
    """Parse the submit token out of the prompt on every round and cache it to a file (the rerun round's
    correction prompt carries no URL; a new fake process must be able to recover the token)."""
    text = _prompt_text(prompt_frame)
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("Authorization: Bearer "):
            with open(_token_cache_path(conversation), "w", encoding="utf-8") as fh:
                fh.write(line[len("Authorization: Bearer ") :].strip())
            return


def load_submit_token(conversation: str) -> str | None:
    cache = _token_cache_path(conversation)
    if os.path.exists(cache):
        with open(cache, encoding="utf-8") as fh:
            return fh.read().strip() or None
    return None


async def post_submit(session, prompt_frame: dict | None, value, conversation: str) -> None:
    """Simulate a real agent: POST the extracted result with the cached token to the receiving endpoint."""
    text = _prompt_text(prompt_frame)
    url = None
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("POST "):
            url = line[len("POST ") :].strip()
    token = load_submit_token(conversation)
    if url is None and token is not None:
        url = f"{session_api_base(session)}/api/internal/output-submit"
    if not url or not token:
        return
    async with session.post(url, json={"token": token, "value": value}) as resp:
        await resp.read()


async def sleep_or_cancel(
    ws, seconds: float, args: argparse.Namespace, instance: str, cancelled: asyncio.Event
) -> None:
    """Sleep and wait; if a cancel_turn or SIGTERM arrives during the wait, wrap up as cancelled immediately and
    raise the marker exception."""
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
    """Record the received decision command to disk (the tests use this to confirm the decision was delivered)."""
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


def record_disconnected(conversation: str) -> None:
    """Record "WS disconnected" (the tests use this to submit the answer while the connection is down)."""
    directory = os.environ.get("ORCH_RESOLVE_DIR")
    if not directory:
        return
    os.makedirs(directory, exist_ok=True)
    with open(
        os.path.join(directory, f"{conversation or 'main'}.disconnected"),
        "w",
        encoding="utf-8",
    ) as f:
        f.write("disconnected")


def save_prompt(frame: dict, conversation: str) -> None:
    """Write the received prompt blocks to a file (for the C6 e2e bridging / equivalence assertions)."""
    prompt_dir = os.environ.get("ORCH_PROMPT_DIR")
    if not prompt_dir:
        return
    os.makedirs(prompt_dir, exist_ok=True)
    with open(
        os.path.join(prompt_dir, f"{conversation or 'main'}.prompt.json"),
        "w",
        encoding="utf-8",
    ) as f:
        json.dump(frame.get("prompt"), f, ensure_ascii=False)


async def next_command(ws, timeout: float) -> dict | None:
    """Wait for the next command frame (return None on timeout or a non-text frame)."""
    try:
        msg = await asyncio.wait_for(ws.receive(), timeout=timeout)
    except TimeoutError:
        return None
    if msg.type != aiohttp.WSMsgType.TEXT:
        return None
    try:
        frame = json.loads(msg.data)
    except (json.JSONDecodeError, TypeError):
        return None
    return frame if isinstance(frame, dict) else None


async def open_session(session, args, instance: str, conversation: str):
    """Connect to podium's internal channel and complete the attach (the first connection and reconnects take the same path)."""
    headers = {"Authorization": f"Bearer {os.environ.get('BATON_AUTH_TOKEN', '')}"}
    ws = await session.ws_connect(f"{args.server_url.rstrip('/')}/ws/baton", headers=headers)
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
        raise AttachRejected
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
    return ws


async def wait_prompt(
    ws, args, instance: str, conversation: str
) -> tuple[bool, dict | None, dict | None]:
    """Wait for the prompt command. Returns (whether it went well, the decision command frames received meanwhile, the prompt frame).

    A human_request_resolve may arrive first — on a reconnect the server redelivers the human answers not yet
    delivered after the attach; that command must not be lost and is brought back to the caller as-is.
    """
    pending: dict | None = None
    while True:
        frame = await next_command(ws, 30)
        if frame is None:
            return True, pending, None
        cmd = frame.get("cmd")
        if cmd == "prompt":
            save_prompt(frame, conversation)
            return True, pending, frame
        if cmd == "human_request_resolve":
            pending = frame
        if cmd == "cancel_turn":
            await emit_round(ws, {"texts": [], "stop_reason": "cancelled"}, args, instance)
            return False, pending, None


async def wait_for_cancel(
    ws, seconds: float, args: argparse.Namespace, instance: str, cancelled: asyncio.Event
) -> bool:
    """Wait for the cancel_turn command (up to seconds). Returns True = the cancel was received."""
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


async def send_human_request(
    ws, request: dict, round_spec: dict, args: argparse.Namespace, instance: str
) -> str:
    """Send a human-request event (returns the event id; reuse the same id when resending)."""
    event_id = uuid.uuid4().hex
    await ws.send_str(
        json.dumps(
            make_event(
                "human_request",
                dict(request),
                session_id=args.session,
                provider=args.provider,
                instance=instance,
                event_id=event_id,
            )
        )
    )
    # Repeated questions in a row (script field human_request_repeat): each one gets a different request id
    # (otherwise it would be treated as the same request resent after a reconnect)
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
    return event_id


async def wait_decision(
    ws,
    round_spec: dict,
    args: argparse.Namespace,
    instance: str,
    cancelled: asyncio.Event,
    pending: dict | None = None,
) -> bool:
    """Wait for the server's decision command.

    Returns True = this round wraps up as cancelled (the process then exits); False = continue normally (wrap up
    per texts). pending holds the decision commands already received during the reconnect (use them directly if any).
    """
    if pending is not None:
        record_resolve(pending, args.conversation or "main")
        wait = float(round_spec.get("human_request_wait", 0))
        if wait <= 0:
            return False
        return await wait_for_cancel(ws, wait, args, instance, cancelled)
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
            # The decision was delivered but the agent never wraps up: wait for the cancel (simulating the real waiting window)
            return await wait_for_cancel(ws, wait, args, instance, cancelled)
        if cmd == "cancel_turn":
            await emit_round(ws, {"texts": [], "stop_reason": "cancelled"}, args, instance)
            return True
    return False


async def run_continuation_check(
    session: aiohttp.ClientSession,
    prompt_frame: dict | None,
    spec: dict,
    args: argparse.Namespace,
) -> None:
    """接续说明核查（多 provider 候选 e2e 专用）：从提示词解析 `# Continuation Note`
    块，按其中的只读地址回查 podium（turn 详情 + 前任 job 详情），把核查结果写入
    工作目录的报告文件——模拟真实 provider「先查记录、再核对工作目录、后继续」的
    行为。断言不在本脚本里做：报告文件由测试读取断言。"""
    text = _prompt_text(prompt_frame)
    note_start = text.find("# Continuation Note")
    note = text[note_start:] if note_start >= 0 else ""
    next_heading = re.search(r"\n# ", note[1:])
    if next_heading:
        note = note[: next_heading.start() + 1]
    report: dict = {
        "found_note": "# Continuation Note" in text,
        # 句尾标点不属于地址；server-url 可得时说明里是绝对地址，否则是相对路径
        "urls": [raw.rstrip(".") for raw in re.findall(r"GET (\S+)", note)],
    }
    job_match = re.search(r"Its job ID is (jb_\S+?)\.", note)
    report["previous_job_id"] = job_match.group(1) if job_match else None
    base = (args.server_url or "").rstrip("/")
    headers = {"Authorization": f"Bearer {os.environ.get('BATON_AUTH_TOKEN', '')}"}
    checked = []
    for raw_url in report["urls"][:2]:
        target = raw_url if raw_url.startswith("http") else base + raw_url
        try:
            async with session.get(target, headers=headers) as resp:
                entry = {"path": raw_url, "http_status": resp.status}
                if resp.status == 200 and "/jobs/" in raw_url:
                    payload = await resp.json()
                    job = payload.get("job", payload)
                    entry["provider"] = job.get("provider")
                    entry["job_status"] = job.get("status")
                    entry["error_code"] = job.get("error_code")
                    entry["attempt_no"] = job.get("attempt_no")
                checked.append(entry)
        except Exception as exc:  # noqa: BLE001
            checked.append({"path": raw_url, "error": repr(exc)})
    report["checks"] = checked
    # 工作目录核对：前任的半成品文件应当还在（只观察，不清理）
    workdir = Path(args.workdir)
    report["workdir_files"] = sorted(item.name for item in workdir.iterdir() if item.is_file())
    report_path = workdir / spec.get("report_file", "continuation-report.json")
    report_path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")


async def run(args: argparse.Namespace) -> int:
    global _SESSION_BASE
    _SESSION_BASE = (args.server_url or "").rstrip("/")
    script_dir = os.environ.get("ORCH_SCRIPT_DIR", ".")
    conversation = args.conversation or "main"
    round_spec = load_round(conversation, script_dir)

    if round_spec.get("exit_code") is not None:
        write_file = round_spec.get("write_file")
        if write_file:
            # 模拟「前任留下部分工作」：按退出码退场前往工作目录写半成品文件
            target = Path(args.workdir) / write_file
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(round_spec.get("file_text", ""), encoding="utf-8")
        sys.stdout.write(round_spec.get("stdout", ""))
        sys.stderr.write(round_spec.get("stderr", ""))
        return int(round_spec["exit_code"])

    instance = f"fake-orch-{uuid.uuid4().hex[:8]}"
    # A SIGTERM (the signal the server sends on step-level / turn-level timeouts and cancels) is handled the way a
    # real baton handles it: turn it into a cancel notification, wrap up with turn_finished(cancelled), and exit normally
    cancelled = asyncio.Event()
    loop = asyncio.get_running_loop()
    # Raw signals let tests cover termination before the normal handlers are installed.
    if os.environ.get("ORCH_RAW_SIGNALS") != "1":
        for sig in (signal.SIGTERM, signal.SIGINT):
            with contextlib.suppress(NotImplementedError, RuntimeError):
                loop.add_signal_handler(sig, cancelled.set)
    async with aiohttp.ClientSession() as session:
        try:
            ws = await open_session(session, args, instance, conversation)
        except AttachRejected:
            return 3
        try:
            # Wait for the prompt command (the server sends it after session_started); a cancel_turn received
            # before that also wraps up as cancelled
            ok, _, prompt_frame = await wait_prompt(ws, args, instance, conversation)
            if not ok:
                return 0
            cache_submit_token(prompt_frame, conversation)
            verify = round_spec.get("verify_continuation")
            if verify:
                # 接续说明核查：先查 podium 记录、再看工作目录，然后按 texts 继续
                await run_continuation_check(session, prompt_frame, verify, args)
            with contextlib.suppress(CancelledByServer):
                await sleep_or_cancel(
                    ws, float(round_spec.get("sleep", 0)), args, instance, cancelled
                )
                request = round_spec.get("human_request")
                if request:
                    # The agent initiates a human request: send the event -> wait for the decision -> wrap up (per the script)
                    event_id = await send_human_request(ws, request, round_spec, args, instance)
                    if round_spec.get("human_request_self_finish"):
                        # The agent cannot wait and wraps up by itself: without waiting for the decision, send this
                        # round's final message and turn_finished (a late-arriving decision is rejected idempotently by baton)
                        await emit_round(ws, round_spec, args, instance)
                        return 0
                    pending = None
                    disconnect_wait = float(round_spec.get("human_request_disconnect_wait") or 0)
                    if disconnect_wait > 0:
                        # Simulate a WS disconnect: close the connection, wait a moment, reconnect and resend the same
                        # request (with the same event id) — the server handles it per the reconnect rules
                        await ws.close()
                        record_disconnected(conversation)
                        await asyncio.sleep(disconnect_wait)
                        ws = await open_session(session, args, instance, conversation)
                        ok, pending, prompt_frame = await wait_prompt(
                            ws, args, instance, conversation
                        )
                        if not ok:
                            return 0
                        cache_submit_token(prompt_frame, conversation)
                        await ws.send_str(
                            json.dumps(
                                make_event(
                                    "human_request",
                                    dict(request),
                                    session_id=args.session,
                                    provider=args.provider,
                                    instance=instance,
                                    event_id=event_id,
                                )
                            )
                        )
                    if await wait_decision(ws, round_spec, args, instance, cancelled, pending):
                        return 0
                # The agent POSTs the extracted result before its final message (like a real curl call).
                # An explicit "submit" in the round wins; otherwise the first enum value of the prompt is submitted.
                own_text = "\n".join(round_spec.get("texts", []))
                submit_value = (
                    round_spec["submit"]
                    if "submit" in round_spec
                    else default_submit_value(_prompt_text(prompt_frame), own_text)
                )
                if submit_value is not None:
                    await post_submit(session, prompt_frame, submit_value, conversation)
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
    # 无响应双计时（Issue #278）：podium 对每次 spawn 都下发这两个参数；本替身
    # 收到即忽略（它总是立即应答，计时不触发；真实 baton 才执行）
    parser.add_argument("--first-token-timeout", default=None)
    parser.add_argument("--event-gap-timeout", default=None)
    args = parser.parse_args()
    args.server_url = args.server_url or os.environ.get("BATON_SERVER_URL", "")
    if not args.server_url:
        sys.stderr.write("启动自检失败：缺少 server 地址\n")
        return 2
    return asyncio.run(run(args))


if __name__ == "__main__":
    sys.exit(main())
