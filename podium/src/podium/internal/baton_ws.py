"""The internal WS channel /ws/baton (the server side of the protocol v1 authoritative implementation).

Connection lifecycle (protocol §1-§3, one process one connection per turn):
1. Handshake phase (before the upgrade): the auth middleware has completed
   the D15 loopback validation + the D16 token comparison; hitting the token
   pre-associates the turn context (obtained on the request);
2. The attach first frame (10-second timeout): protocol=1 / the session
   exists / consistent with the token ownership / the in-flight turn matches /
   the baton_instance active mapping (first connection claims it, a reconnect
   with the same instance maps back to the original turn, a different
   instance -> close 1008);
3. The attach_ack reply (server_version + protocol; on a reconnect it carries
   last_event_id, the latest baton event_id already persisted, so baton only
   resends frames after that position);
4. Event uplink: an ingestion pipeline per connection (internal/ingest.py) —
   the read loop only enqueues, the consumer coroutine batch-commits the event
   rows in one transaction and then applies and broadcasts frame by frame in
   order; dedup by event_id (resends are silently dropped); session_started ->
   record the start time + redundant binding backfill + deliver the prompt
   command (the frame carries the session_id; only one per connection);
   turn_finished -> set the state first (for the process-exit reconciliation);
   error -> record error_code / error_message;
5. The per-frame cap is 16 MiB (protocol §1; the aiohttp default of 4 MiB is
   not enough).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from dataclasses import dataclass

from aiohttp import WSMsgType, web

from podium import __version__
from podium.aggregator import AggregatedMessage, message_origin
from podium.appkeys import (
    KEY_BUS,
    KEY_CONFIG,
    KEY_STORE,
    KEY_TURN_MANAGER,
    KEY_WS_BATON_CONNS,
    REQUEST_TURN_CTX,
)
from podium.conductor.human_request import (
    ACTION_ANSWER,
    HUMAN_REQUEST_STOP_REASON,
    ON_HUMAN_REQUEST_PAUSE,
    ON_HUMAN_REQUEST_TERMINATE,
    SIMPLE_TURN_ON_HUMAN_REQUEST,
    event_questions,
    resolve_on_human_request,
    waiting_request_payload,
)
from podium.conductor.renderer import build_prompt_display_copy
from podium.conductor.subtemplate import resolve_step
from podium.deep_json import loads_deep
from podium.ids import new_command_id, now_ts
from podium.internal.ingest import EventIngestor
from podium.serializers import job_api_view, message_to_api
from podium.turn_manager import ActiveTurn
from podium.usage import merge_usage, prepare_reported_usage, usage_json
from podium.ws_shutdown import WS_CLOSE_CODE, WS_CLOSE_REASON, WS_CLOSE_TIMEOUT_SECONDS

logger = logging.getLogger("podium.baton_ws")

# Protocol v1 (constants of the same source as baton events.py; podium does not import the baton package)
PROTOCOL_VERSION = 1
# The wait timeout of the attach first frame
ATTACH_TIMEOUT = 10.0
# The WS close code of a rejected attach (policy violation)
REJECT_CLOSE_CODE = 1008


@dataclass(eq=False)
class BatonConnection:
    """The session state of one baton connection (only one prompt per connection).

    Implements the turn_manager.CommandChannel protocol (send_json for
    downlink command frames). eq=False keeps the dataclass hashable by
    identity (the default dataclass __eq__ would make it unhashable), so
    instances can live in the shutdown connection registry set.
    """

    ws: web.WebSocketResponse
    prompt_sent: bool = False

    async def send_json(self, frame: dict) -> None:
        """Serialize one command frame and write it into the WS."""
        await self.ws.send_str(json.dumps(frame, ensure_ascii=False))


def register_routes(app: web.Application) -> None:
    """Mount the /ws/baton route and create the shutdown registry (the set of active
    connections, including ones still waiting to attach, that close_all closes)."""
    app[KEY_WS_BATON_CONNS] = set()
    app.router.add_get("/ws/baton", ws_baton_handler)


async def ws_baton_handler(request: web.Request) -> web.WebSocketResponse:
    """The /ws/baton entry: attach validation -> attach_ack -> event uplink (the internal/ingest.py pipeline)."""
    store = request.app[KEY_STORE]
    turn_manager = request.app[KEY_TURN_MANAGER]
    ctx: ActiveTurn = request[REQUEST_TURN_CTX]
    # autoclose=False：收到 CLOSE 帧时 aiohttp 不自动应答，由本处理器的
    # finally 在事件排干之后显式 close——"baton 的 close 握手返回"从此等于
    # "事件已全部持久化"（协议 §2.11 的优雅关闭语义；自动应答会让 baton
    # 在尾部事件写库前就继续走进程退出对账）
    ws = web.WebSocketResponse(
        max_msg_size=request.app[KEY_CONFIG].websocket_max_message_bytes or 0,
        autoclose=False,
    )
    await ws.prepare(request)
    conn = BatonConnection(ws=ws)
    # Register in the shutdown registry: added once ws.prepare() succeeds (covering the not-yet-attached waiting period), removed in the finally below
    connections: set[BatonConnection] = request.app[KEY_WS_BATON_CONNS]
    connections.add(conn)

    try:
        # ---- the attach first frame (a timeout / non-JSON / validation failure -> disconnect or 1008) ----
        try:
            first = await asyncio.wait_for(ws.receive(), timeout=ATTACH_TIMEOUT)
        except TimeoutError:
            logger.warning("turn %s attach timed out, dropping the connection", ctx.turn_id)
            return ws
        if first.type != WSMsgType.TEXT:
            return ws
        try:
            frame = json.loads(first.data)
        except (json.JSONDecodeError, TypeError):
            return ws
        problem = await _validate_attach(store, ctx, frame)
        if problem is not None:
            logger.warning("turn %s attach rejected: %s", ctx.turn_id, problem)
            await ws.close(code=REJECT_CLOSE_CODE, message=problem.encode("utf-8"))
            return ws
        instance = str(frame.get("baton_instance"))
        raw_baton_version = frame.get("baton_version")
        baton_version = raw_baton_version if isinstance(raw_baton_version, str) else None
        if ctx.job_id is not None:
            if ctx.launch_id is None:
                # Real runner contexts receive this identifier before spawn.
                # Directly attached test and development contexts use the same
                # rule here: one identifier for this attached process.
                ctx.launch_id = str(uuid.uuid4())
            attached_at = now_ts()
            if ctx.execution_index is None:
                ctx.execution_index = await store.start_job_execution(
                    turn_id=ctx.turn_id,
                    job_id=ctx.job_id,
                    launch_id=ctx.launch_id,
                    started_at=attached_at,
                )
            await store.bind_job_execution(
                turn_id=ctx.turn_id,
                job_id=ctx.job_id,
                execution_index=ctx.execution_index,
                baton_instance=instance,
                baton_version=baton_version,
                bound_at=attached_at,
            )
        else:
            await store.update_turn(
                ctx.turn_id,
                baton_instance=instance,
                baton_version=baton_version,
            )

        attach_ack: dict = {
            "frame": "command",
            "cmd": "attach_ack",
            "cmd_id": None,
            "server_version": __version__,
            "protocol": PROTOCOL_VERSION,
        }
        if ctx.last_persisted_event_id:
            # 确认位置（重连场景才有值）：baton 只补发该位置之后的帧；老 baton
            # 忽略多出来的键，行为与旧版一致
            attach_ack["last_event_id"] = ctx.last_persisted_event_id
        await ws.send_str(json.dumps(attach_ack))
        turn_manager.attach_connection(ctx, conn)
        # Resend the human answers that have not been delivered after a reconnect (answers submitted while the WS was down must not be lost)
        await turn_manager.flush_pending_answer(ctx)

        # ---- the event uplink pipeline (read loop only enqueues; the consumer coroutine batches writes to the database, applies and broadcasts in order; internal/ingest.py) ----
        async def _close_on_error(exc: BaseException) -> None:
            with contextlib.suppress(ConnectionError, OSError):
                await ws.close(code=1011, message=b"event ingest failed")

        async def _on_persisted(
            last_event_id: str, should_ack: bool, _closed_chunk_ids: list[str]
        ) -> None:
            """Advance the durable event position and acknowledge it when due.

            Chunk rows stay in event history after their message closes so
            Visual mode can reconstruct produced blocks after reconnecting.
            """
            ctx.last_persisted_event_id = last_event_id
            if not should_ack:
                return
            with contextlib.suppress(Exception):
                await turn_manager.send_command(ctx, "ack", {"last_event_id": last_event_id})

        ingestor = EventIngestor(
            store=store,
            turn_id=ctx.turn_id,
            session_id=ctx.session_id,
            job_id=ctx.job_id,
            execution_index=ctx.execution_index,
            apply_event=lambda message, inserted: _apply_event(
                request.app, conn, ctx, message, inserted
            ),
            close_connection=_close_on_error,
            on_persisted=_on_persisted,
        )
        ingestor.start()
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    if msg.type in (WSMsgType.CLOSE, WSMsgType.CLOSING, WSMsgType.ERROR):
                        break
                    continue
                try:
                    message = json.loads(msg.data)
                except (json.JSONDecodeError, TypeError):
                    logger.warning("received a non-JSON event frame, ignoring it")
                    continue
                if not isinstance(message, dict) or message.get("frame") != "event":
                    continue
                await ingestor.put(message)
        finally:
            # Drain first, then detach: trailing events are written to the database first, the process exit
            # reconciliation (jobs.py waits for the connection to detach) sees the complete data
            await ingestor.stop_and_drain()
            turn_manager.detach_connection(ctx, conn)
            # 排干之后才完成关闭握手（autoclose=False，见上）；对端已消失时
            # 关闭失败是常态，静默即可
            with contextlib.suppress(ConnectionError, OSError):
                await ws.close()
    finally:
        connections.discard(conn)
    return ws


async def close_all(app: web.Application) -> None:
    """Actively close every /ws/baton connection at shutdown (code 1001 Going Away + a readable reason).

    Snapshot the set before iterating: the close makes each handler's finally remove its
    entry concurrently, and iterating the set while it shrinks would raise "Set changed
    size during iteration". Each close is capped at WS_CLOSE_TIMEOUT_SECONDS on its own
    (a slow client's TCP write buffer can block the close frame and must not stall the
    whole round), and all closes run concurrently. Exceptions are only counted and
    logged, never raised (on_shutdown requires one failing step not to block the rest).
    """
    connections: set[BatonConnection] = app[KEY_WS_BATON_CONNS]
    snapshot = list(connections)
    if not snapshot:
        return

    async def _close_one(conn: BatonConnection) -> None:
        async with asyncio.timeout(WS_CLOSE_TIMEOUT_SECONDS):
            await conn.ws.close(code=WS_CLOSE_CODE, message=WS_CLOSE_REASON.encode("utf-8"))

    results = await asyncio.gather(*(_close_one(c) for c in snapshot), return_exceptions=True)
    failures = [r for r in results if isinstance(r, BaseException)]
    for failure in failures:
        logger.warning("baton_ws shutdown close of one connection failed: %r", failure)
    logger.info(
        "baton_ws shutdown close: %s connection(s) closed, %s failure(s)",
        len(snapshot) - len(failures),
        len(failures),
    )


async def _validate_attach(store, ctx: ActiveTurn, frame: dict) -> str | None:
    """The attach validation (protocol §2.1 + the D16 recheck). Returns None = passed, otherwise the rejection reason.

    The provider comparison target is the provider of the current in-flight
    job (since C1 the job is the execution unit; the implicit _main job of a
    simple turn has the same provider as the turn, behavior identical to
    before).
    """
    if frame.get("frame") != "attach":
        return "first frame must be attach"
    if frame.get("protocol") != PROTOCOL_VERSION:
        return "protocol version mismatch"
    if str(frame.get("session_id", "")) != ctx.session_id:
        return "attach session does not match the token's session"
    if str(frame.get("provider", "")) != (ctx.job_provider or ctx.provider):
        return "attach provider does not match the token's provider"
    instance = frame.get("baton_instance")
    if not isinstance(instance, str) or not instance:
        return "attach is missing baton_instance"
    if not await store.session_exists(ctx.session_id):
        return "session not found"
    active = await store.get_active_turn(ctx.session_id)
    if active is None or active["turn_id"] != ctx.turn_id:
        return "session has no in-flight turn"
    # The baton_instance active mapping: first connection claims it; a reconnect with the same instance maps back to the original turn; a different one -> reject
    if ctx.baton_instance is None:
        ctx.baton_instance = instance
    elif ctx.baton_instance != instance:
        return "baton_instance mismatch"
    return None


async def _insert_aggregated(store, bus, ctx: ActiveTurn, msg: AggregatedMessage) -> None:
    """Land the aggregated closed message (origin=agent, attributed to the in-flight job) + the message frame broadcast (§8.4)."""
    row_id = await store.insert_message(
        turn_id=ctx.turn_id,
        session_id=ctx.session_id,
        message_id=msg.message_id,
        role=msg.role,
        origin=message_origin(msg.role, msg.human_input),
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
                id=row_id,
                turn_id=ctx.turn_id,
                session_id=ctx.session_id,
                origin=message_origin(msg.role, msg.human_input),
            ),
        },
    )


def _human_request_terminated(ctx: ActiveTurn) -> bool:
    """Whether this job is closing by terminate (a human request -> the decision delivered -> the agent closes)."""
    request = ctx.human_request
    return bool(request) and request.get("action") == ON_HUMAN_REQUEST_TERMINATE


async def _resolve_step_policy(store, ctx: ActiveTurn) -> str:
    """Resolve the human-request handling mode of the step the current job belongs to.

    The template snapshot is taken from the turn row (the snapshot at publish
    time, the reproduction basis). A no-template turn (a simple direct
    conversation) always handles a human request as pause waiting (Issue #51,
    no more auto-rejecting); a step inside a template falls back to the
    template-step default pause too (Issue #91 — the old terminate default
    ended the whole orchestration on the first question while showing
    completed).

    The ON_HUMAN_REQUEST_TERMINATE returns below are degradation fallbacks for
    broken state (no job row / unparsable template snapshot): when podium
    cannot tell what the step declared, answering the agent is safer than
    parking the process on a wait no submit endpoint can resolve.

    There is deliberately no question count cap on top of the mode: an agent
    asking a human is a normal interaction, not a resource to ration (a cap
    silently killed the 4th question of a subagent and cascaded into a task
    respawn; removed).
    """
    if ctx.job_id is None:
        return ON_HUMAN_REQUEST_TERMINATE
    job_row = await store.get_job(ctx.job_id)
    if job_row is None:
        return ON_HUMAN_REQUEST_TERMINATE
    turn_row = await store.get_turn(ctx.turn_id)
    if turn_row is None or not turn_row.get("template_json"):
        return SIMPLE_TURN_ON_HUMAN_REQUEST
    try:
        body = loads_deep(turn_row["template_json"])
    except (json.JSONDecodeError, TypeError):
        return ON_HUMAN_REQUEST_TERMINATE
    step_id = job_row.get("step_id")
    step = None
    if isinstance(body, dict) and isinstance(step_id, str):
        _, step = resolve_step(body, step_id)
    if not isinstance(step, dict):
        return ON_HUMAN_REQUEST_TERMINATE
    return resolve_on_human_request(step)


async def _enter_human_wait(
    app: web.Application,
    ctx: ActiveTurn,
    *,
    request_id: str,
    kind: str,
    title: str,
    questions: list[dict] | None = None,
    description: str,
    options: list[str],
) -> None:
    """The pause wait: the job changes from running to waiting_human (wait_kind=agent_question).

    Both the process and the agent stay alive (a suspension is not an exit):
    the answer channels of baton and the agent stay open, and after a human
    submit, the decision command is sent straight back to the waiting agent.
    During the wait, the turn stays running (a wait does not count as an
    exit), and the session stays occupied as usual.
    """
    store = app[KEY_STORE]
    payload = waiting_request_payload(
        request_id=request_id,
        kind=kind,
        title=title,
        description=description,
        options=options,
        questions=questions,
    )
    # Record the request text on the job context first, then write the database: a
    # turn_finished (the agent closing by itself) may be handled in between, and the
    # mark in the context must be consistent.
    ctx.human_request = {
        "request_id": request_id,
        "kind": kind,
        "title": title,
        "description": description,
        "options": options,
        "questions": questions,
        "action": ON_HUMAN_REQUEST_PAUSE,
        "delivered": False,
    }
    # Only a job still running can enter the wait: when the agent has already closed by itself (the terminal state written),
    # it no longer enters the wait, and the wait state does not overwrite the terminal state.
    if ctx.job_id is None or ctx.execution_index is None:
        raise RuntimeError("the human request has no active execution identity")
    entered = await store.enter_waiting_agent_job(
        ctx.job_id,
        turn_id=ctx.turn_id,
        execution_index=ctx.execution_index,
        request_id=request_id,
        waiting_request_json=json.dumps(payload, ensure_ascii=False),
        changed_at=now_ts(),
    )
    if not entered:
        logger.info(
            "the job of turn %s is no longer running; the agent human request does not enter the wait",
            ctx.turn_id,
        )
        return
    row = await store.get_job(ctx.job_id)
    if row is not None:
        await _publish_job_frame(app, ctx, row)


def _redaction_secrets(turn_manager) -> list[tuple[str, str]]:
    """The known injected values of this deployment's prompts (the loopback server address).

    A runner without a known address (some test doubles) simply yields no
    secret: nothing is redacted and nothing breaks."""
    return [("server_address", getattr(turn_manager, "server_base_url", "") or "")]


async def _publish_job_frame(app: web.Application, ctx: ActiveTurn, row: dict) -> None:
    """Broadcast one job frame carrying the execution fields (summary and revision).

    The frame is a full snapshot: a summary change alone is worth a frame —
    the prompt dispatch recorder publishes right after appending its records.
    """
    bus = app[KEY_BUS]
    turn_manager = app[KEY_TURN_MANAGER]
    view = await job_api_view(
        store=app[KEY_STORE],
        row=row,
        redaction_secrets=_redaction_secrets(turn_manager),
    )
    bus.publish(
        session_id=ctx.session_id,
        turn_id=ctx.turn_id,
        frame={"frame": "job", "turn_id": ctx.turn_id, "job": view},
    )


async def _leave_human_wait(app: web.Application, ctx: ActiveTurn) -> None:
    """No longer waiting for a human: withdraw the agent_question wait state (the job goes back to running).

    Used defensively on the terminate decision path: a terminate step never
    enters the wait itself, but if an agent_question wait was left over on the
    job by an earlier state, it must be withdrawn along with the terminate
    decision (wait_kind / waiting_request_json), or the job would stay
    waiting forever after the wave has already closed.
    """
    store = app[KEY_STORE]
    request = ctx.human_request
    request_id = str(request.get("request_id") or "") if request else ""
    if ctx.job_id is None or ctx.execution_index is None or not request_id:
        return
    if not await store.leave_waiting_agent_job(
        ctx.job_id,
        turn_id=ctx.turn_id,
        execution_index=ctx.execution_index,
        request_id=request_id,
        changed_at=now_ts(),
    ):
        return
    row = await store.get_job(ctx.job_id)
    if row is not None:
        await _publish_job_frame(app, ctx, row)


async def _auto_answer_question(
    app: web.Application,
    ctx: ActiveTurn,
    *,
    request_id: str,
    title: str,
    description: str,
    options: list[str],
    questions: list[dict] | None,
) -> bool:
    """Answer an ordinary question with its first option when this turn enables auto choice."""
    store = app[KEY_STORE]
    turn = await store.get_turn(ctx.turn_id)
    if not turn or turn["mode"] != "orchestrated" or not turn["auto_choose_enabled"]:
        return False
    if questions:
        if any(not question["options"] for question in questions):
            return False
        answers = (
            [
                {
                    "choice": [question["options"][0]]
                    if question.get("multiSelect")
                    else question["options"][0]
                }
                for question in questions
            ]
            if len(questions) > 1
            else None
        )
        choice = questions[0]["options"][0] if len(questions) == 1 else ""
        labels = [
            f"{question.get('header') or question['question']}: {question['options'][0]}"
            for question in questions
        ]
    elif options:
        answers = None
        choice = options[0]
        labels = [f"{title or description or 'question'}: {choice}"]
    else:
        return False
    text = "Auto-selected default: " + "; ".join(labels)
    ctx.human_request = {
        "request_id": request_id,
        "kind": "question",
        "title": title,
        "description": description,
        "action": ON_HUMAN_REQUEST_PAUSE,
        "delivered": False,
    }
    ctx.human_answer = {
        "request_id": request_id,
        "action": ACTION_ANSWER,
        "choice": choice,
        "text": "",
        "answers": answers,
        "delivered": False,
    }
    now = now_ts()
    row_id = await store.insert_message(
        turn_id=ctx.turn_id,
        session_id=ctx.session_id,
        message_id=f"ac_{ctx.job_id}_{request_id}",
        role="system",
        origin="auto_choose",
        content_blocks=[{"type": "text", "text": text}],
        content_text=text,
        started_at=now,
        ended_at=now,
        job_id=ctx.job_id,
        request_id=request_id,
    )
    row = await store.get_message(row_id)
    if row is not None:
        app[KEY_BUS].publish(
            session_id=ctx.session_id,
            turn_id=ctx.turn_id,
            frame={"frame": "message", "turn_id": ctx.turn_id, "message": message_to_api(row)},
        )
    ctx.human_answer_recorded = True
    delivered = await app[KEY_TURN_MANAGER].deliver_human_answer(
        ctx, request_id=request_id, choice=choice, text="", answers=answers
    )
    ctx.human_answer["delivered"] = delivered
    ctx.human_request["delivered"] = delivered
    return True


async def _handle_human_request(app: web.Application, ctx: ActiveTurn, data: dict) -> None:
    """A human request initiated by the agent: decide per the step attribute and deliver (protocol §3 / §7.1).

    After baton receives a reverse request, it always suspends (not answering
    the agent) and reports it, waiting for this function to deliver the
    decision command. There are only two kinds of decisions:
    - terminate: baton answers the agent with a dedicated error code, the agent closes, and the wave ends;
    - answer: send the human's answer back to the agent, and the agent continues (the pause wait semantics).

    The pause wait process: this function changes the job to waiting_human
    (wait_kind=agent_question) and records the request text; after a human
    submits via the human-input endpoint, that path delivers the action=answer
    decision command.

    The decision and the request text are recorded on the job context: the
    engine and the turn manager write the terminal state (completed +
    stop_reason=human_request) and the reply (the question text) accordingly.
    """
    store = app[KEY_STORE]
    turn_manager = app[KEY_TURN_MANAGER]
    request_id = str(data.get("request_id") or "")
    kind = str(data.get("kind") or "")
    title = str(data.get("title") or "")
    description = str(data.get("description") or "")
    raw_options = data.get("options")
    options = [str(item) for item in raw_options] if isinstance(raw_options, list) else []
    questions = event_questions(data)
    existing = ctx.human_request
    if existing and existing.get("request_id") == request_id and existing.get("delivered"):
        # The decision of the same request has already been delivered (a terminate decision / a pause answer); do not deliver again
        return
    mode = await _resolve_step_policy(store, ctx)
    if mode == ON_HUMAN_REQUEST_PAUSE:
        if not turn_manager.mark_human_request_seen(
            turn_id=ctx.turn_id,
            job_id=ctx.job_id,
            request_id=request_id,
        ):
            # baton resends the whole event on a disconnect-and-reconnect: the same request does not
            # enter the wait again. If the answer has not been delivered yet, resend it here (answers submitted while the
            # WS was down must not be lost).
            await turn_manager.flush_pending_answer(ctx)
            return
        if kind == "question" and await _auto_answer_question(
            app,
            ctx,
            request_id=request_id,
            title=title,
            description=description,
            options=options,
            questions=questions,
        ):
            return
        await _enter_human_wait(
            app,
            ctx,
            request_id=request_id,
            kind=kind,
            title=title,
            description=description,
            options=options,
            questions=questions,
        )
        return
    action = ON_HUMAN_REQUEST_TERMINATE
    # The terminate decision = no longer waiting for a human: the previous wait state must be withdrawn
    await _leave_human_wait(app, ctx)
    # Record the decision and the request text on the job context first, then deliver the command: the command delivery awaits,
    # and a turn_finished may be handled in between — record the mark first so that side sees a human-request close
    # (otherwise the stop_reason of the job row and the turn row would be inconsistent).
    ctx.human_request = {
        "request_id": request_id,
        "kind": kind,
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
        logger.warning(
            "turn %s human request decision delivery failed (no active connection)", ctx.turn_id
        )
    if ctx.human_request.get("request_id") == request_id:
        ctx.human_request["delivered"] = delivered


async def _handle_human_request_closed(app: web.Application, ctx: ActiveTurn, data: dict) -> None:
    """agent 在决定到达前自行结束了某条人工请求（协议 §5.2 human_request_closed）。

    触发场景：部分 agent 对提问类反向请求有内置计时器（旧版 zcode 对
    AskUserQuestion 是 300 秒），到点自动作答并继续执行——轮次没有结束，
    §7.1.5 的 turn_finished 释放路径覆盖不到。podium 收到本事件后撤掉
    agent_question 等待态（job 回运行态、清掉 waiting_request、广播 job 帧）：
    提问卡片据此显示「agent 已自行继续」，此后的迟到提交走既有 409
    （not_waiting）。等待中提交、还没送达的答案一并清掉——baton 对已关闭
    的请求会把迟到决定幂等回绝，送了也是白送。

    幂等：job 已不在等待态时 leave 是空操作；重复事件（断线重发）无害。
    """
    store = app[KEY_STORE]
    request_id = str(data.get("request_id") or "")
    if ctx.human_request and ctx.human_request.get("request_id") == request_id:
        ctx.human_request = None
    answer = ctx.human_answer
    if answer and answer.get("request_id") == request_id and not answer.get("delivered"):
        ctx.human_answer = None
    if ctx.job_id is None or ctx.execution_index is None:
        return
    if await store.leave_waiting_agent_job(
        ctx.job_id,
        turn_id=ctx.turn_id,
        execution_index=ctx.execution_index,
        request_id=request_id,
        changed_at=now_ts(),
    ):
        logger.info(
            "turn %s: agent closed human request %s on its own; waiting state removed, job back to running",
            ctx.turn_id,
            request_id,
        )
    row = await store.get_job(ctx.job_id)
    if row is not None:
        await _publish_job_frame(app, ctx, row)


async def _apply_event(
    app: web.Application,
    conn: BatonConnection,
    ctx: ActiveTurn,
    message: dict,
    inserted: bool,
) -> None:
    """One event's typed handling and broadcast (the ingestion pipeline has already persisted it; order is guaranteed by the consumer coroutine).

    inserted=False = a duplicate event (baton resends the whole event on a
    disconnect-and-reconnect): only the decision re-delivery of a human request
    must pass (baton re-waits for the decision after receiving the resent event,
    and stays suspended forever without the delivery); everything else is dropped.
    """
    store = app[KEY_STORE]
    bus = app[KEY_BUS]

    event = str(message.get("event", ""))
    ts = str(message.get("ts", ""))
    data = message.get("data") if isinstance(message.get("data"), dict) else {}
    if not inserted:
        if event == "human_request":
            await _handle_human_request(app, ctx, data)
        return
    if (
        event == "message_chunk"
        and str(data.get("role") or "") == "user"
        and bool(data.get("human_input"))
        and ctx.human_answer_recorded
    ):
        # baton 的 §7.1.7 接续原文 chunk：提交时已物化 origin=human 记录
        # （api/turns.py _submit_agent_answer，Issue #120），不再重复落库 /
        # 转发，避免同一句话出现两条用户消息。极端情形（podium 在等待期重启、
        # 内存标记丢失）退化成两条记录，属可接受的降级。
        return
    if event == "session_started" and not conn.prompt_sent:
        # The prompt timing contract (protocol §3): delivered after session_started, only one per connection
        conn.prompt_sent = True
        agent_session_id = data.get("agent_session_id")
        # Release the startup guard of _run_and_reconcile (Issue #229):
        # establishment succeeded, the job may run as long as it needs to
        ctx.session_started.set()
        # The successful spawn transaction sets started_at and starts elapsed
        # timing. session_started may arrive later and must not move that task
        # boundary forward.
        await store.record_session_started(
            ctx.turn_id,
            started_at=ts,
            agent_session_id=agent_session_id,
        )
        if ctx.job_id is not None and isinstance(agent_session_id, str) and agent_session_id:
            await store.update_job(ctx.job_id, agent_session_id=agent_session_id)
        if isinstance(agent_session_id, str) and agent_session_id:
            # The binding redundant backfill (protocol §4: the two channels are redundant to each other). The key follows the
            # provider of the in-flight job (the provider of a C3 orchestration step may differ from the turn's) + the
            # conversation slot of the in-flight job (None equivalent to the main slot main)
            await store.put_binding(
                ctx.session_id,
                ctx.job_provider or ctx.provider,
                agent_session_id,
                now_ts(),
                conversation=ctx.conversation or "main",
            )
        # The execution record of this dispatch (the common send entry): the
        # prepared display copy plus the send attempt land before the prompt
        # frame goes out — the facts are saved first, the dispatch starts
        # after. Only template jobs record (a step with step_type, or a
        # formatter); the simple turn's _main job stays record-free. A record
        # save failure surfaces the same way as any ingest write failure (the
        # connection's error path) — an input that cannot be recorded is not
        # sent.
        if ctx.job_id is not None:
            dispatched_job = await store.get_job(ctx.job_id)
            if dispatched_job is not None and (
                dispatched_job["step_type"] is not None or dispatched_job["kind"] == "formatter"
            ):
                display_blocks, prompt_redactions = build_prompt_display_copy(
                    ctx.prompt_blocks, ctx.prompt_redaction_secrets
                )
                await store.append_prompt_dispatch_records(
                    ctx.job_id,
                    purpose="format_retry" if ctx.format_retry_count else "initial",
                    blocks=display_blocks,
                    redactions=prompt_redactions,
                    created_at=now_ts(),
                )
                # The summary moved (prompt state / revision): the clients get
                # the fresh snapshot without waiting for a status change
                dispatched_job = await store.get_job(ctx.job_id)
                if dispatched_job is not None:
                    await _publish_job_frame(app, ctx, dispatched_job)
        prompt_frame = {
            "frame": "command",
            "cmd": "prompt",
            "cmd_id": new_command_id(),
            "session_id": ctx.session_id,
            "prompt": ctx.prompt_blocks,
        }
        await conn.send_json(prompt_frame)
    elif event == "message_chunk":
        # Aggregation (§5.5 server formal path): assemble on arrival; close the old message and land it on a key switch
        closed = ctx.aggregator.feed_chunk(
            message_id=data.get("message_id"),
            role=data.get("role"),
            subagent=message.get("subagent"),
            block_index=data.get("block_index"),
            content=data.get("content"),
            ts=ts,
            synthetic=bool(data.get("synthetic_message_id")),
            human_input=bool(data.get("human_input")),
        )
        if closed is not None:
            await _insert_aggregated(store, bus, ctx, closed)
    elif event == "message":
        # The complete message passes straight through (carrying its own close semantics): flush the current buffer first, then land the passthrough row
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
        # Explicit close: produce the current buffer
        closed = ctx.aggregator.feed_message_end(ts)
        if closed is not None:
            await _insert_aggregated(store, bus, ctx, closed)
    elif event == "human_request":
        # A human request initiated by the agent: decide per the step attribute and deliver (protocol §3 / §7.1)
        await _handle_human_request(app, ctx, data)
    elif event == "human_request_closed":
        # agent 在决定到达前自行结束了该请求（协议 §5.2；如旧版 zcode 提问的
        # 内置计时器到点自动作答）：撤掉等待态，卡片显示「agent 已自行继续」
        await _handle_human_request_closed(app, ctx, data)
    elif event == "tool_call":
        # terminate 决定送达之后 agent 又发起了新的工具调用：说明它没有按预期
        # 结束本轮，而是把终止应答当成了普通的工具失败继续干活（Issue #91 实测：
        # kimi 把 -32001 当「用户放弃回答」，接着把整个任务做完）。清掉 ctx 上的
        # 残留 terminate 标记，让 turn_finished 按 agent 自报的 stop_reason 收尾、
        # 引擎照常做转移评估，不再把这次结束误判成提问终止关闭。合规的 agent 收到
        # 终止应答后只会写一条最终消息就关闭、不会再调工具，所以「新的工具调用」
        # 是「终止未生效」的可靠信号；仅清内存标记，已写入数据库的
        # waiting_request 等状态不受影响（本路径不经过等待态）。
        request = ctx.human_request
        if (
            request
            and request.get("action") == ON_HUMAN_REQUEST_TERMINATE
            and request.get("delivered")
        ):
            ctx.human_request = None
            logger.info(
                "turn %s: terminate decision did not take effect (agent kept making tool calls); stale flag cleared, closing with the agent's own stop reason",
                ctx.turn_id,
            )
    elif event == "turn_finished":
        if ctx.turn_finished_received:
            return
        ctx.turn_finished_received = True
        # Flush the aggregation buffer first (the closed message ended_at = the ts of turn_finished), then set the state first
        closed = ctx.aggregator.flush(ts)
        if closed is not None:
            await _insert_aggregated(store, bus, ctx, closed)
        # The stop_reason reported by the agent itself (the enum is unchanged); on a human-request close, podium writes
        # its own decision value human_request — the two are different sources, do not mix them.
        raw_stop_reason = data.get("stop_reason")
        ctx.stop_reason = raw_stop_reason
        stop_reason = (
            HUMAN_REQUEST_STOP_REASON if _human_request_terminated(ctx) else raw_stop_reason
        )
        usage = prepare_reported_usage(data.get("usage"))
        turn_fields: dict[str, object] = {
            "stop_reason": stop_reason,
            "finished_at": ts,
            "duration_ms": data.get("duration_ms"),
        }
        if ctx.job_id is None:
            turn_fields["usage_json"] = usage_json(usage)
        await store.update_turn(
            ctx.turn_id,
            **turn_fields,
        )
        if ctx.job_id is not None:
            # A format-repair rerun updates the same job row. Only canonical
            # token fields and cost accumulate; context state keeps its latest value.
            job_row = await store.get_job(ctx.job_id)
            merged = merge_usage(
                json.loads(job_row["usage_json"]) if job_row and job_row["usage_json"] else None,
                usage,
            )
            await store.update_job(
                ctx.job_id,
                stop_reason=stop_reason,
                finished_at=ts,
                duration_ms=data.get("duration_ms"),
                usage_json=usage_json(merged or usage),
            )
            if ctx.orchestration is None:
                await store.update_turn(ctx.turn_id, usage_json=usage_json(merged or usage))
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
    elif event == "session_title":
        # Provider 会话标题（zcode generated / custom；first_input / default 与服务端
        # 自己的截断派生重复，忽略）。手动改过名的会话（title_source='user'）不被覆盖
        # （store 内守卫）；标题未变是幂等空操作（resume 兜底每个 turn 都会重发一次）。
        # 应用成功后向网页订阅方发专用 session_title 帧（实时改标题的唯一通知源；
        # 尾部通用 event 帧照发，但前端不从那里取标题——策略只在服务端算一次）。
        title = data.get("title")
        source = data.get("source")
        applied = (
            isinstance(title, str)
            and bool(title)
            and source not in ("first_input", "default")
            and await store.apply_provider_title(ctx.session_id, title)
        )
        if applied:
            bus.publish(
                session_id=ctx.session_id,
                turn_id=None,
                frame={
                    "frame": "session_title",
                    "session_id": ctx.session_id,
                    "title": title,
                    "source": source,
                },
            )

    bus.publish(
        session_id=ctx.session_id,
        turn_id=ctx.turn_id,
        frame={
            "frame": "event",
            "turn_id": ctx.turn_id,
            "job_id": ctx.job_id,
            "event": message,
        },
    )
