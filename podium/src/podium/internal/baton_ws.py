"""内部 WS 通道 /ws/baton（协议 v1 权威实现的 server 侧）。

连接生命周期（协议 §1-§3，每 turn 一进程一连接）：
1. 握手期（升级前）：auth 中间件已完成 D15 回环校验 + D16 令牌比对，
   命中令牌即预关联 turn 上下文（request 上取得）；
2. attach 首帧（10 秒超时）：protocol=1 / session 存在 / 与令牌归属一致 /
   在途 turn 匹配 / baton_instance 活跃映射（首连认领、同 instance 重连映射回
   原 turn、不同 instance → close 1008）；
3. attach_ack 应答（server_version + protocol）；
4. 事件上行：event_id 去重落库（重发安静丢弃、顺序保持）；session_started
   → 记开始时刻 + binding 冗余补记 + 下发 prompt 命令（帧含 session_id，
   每连接只发一条）；turn_finished → 先行置态（供进程退出对账）；
   error → 记 error_code / error_message；
5. 单帧上限 16 MiB（协议 §1，aiohttp 默认 4 MiB 不够）。
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass

from aiohttp import WSMsgType, web

from podium import __version__
from podium.aggregator import AggregatedMessage, tool_call_row_from_event
from podium.appkeys import KEY_BUS, KEY_STORE, KEY_TURN_MANAGER, REQUEST_TURN_CTX
from podium.conductor.human_request import (
    HUMAN_REQUEST_STOP_REASON,
    ON_HUMAN_REQUEST_PAUSE,
    ON_HUMAN_REQUEST_TERMINATE,
    resolve_on_human_request,
)
from podium.ids import new_command_id, now_ts
from podium.turn_manager import ActiveTurn

logger = logging.getLogger("podium.baton_ws")

# 协议 v1（与 baton events.py 同源常量；podium 不 import baton 包）
PROTOCOL_VERSION = 1
# 单帧上限（协议 §1）：显式配置 16 MiB（aiohttp 默认 4 MiB 会静默断大帧）
WS_MAX_MSG_SIZE = 16 * 1024 * 1024
# attach 首帧等待超时
ATTACH_TIMEOUT = 10.0
# attach 被拒的 WS 关闭码（policy violation）
REJECT_CLOSE_CODE = 1008


@dataclass
class BatonConnection:
    """一条 baton 连接的会话状态（prompt 每连接只发一条）。

    实现 turn_manager.CommandChannel 协议（send_json 下行命令帧）。
    """

    ws: web.WebSocketResponse
    prompt_sent: bool = False

    async def send_json(self, frame: dict) -> None:
        """把一帧命令序列化后写入 WS。"""
        await self.ws.send_str(json.dumps(frame, ensure_ascii=False))


def register_routes(app: web.Application) -> None:
    """挂 /ws/baton 路由。"""
    app.router.add_get("/ws/baton", ws_baton_handler)


async def ws_baton_handler(request: web.Request) -> web.WebSocketResponse:
    """/ws/baton 入口：attach 校验 → attach_ack → 事件摄取去重落库。"""
    store = request.app[KEY_STORE]
    turn_manager = request.app[KEY_TURN_MANAGER]
    ctx: ActiveTurn = request[REQUEST_TURN_CTX]
    ws = web.WebSocketResponse(max_msg_size=WS_MAX_MSG_SIZE)
    await ws.prepare(request)
    conn = BatonConnection(ws=ws)

    # ---- attach 首帧（超时 / 非 JSON / 校验失败 → 断连或 1008）----
    try:
        first = await asyncio.wait_for(ws.receive(), timeout=ATTACH_TIMEOUT)
    except TimeoutError:
        logger.warning("turn %s attach 超时，断开", ctx.turn_id)
        return ws
    if first.type != WSMsgType.TEXT:
        return ws
    try:
        frame = json.loads(first.data)
    except (json.JSONDecodeError, TypeError):
        return ws
    problem = await _validate_attach(store, ctx, frame)
    if problem is not None:
        logger.warning("turn %s attach 被拒：%s", ctx.turn_id, problem)
        await ws.close(code=REJECT_CLOSE_CODE, message=problem.encode("utf-8"))
        return ws
    instance = str(frame.get("baton_instance"))
    await store.update_turn(
        ctx.turn_id,
        baton_instance=instance,
        baton_version=frame.get("baton_version"),
    )
    if ctx.job_id is not None:
        await store.update_job(
            ctx.job_id,
            baton_instance=instance,
            baton_version=frame.get("baton_version"),
        )

    await ws.send_str(
        json.dumps(
            {
                "frame": "command",
                "cmd": "attach_ack",
                "cmd_id": None,
                "server_version": __version__,
                "protocol": PROTOCOL_VERSION,
            }
        )
    )
    turn_manager.attach_connection(ctx, conn)

    # ---- 事件上行循环（单连接顺序处理保证事件有序）----
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.ERROR):
                    break
                continue
            try:
                message = json.loads(msg.data)
            except (json.JSONDecodeError, TypeError):
                logger.warning("收到非 JSON 事件帧，忽略")
                continue
            if not isinstance(message, dict) or message.get("frame") != "event":
                continue
            await _handle_event(request.app, conn, ctx, message)
    finally:
        turn_manager.detach_connection(ctx, conn)
    return ws


async def _validate_attach(store, ctx: ActiveTurn, frame: dict) -> str | None:
    """attach 校验（协议 §2.1 + D16 复核）。返回 None = 通过，否则为拒绝原因。

    provider 比对对象是当前在途 job 的 provider（C1 起 job 是执行单位；
    简单 turn 的隐式 _main job 与 turn 同 provider，行为与此前一致）。
    """
    if frame.get("frame") != "attach":
        return "首帧必须是 attach"
    if frame.get("protocol") != PROTOCOL_VERSION:
        return "协议版本不匹配"
    if str(frame.get("session_id", "")) != ctx.session_id:
        return "attach 的 session 与令牌归属不符"
    if str(frame.get("provider", "")) != (ctx.job_provider or ctx.provider):
        return "attach 的 provider 与令牌归属不符"
    instance = frame.get("baton_instance")
    if not isinstance(instance, str) or not instance:
        return "attach 缺 baton_instance"
    if not await store.session_exists(ctx.session_id):
        return "session 不存在"
    active = await store.get_active_turn(ctx.session_id)
    if active is None or active["turn_id"] != ctx.turn_id:
        return "session 无在途 turn"
    # baton_instance 活跃映射：首连认领；同 instance 重连映射回原 turn；不同 → 拒
    if ctx.baton_instance is None:
        ctx.baton_instance = instance
    elif ctx.baton_instance != instance:
        return "baton_instance 不匹配"
    return None


async def _insert_aggregated(store, bus, ctx: ActiveTurn, msg: AggregatedMessage) -> None:
    """聚合闭合消息落库（origin=agent，归因到在途 job）+ message 帧广播（§8.4）。"""
    row_id = await store.insert_message(
        turn_id=ctx.turn_id,
        session_id=ctx.session_id,
        message_id=msg.message_id,
        role=msg.role,
        origin="agent",
        subagent=msg.subagent,
        content_blocks=msg.content,
        content_text=msg.text,
        synthetic=msg.synthetic,
        started_at=msg.started_at,
        ended_at=msg.ended_at,
        job_id=ctx.job_id,
    )
    bus.publish(
        session_id=ctx.session_id,
        turn_id=ctx.turn_id,
        frame={
            "frame": "message",
            "turn_id": ctx.turn_id,
            "message": msg.to_api(
                id=row_id, turn_id=ctx.turn_id, session_id=ctx.session_id, origin="agent"
            ),
        },
    )


def _human_request_terminated(ctx: ActiveTurn) -> bool:
    """本 job 是否按 terminate 收尾（人工请求 → 决定下发 → agent 收尾）。"""
    request = ctx.human_request
    return bool(request) and request.get("action") == ON_HUMAN_REQUEST_TERMINATE


async def _resolve_on_human_request(store, ctx: ActiveTurn) -> str:
    """按当前 job 所在步骤解析 on_human_request（缺省 terminate）。

    模板快照取自 turn 行（发布时的快照，复现依据）；简单 turn 没有模板，
    走缺省值。
    """
    if ctx.job_id is None:
        return ON_HUMAN_REQUEST_TERMINATE
    job_row = await store.get_job(ctx.job_id)
    turn_row = await store.get_turn(ctx.turn_id)
    if job_row is None or turn_row is None or not turn_row.get("template_json"):
        return ON_HUMAN_REQUEST_TERMINATE
    try:
        body = json.loads(turn_row["template_json"])
    except (json.JSONDecodeError, TypeError):
        return ON_HUMAN_REQUEST_TERMINATE
    steps = body.get("steps") if isinstance(body, dict) else None
    step = steps.get(job_row["step_id"]) if isinstance(steps, dict) else None
    if not isinstance(step, dict):
        return ON_HUMAN_REQUEST_TERMINATE
    return resolve_on_human_request(step)


async def _handle_human_request(app: web.Application, ctx: ActiveTurn, data: dict) -> None:
    """agent 发起的人工请求：按步骤属性决定并下发（协议 §3 / §7.1）。

    baton 收到反向请求后一律挂起（不应答 agent）并上报，等本函数下发决定
    命令。决定只有两种：
    - terminate：baton 以专用错误码应答 agent，agent 收尾，本轮结束；
    - answer：把答案回传给 agent，agent 继续执行（等待语义随后续阶段落地）。

    决定与请求原文记在 job 上下文上：引擎与 turn 管理器据此写终态
    （completed + stop_reason=human_request）与回复（问题原文）。
    """
    store = app[KEY_STORE]
    turn_manager = app[KEY_TURN_MANAGER]
    request_id = str(data.get("request_id") or "")
    title = str(data.get("title") or "")
    description = str(data.get("description") or "")
    existing = ctx.human_request
    if existing and existing.get("request_id") == request_id and existing.get("delivered"):
        # 同一请求的决定已送达（baton 断线重连会整体重发事件），不重复下发
        return
    mode = await _resolve_on_human_request(store, ctx)
    if mode == ON_HUMAN_REQUEST_PAUSE:
        # pause 的等待语义随后续阶段落地；本阶段按 terminate 处理并记录告警
        # （不能不回决定——baton 收到请求后会一直挂着等决定）。
        logger.warning(
            "turn %s 声明的 on_human_request=pause 尚未实现，本轮按 terminate 处理",
            ctx.turn_id,
        )
    action = ON_HUMAN_REQUEST_TERMINATE
    # 先把决定与请求原文记在 job 上下文上，再下发命令：命令下发要 await，
    # 期间可能处理到 turn_finished——先记标记，那边看到的才是人工请求收尾
    # （否则 job 行与 turn 行的 stop_reason 会不一致）。
    ctx.human_request = {
        "request_id": request_id,
        "kind": str(data.get("kind") or ""),
        "title": title,
        "description": description,
        "action": action,
        "delivered": False,
    }
    delivered = await turn_manager.send_command(
        ctx,
        "human_request_resolve",
        extra={
            "job_id": ctx.job_id,
            "request_id": request_id,
            "action": action,
            "choice": "",
            "text": "",
        },
    )
    if not delivered:
        logger.warning("turn %s 的人工请求决定下发失败（无活动连接）", ctx.turn_id)
    if ctx.human_request.get("request_id") == request_id:
        ctx.human_request["delivered"] = delivered


async def _handle_event(
    app: web.Application, conn: BatonConnection, ctx: ActiveTurn, message: dict
) -> None:
    """一条首次出现的事件：落库 + 按类型接线（session_started / turn_finished /
    human_request / error）。"""
    store = app[KEY_STORE]
    bus = app[KEY_BUS]

    event = str(message.get("event", ""))
    event_id = str(message.get("event_id", ""))
    ts = str(message.get("ts", ""))
    if not event_id:
        logger.warning("turn %s 收到缺 event_id 的事件帧，忽略", ctx.turn_id)
        return
    data = message.get("data") if isinstance(message.get("data"), dict) else {}
    # 去重唯一依据 = event_id（数据库唯一约束兜底）；重复 = 断线重发，安静丢弃
    inserted = await store.insert_event(
        event_id=event_id,
        turn_id=ctx.turn_id,
        session_id=ctx.session_id,
        event=event,
        ts=ts,
        payload=message,
        job_id=ctx.job_id,
    )
    if not inserted:
        # 重复事件（断线重连时 baton 整体重发）：人工请求的决定下发不能被
        # 去重挡掉——baton 收到重发的事件后会重新等决定，不下发就一直挂着。
        if event == "human_request":
            await _handle_human_request(app, ctx, data)
        return
    if event == "session_started" and not conn.prompt_sent:
        # prompt 时机契约（协议 §3）：收到 session_started 后下发，每连接只发一条
        conn.prompt_sent = True
        agent_session_id = data.get("agent_session_id")
        await store.update_turn(ctx.turn_id, started_at=ts, agent_session_id=agent_session_id)
        if ctx.job_id is not None and isinstance(agent_session_id, str) and agent_session_id:
            await store.update_job(ctx.job_id, agent_session_id=agent_session_id)
        if isinstance(agent_session_id, str) and agent_session_id:
            # binding 冗余补记（协议 §4：双通道互为冗余）。键按在途 job 的
            # provider（C3 编排步骤的 provider 可能与 turn 的不同）+ 在途
            # job 的对话槽位（None 等价主槽 main）
            await store.put_binding(
                ctx.session_id,
                ctx.job_provider or ctx.provider,
                agent_session_id,
                now_ts(),
                conversation=ctx.conversation or "main",
            )
        prompt_frame = {
            "frame": "command",
            "cmd": "prompt",
            "cmd_id": new_command_id(),
            "session_id": ctx.session_id,
            "prompt": ctx.prompt_blocks,
        }
        await conn.send_json(prompt_frame)
    elif event == "message_chunk":
        # 聚合（§5.5 服务端正式路径）：收到即拼，键切换时闭合旧消息落库
        closed = ctx.aggregator.feed_chunk(
            message_id=data.get("message_id"),
            role=data.get("role"),
            subagent=message.get("subagent"),
            block_index=data.get("block_index"),
            content=data.get("content"),
            ts=ts,
            synthetic=bool(data.get("synthetic_message_id")),
        )
        if closed is not None:
            await _insert_aggregated(store, bus, ctx, closed)
    elif event == "message":
        # 完整消息直通（自带闭合语义）：先冲刷当前缓冲，再落直通行
        closed, direct = ctx.aggregator.feed_message(
            message_id=data.get("message_id"),
            role=data.get("role"),
            subagent=message.get("subagent"),
            content=data.get("content"),
            ts=ts,
            synthetic=bool(data.get("synthetic_message_id")),
        )
        if closed is not None:
            await _insert_aggregated(store, bus, ctx, closed)
        await _insert_aggregated(store, bus, ctx, direct)
    elif event == "message_end":
        # 显式闭合：产出当前缓冲
        closed = ctx.aggregator.feed_message_end(ts)
        if closed is not None:
            await _insert_aggregated(store, bus, ctx, closed)
    elif event == "tool_call":
        # 工具调用快照覆盖写（§7.3：事件本身就是完整快照）
        row = tool_call_row_from_event(
            turn_id=ctx.turn_id, session_id=ctx.session_id, data=data, ts=ts
        )
        if row is not None:
            await store.upsert_tool_call(row)
    elif event == "human_request":
        # agent 发起的人工请求：按步骤属性决定并下发（协议 §3 / §7.1）
        await _handle_human_request(app, ctx, data)
    elif event == "turn_finished":
        # 先冲刷聚合缓冲（闭合消息 ended_at = turn_finished 的 ts），再先行置态
        closed = ctx.aggregator.flush(ts)
        if closed is not None:
            await _insert_aggregated(store, bus, ctx, closed)
        # agent 自己上报的 stop_reason（枚举不变）；人工请求收尾时 podium 写
        # 自己的判定值 human_request——两者来源不同，不要混用。
        raw_stop_reason = data.get("stop_reason")
        ctx.stop_reason = raw_stop_reason
        stop_reason = (
            HUMAN_REQUEST_STOP_REASON if _human_request_terminated(ctx) else raw_stop_reason
        )
        usage = data.get("usage")
        usage_json = json.dumps(usage, ensure_ascii=False) if usage is not None else None
        await store.update_turn(
            ctx.turn_id,
            stop_reason=stop_reason,
            finished_at=ts,
            duration_ms=data.get("duration_ms"),
            usage_json=usage_json,
        )
        if ctx.job_id is not None:
            # usage 按 job 累加（§4.3(2)/§4.8：格式修复重跑的用量并入同一 job）
            job_row = await store.get_job(ctx.job_id)
            from podium.conductor.engine import merge_usage

            merged = merge_usage(
                json.loads(job_row["usage_json"]) if job_row and job_row["usage_json"] else None,
                usage,
            )
            await store.update_job(
                ctx.job_id,
                stop_reason=stop_reason,
                finished_at=ts,
                duration_ms=data.get("duration_ms"),
                usage_json=json.dumps(merged, ensure_ascii=False) if merged else None,
            )
    elif event == "error":
        await store.update_turn(
            ctx.turn_id,
            error_code=data.get("code"),
            error_message=str(data.get("message", ""))[:4096] or None,
        )
        if ctx.job_id is not None:
            await store.update_job(
                ctx.job_id,
                error_code=data.get("code"),
                error_message=str(data.get("message", ""))[:4096] or None,
            )

    bus.publish(
        session_id=ctx.session_id,
        turn_id=ctx.turn_id,
        frame={"frame": "event", "turn_id": ctx.turn_id, "event": message},
    )
