"""turn_manager：发布 → 登记 → 委派 JobRunner / Engine 执行（设计文档 D3 / D13 / D14 / D16 / §6.4）。

职责边界（§5.2）：本模块管 turn 生命周期——发布校验、per-session 锁
（D13）、turn 行登记、令牌索引（D16）、取消 API、启动恢复、优雅关停；
「spawn → 监控 → 对账 → 冲刷」的执行细节委托 conductor.jobs.JobRunner
按 job 粒度执行；编排 turn（C3）委托 conductor.engine.Engine 驱动状态机。

- **发布**：校验 prompt 块白名单 → per-session 锁内「查在途 → 插行 → 登记」
  （D13：锁只覆盖毫秒级临界区，第二个并发请求随即因在途校验失败被拒）；
- **隐式 job**：每个简单 turn 登记时同步插入一条 `_main` job 行
  （kind=step，conversation 为 NULL 等价主槽），messages / events 按
  job_id 归因；
- **编排 turn**：publish_orchestrated_turn（conductor_template 发布体）→
  turn 行（provider NULL + 模板快照）→ Engine 按模板逐步调度；每个 job
  的上下文经 adopt/release 登记进令牌与活跃映射（attach / 取消共用）；
- **启动恢复**（D14）：起监听之前把全部非终态 turn 与非终态 job 批量置
  incomplete（error_code=server_restarted），防止崩溃重启后 session 永久 409；
- **关停**（§6.7）：对在途 baton 发 SIGTERM，最多等 10 秒收尸（无孤儿双保险之一）。
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from podium.bus import Bus
from podium.conductor.engine import Engine, OrchestrationHandle
from podium.conductor.human_request import (
    ACTION_ANSWER,
    HUMAN_REQUEST_STOP_REASON,
    ON_HUMAN_REQUEST_TERMINATE,
    HumanRequestCounter,
)
from podium.conductor.jobs import (
    STDERR_TAIL_MAX,
    ActiveTurn,
    CommandChannel,
    JobOutcome,
    JobRunner,
    reconcile_exit,
)
from podium.conductor.renderer import render_sugared_single_prompt
from podium.conductor.resume import decide_resume
from podium.ids import new_command_id, new_job_id, new_turn_id, now_ts
from podium.serializers import turn_to_api
from podium.store import NONTERMINAL_STATUSES, Store
from podium.textutil import append_attachment_hint, attachment_hint_blocks, text_content
from podium.uploads import StagingFileMissing, UploadStore

logger = logging.getLogger("podium.turn")

# 协议 §3：prompt[] 只允许 text / resource_link 两类块
ALLOWED_PROMPT_BLOCK_TYPES = {"text", "resource_link"}
SHUTDOWN_GRACE_SECONDS = 10.0

# 重导出：ActiveTurn / CommandChannel 从此前的 turn_manager 位置迁移到
# conductor.jobs（既有导入路径保持可用）
__all__ = [
    "ActiveTurn",
    "CommandChannel",
    "InvalidPromptBlock",
    "ProviderMissing",
    "SessionBusy",
    "SessionNotFound",
    "StagingFileMissing",
    "TurnManager",
    "STDERR_TAIL_MAX",
    "reconcile_exit",
    "validate_prompt_blocks",
]


class SessionBusy(Exception):
    """会话已有在途 turn（D13 互斥）。"""


class SessionNotFound(Exception):
    """会话不存在（发布锁内校验；API 层转 404，封堵与删除的交错竞态）。"""


class InvalidPromptBlock(ValueError):
    """prompt 块类型不在白名单（协议 §3 只允许 text / resource_link）。"""


class OrchestrationPublishError(ValueError):
    """编排发布失败（可转 400 指名步骤；如 entry 步骤 provider 解析失败）。"""


class ProviderMissing(ValueError):
    """provider 缺失且会话无缺省值（入队 fail-fast 用，可转 400；设计 §4.2）。"""


@dataclass
class PublishStarted:
    """publish_or_enqueue 的结果：直接开始执行（与既有直接发布同形态）。"""

    ctx: ActiveTurn


@dataclass
class PublishEnqueued:
    """publish_or_enqueue 的结果：会话忙（或队列非空），请求已入排队队列。"""

    queue_id: str


def validate_prompt_blocks(prompt_blocks: list[dict]) -> None:
    """prompt 块白名单校验：非空列表 + 每块是 dict 且 type ∈ {text, resource_link}。"""
    if not isinstance(prompt_blocks, list) or not prompt_blocks:
        raise InvalidPromptBlock("prompt 不能为空（必须至少一个块）")
    for block in prompt_blocks:
        if not isinstance(block, dict) or block.get("type") not in ALLOWED_PROMPT_BLOCK_TYPES:
            raise InvalidPromptBlock(
                f"prompt 块类型不在白名单（只允许 {sorted(ALLOWED_PROMPT_BLOCK_TYPES)}）"
            )


class TurnManager:
    """turn 生命周期管理：发布 / 登记 / 取消 / 恢复 / 关停（执行委托 JobRunner / Engine）。"""

    def __init__(
        self,
        store: Store,
        bus: Bus,
        baton_exec: str,
        *,
        spawn_env: dict[str, str] | None = None,
        uploads_home: Path | None = None,
    ) -> None:
        self._store = store
        self._bus = bus
        self._runner = JobRunner(store, bus, baton_exec, spawn_env=spawn_env)
        self._engine = Engine(store=store, bus=bus, runner=self._runner, manager=self)
        # W11 附件归属重写：None = 未接线（直接构造的测试实例等），发布时
        # 跳过暂存归属逻辑；server 组装时传 config.home / "uploads"
        self._uploads = UploadStore(uploads_home) if uploads_home is not None else None
        # 排队队列管理方（设计 §4）：注入自身引用（与 Engine 同款，避免循环导入）
        from podium.queue_manager import QueueManager

        self.queue_manager = QueueManager(store, bus, manager=self)
        self._locks: dict[str, asyncio.Lock] = {}
        # T3 多在途（§4.3.3）：会话 → 在途上下文集合（simple turn 一个、
        # 编排 turn 为占位 + 各分支 job 上下文）；adopt 追加、release 移除
        self._active: dict[str, set[ActiveTurn]] = {}
        self._tokens: dict[str, ActiveTurn] = {}  # token -> ctx（D16 握手比对集合）
        # 编排 turn 的占位上下文（turn_id -> ctx；取消传播与终态释放的登记处）
        self._orchestrations: dict[str, ActiveTurn] = {}
        # 人工请求的提问次数计数（按 turn + 步骤分别记）
        self._human_requests = HumanRequestCounter()

    @property
    def server_base_url(self) -> str:
        """spawn 注入的 server 地址（透传给 JobRunner）。"""
        return self._runner.server_base_url

    @server_base_url.setter
    def server_base_url(self, value: str) -> None:
        self._runner.server_base_url = value

    # ---- D16：令牌 ----

    def resolve_token(self, token: str | None) -> ActiveTurn | None:
        """令牌 → turn 上下文（对在途 turn 令牌全集逐个恒定时间比对）。"""
        if not token:
            return None
        for expected, ctx in self._tokens.items():
            if hmac.compare_digest(expected, token):
                return ctx
        return None

    # ---- 编排 job 上下文的登记 / 释放（Engine 调用） ----

    def adopt_job_context(self, jctx: ActiveTurn) -> None:
        """编排 job 的上下文进入令牌与活跃映射（WS 握手预关联 / 取消可达）。
        T3 多在途：追加进会话的上下文集合（并行分支互不覆盖）。"""
        self._tokens[jctx.token] = jctx
        self._active.setdefault(jctx.session_id, set()).add(jctx)

    def release_job_context(self, jctx: ActiveTurn) -> None:
        """job 上下文退出映射（幂等；终态后由引擎统一释放）。"""
        self._tokens.pop(jctx.token, None)
        contexts = self._active.get(jctx.session_id)
        if contexts is not None:
            contexts.discard(jctx)
            if not contexts:
                self._active.pop(jctx.session_id, None)
        self._cleanup_lock_if_idle(jctx.session_id)

    def release_orchestration(self, turn_id: str) -> None:
        """编排终态：释放占位上下文并清理锁字典（D13 防无限增长）。"""
        self._human_requests.forget_turn(turn_id)
        placeholder = self._orchestrations.pop(turn_id, None)
        if placeholder is None:
            return
        self._tokens.pop(placeholder.token, None)
        contexts = self._active.get(placeholder.session_id)
        if contexts is not None:
            contexts.discard(placeholder)
            if not contexts:
                self._active.pop(placeholder.session_id, None)
        self._cleanup_lock_if_idle(placeholder.session_id)

    def _cleanup_lock_if_idle(self, session_id: str) -> None:
        lock = self._locks.get(session_id)
        if lock is not None and not lock.locked() and not self._active.get(session_id):
            self._locks.pop(session_id, None)

    # ---- 连接管理（/ws/baton 用） ----

    def attach_connection(self, ctx: ActiveTurn, connection) -> None:
        """attach 完成后挂上活动连接（命令下发的通道）。"""
        ctx.connection = connection

    def detach_connection(self, ctx: ActiveTurn, connection) -> None:
        """连接断开后摘除（幂等；重连会挂新连接）。"""
        if ctx.connection is connection:
            ctx.connection = None

    async def send_command(self, ctx: ActiveTurn, cmd: str, extra: dict | None = None) -> bool:
        """经活动连接下发命令帧（无活动连接返回 False，由调用方走兜底路径）。"""
        connection = ctx.connection
        if connection is None:
            return False
        frame: dict[str, Any] = {
            "frame": "command",
            "cmd": cmd,
            "cmd_id": new_command_id(),
            "session_id": ctx.session_id,
        }
        frame.update(extra or {})
        await connection.send_json(frame)
        return True

    async def cancel_turn(self, ctx: ActiveTurn) -> bool:
        """下发 cancel_turn 命令（S2 取消 API 的命令路径；无连接由调用方 SIGTERM 兜底）。"""
        return await self.send_command(ctx, "cancel_turn")

    # ---- 取消 API（§6.5：命令优先 / SIGTERM 兜底；T3 多播） ----

    def active_contexts_by_turn(self, turn_id: str) -> list[ActiveTurn]:
        """一个 turn 的全部在途上下文（T3 多在途：占位 + 各分支 job）。"""
        result: list[ActiveTurn] = []
        for contexts in self._active.values():
            for ctx in contexts:
                if ctx.turn_id == turn_id:
                    result.append(ctx)
        return result

    def job_context(self, turn_id: str, job_id: str) -> ActiveTurn | None:
        """按 turn + job 找在途上下文（agent 应答提交的归属判定用）。"""
        for ctx in self.active_contexts_by_turn(turn_id):
            if ctx.job_id == job_id:
                return ctx
        return None

    def active_turn_by_id(self, turn_id: str) -> ActiveTurn | None:
        """按 turn id 找在途上下文（在途数量级极小，线性查找无碍）。"""
        contexts = self.active_contexts_by_turn(turn_id)
        return contexts[0] if contexts else None

    async def cancel(self, ctx: ActiveTurn) -> str:
        """取消在途 turn（§6.5）：有活动连接优先发命令，无连接向进程发
        SIGTERM。T3 多播（§4.3.3）：对该 turn 的全部在途上下文逐个下发
        取消命令 / 终止进程；编排 turn 置位用户取消标记并放弃其全部人工
        等待器（引擎在当前各 job 终态后停止推进，turn 终态 cancelled）。
        返回实际采取的手段："command" | "sigterm" | "none"（多播取最高
        优先级：任一上下文走了命令通道即报 "command"，与上下文遍历顺序
        无关）。
        """
        orchestration = ctx.orchestration
        if orchestration is not None:
            orchestration.user_cancel_requested = True
            # human 等待态（C5）：无提交无超时时取消不会自行唤醒——以哨兵
            # 值唤醒该 turn 的全部等待器，引擎按 user_cancel_requested 收口
            self._engine.cancel_human_wait(ctx.turn_id)
        used_command = False
        used_sigterm = False
        for target in self.active_contexts_by_turn(ctx.turn_id):
            if target.connection is not None and await self.cancel_turn(target):
                used_command = True
                continue
            proc = target.process
            if proc is not None and proc.returncode is None:
                proc.terminate()
                logger.info("turn %s 取消：无活动连接，已向 baton 发送 SIGTERM", ctx.turn_id)
                used_sigterm = True
        if used_command:
            return "command"
        if used_sigterm:
            return "sigterm"
        return "none"

    # ---- 发布 ----

    # ---- 编排标识与跨编排桥接（C6 §4.11.3） ----

    @staticmethod
    def turn_identity(row) -> str:
        """turn 的编排标识 = 模板名 + 版本 + entry 步骤 provider（§4.11.3）。

        糖化 single 的标识特例 = `__single__:<provider>`（name 恒 __single__、
        version 0，仅作标识，不落 templates 表）。
        """
        if row["mode"] == "orchestrated":
            name = row["template_name"] or ""
            version = row["template_version"]
            return f"{name}:{version}:{row['provider']}"
        return f"__single__:{row['provider']}"

    def bridge_payload_for(self, prev_row) -> dict | None:
        """判定本 turn 相对上一 turn 是否桥接（标识不同即桥接）。

        返回桥接载荷 {"prev_response", "history_url"}；不桥接返回 None。
        prev_response 为上一 turn 的 final response（失败 / 中断终态为空，
        结果段整段省略，背景说明仍提供）。
        """
        prev_response = prev_row.get("response_text") or None
        return {
            "prev_response": prev_response,
            "history_url": (
                f"{self.server_base_url}/api/sessions/{prev_row['session_id']}/messages"
            ),
        }

    async def publish_turn(
        self,
        *,
        session_id: str,
        provider: str,
        workdir: str,
        prompt_blocks: list[dict],
        agent: str | None = None,
        thought_level: str | None = None,
    ) -> ActiveTurn:
        """发布一个 turn：校验 → 登记（锁内）→ 异步执行。返回在途上下文。

        C6 桥接：与上一 turn 编排标识不同（如换 provider 的 single→single）
        时，prompt 糖化为桥接格式（用户输入 + 上一轮任务的结果 + 背景说明）；
        标识相同（同 provider 连续 single）→ prompt 块原样下发，逐字等价。
        """
        validate_prompt_blocks(prompt_blocks)
        ctx = await self.open_turn(
            session_id=session_id,
            provider=provider,
            workdir=workdir,
            prompt_blocks=prompt_blocks,
            agent=agent,
            thought_level=thought_level,
            single_identity=f"__single__:{provider}",
        )
        ctx.task = asyncio.get_running_loop().create_task(self._run_turn(ctx))
        return ctx

    def resolve_human_input(self, turn_id: str, payload: dict, job_id: str | None = None) -> bool:
        """人工提交唤醒在途等待（C5）。False = 无等待器（重启后走 resume）。

        T3：job_id 给定时精确唤醒该 job 的等待器（并行双人工步骤各自
        提交各自唤醒，见引擎同名方法的说明）。"""
        return self._engine.resolve_human_input(turn_id, payload, job_id=job_id)

    # ---- agent 人工请求（维度一） ----

    def count_human_request(
        self, *, turn_id: str, step_id: str, job_id: str | None, request_id: str
    ) -> tuple[int, bool]:
        """记一次人工请求 → (本步骤累计次数, 是否首次计数)。

        同一步骤内多次提问共用一个额度，不同步骤各自计数；断线重连重发的
        同一条请求不重复计数。
        """
        return self._human_requests.record(
            turn_id=turn_id, step_id=step_id, job_id=job_id, request_id=request_id
        )

    async def deliver_human_answer(
        self, ctx: ActiveTurn, *, request_id: str, choice: str, text: str
    ) -> bool:
        """下发回答决定（action=answer）：把人工的回答送回正在等待的 agent。

        返回 False = 没有活动连接（WS 断开），回答暂存在上下文里，重连后
        由 flush_pending_answer 补发。
        """
        return await self.send_command(
            ctx,
            "human_request_resolve",
            extra={
                "job_id": ctx.job_id,
                "request_id": request_id,
                "action": ACTION_ANSWER,
                "choice": choice,
                "text": text,
            },
        )

    async def flush_pending_answer(self, ctx: ActiveTurn) -> bool:
        """重连后补发还没送达的回答（WS 断开期间提交的回答不能丢）。

        返回 True = 这次补发送达。job 已经结束（取消 / 超时 / agent 自行
        收尾）时不再送——迟到的回答由 baton 幂等回拒。
        """
        answer = ctx.human_answer
        if not answer or answer.get("delivered"):
            return False
        if ctx.job_id is not None:
            job_row = await self._store.get_job(ctx.job_id)
            if job_row is None or job_row["status"] != "running":
                return False
        delivered = await self.deliver_human_answer(
            ctx,
            request_id=str(answer.get("request_id") or ""),
            choice=str(answer.get("choice") or ""),
            text=str(answer.get("text") or ""),
        )
        if delivered:
            answer["delivered"] = True
            request = ctx.human_request
            if request and request.get("request_id") == answer.get("request_id"):
                request["delivered"] = True
        return delivered

    async def resume_orchestrated_turn(self, turn_id: str, resume_job_id: str) -> bool:
        """重启后从已提交的 human job 接续（C5 §4.10.3，提交端点调用）。

        重建占位上下文（取消 / 终态释放登记）并启动 resume 任务。
        返回 False = turn 不满足接续条件（非 running 编排 / 仍在等待提交）。
        """
        row = await self._store.get_turn(turn_id)
        if row is None or row["status"] != "running" or row["mode"] != "orchestrated":
            return False
        waiting = await self._store.get_waiting_human_job(turn_id)
        if waiting is not None:
            return False  # 仍在等待（提交未落定），不接续
        session = await self._store.get_session(row["session_id"])
        # ---- 以下为同步段（无 await），杜绝接续竞态 ----
        if turn_id in self._orchestrations:
            if self._engine.has_human_waiter(turn_id):
                return True  # 在途且等待中：拒绝重复接续
            # 在途登记存在但引擎已无等待器（同进程引擎被替换等场景）→
            # 接管：清掉残留登记，旧任务随后取消，启动 resume
            stale = self._orchestrations.pop(turn_id)
            self._tokens.pop(stale.token, None)
            contexts = self._active.get(stale.session_id)
            if contexts is not None:
                contexts.discard(stale)
                if not contexts:
                    self._active.pop(stale.session_id, None)
            stale_task = stale.task
        else:
            stale_task = None
        session_id = row["session_id"]
        handle = OrchestrationHandle()
        placeholder = ActiveTurn(
            turn_id=turn_id,
            session_id=session_id,
            provider="",
            agent=None,
            workdir=row["workdir"],
            prompt_blocks=json.loads(row["prompt_json"]),
            token=secrets.token_urlsafe(32),
            created_at=now_ts(),
            orchestration=handle,
        )
        self._active.setdefault(session_id, set()).add(placeholder)
        self._tokens[placeholder.token] = placeholder
        self._orchestrations[turn_id] = placeholder
        placeholder.task = asyncio.get_running_loop().create_task(
            self._engine.resume_turn(
                turn_id=turn_id,
                session_id=session_id,
                template=json.loads(row["template_json"]),
                workdir=row["workdir"],
                prompt_blocks=json.loads(row["prompt_json"]),
                default_provider=session.get("default_provider") if session else None,
                resume_job_id=resume_job_id,
                handle=handle,
            )
        )
        if stale_task is not None and not stale_task.done():
            stale_task.cancel()
        return True

    async def publish_orchestrated_turn(
        self,
        *,
        session_id: str,
        workdir: str,
        prompt_blocks: list[dict],
        template_row: dict,
        default_provider: str | None = None,
    ) -> ActiveTurn:
        """发布编排 turn（§4.5 / §6.1，conductor_template 发布体）。

        锁内登记：turn 行（mode=orchestrated + 模板快照 + provider=解析出的
        entry 步骤 provider，C6 §4.11.4 消除 NULL）+ user 消息（不归因到任何
        job）；占位上下文登记活跃映射（取消 / session 占用语义与简单 turn
        一致），编排任务异步启动（Engine 驱动）。C6 桥接：与上一 turn 编排
        标识不同时，入口步骤经桥接段获得上一轮交付（§4.11.3）。

        维度二接续：模板声明 `on_abnormal_exit: "resume"` 且上一环 turn 异常
        收尾时，新 turn 从断开步骤接着跑（`resumed_from` 指向上一环 turn），
        产物与循环预算在接续链上继承；条件不满足一律按 restart 处理。
        """
        validate_prompt_blocks(prompt_blocks)
        lock = self._locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            return await self._publish_orchestrated_locked(
                session_id=session_id,
                workdir=workdir,
                prompt_blocks=prompt_blocks,
                template_row=template_row,
                default_provider=default_provider,
            )

    async def _publish_orchestrated_locked(
        self,
        *,
        session_id: str,
        workdir: str,
        prompt_blocks: list[dict],
        template_row: dict,
        default_provider: str | None = None,
        turn_id: str | None = None,
    ) -> ActiveTurn:
        """publish_orchestrated_turn 的无锁内核（调用方必须已持有该会话的
        发布锁，D13）。

        行为与公开方法完全一致：查会话 → 查在途 → 插行 → 物化消息 →
        登记占位 → 启动引擎任务。单独拆出是为了后续排队发布入口能在同一把
        锁内复用登记逻辑（本阶段不改任何对外行为）。turn_id 可由调用方
        预生成传入（排队出队要先广播带 turn_id 的 dequeue 帧）；缺省进程内
        生成。
        """
        if not await self._store.session_exists(session_id):
            raise SessionNotFound(f"session 不存在：{session_id}")
        active = await self._store.get_active_turn(session_id)
        if active is not None:
            raise SessionBusy(f"session 已有在途 turn：{active['turn_id']}")
        # W11 归属重写：暂存附件移入本会话目录、块里的 uri 改写为最终路径。
        # 在查在途之后、插行之前——会话忙不搬运文件；暂存缺失（超时清理或
        # 已被取走）抛 StagingFileMissing 由 API 层转 400，不落任何行。
        # 此后本函数的 insert_turn / insert_message / 引擎初始块与下发块
        # 同源，三处一致；重写先于 W3 附件拼接（附加段引用最终路径）。
        if self._uploads is not None:
            prompt_blocks = self._uploads.claim(session_id, prompt_blocks)
        turn_id = turn_id or new_turn_id()
        now = now_ts()
        # 上一 turn（桥接判定与接续判定用；必须在插入本 turn 之前取）
        prev = await self._store.get_last_turn(session_id)
        body: dict = json.loads(template_row["body_json"])
        body["version"] = template_row["version"]
        # entry 步骤 provider 解析（§4.5：步骤回退发布缺省，仍缺则 400）
        entry_provider = (
            (body.get("steps") or {}).get(body.get("entry"), {}).get("provider")
        ) or default_provider
        if not entry_provider:
            raise OrchestrationPublishError(f"步骤 {body.get('entry')} 无法解析出 provider")
        # 接续判定（维度二）：条件不满足即按 restart 处理（原因写日志）
        resume_plan, resume_reason = await decide_resume(
            self._store, template=body, prev_turn=prev, new_turn_id=turn_id
        )
        logger.info("turn %s 的接续判定：%s", turn_id, resume_reason)
        await self._store.insert_turn(
            turn_id=turn_id,
            session_id=session_id,
            provider=entry_provider,  # C6 §4.11.4：统一记 entry provider
            agent=None,
            thought_level=None,
            workdir=workdir,
            prompt_blocks=prompt_blocks,
            status="pending",
            created_at=now,
            mode="orchestrated",
            template_name=template_row["name"],
            template_version=template_row["version"],
            template_json=json.dumps(body, ensure_ascii=False),
            # 接续链：指向上一环 turn（NULL = 不是接续出来的 turn）
            resumed_from=prev["turn_id"] if resume_plan is not None else None,
        )
        # 「最近任务活动时间」口径的第一个刷新点：turn 发布（pending 建立）
        await self._store.touch_session_activity(session_id, now)
        # user prompt 落库（不归因到任何 job：编排 turn 无隐式 _main job）
        await self._store.insert_message(
            turn_id=turn_id,
            session_id=session_id,
            message_id=f"p_{turn_id}",
            role="user",
            origin="podium",
            content_blocks=prompt_blocks,
            content_text=text_content(prompt_blocks),
            started_at=now,
            ended_at=now,
        )
        # 占位上下文：session 占用 / 取消入口（真实 baton 上下文由 Engine
        # 逐 job 登记与释放）。句柄在发布时就创建并挂上——发布与引擎启动
        # 之间的取消经它生效（引擎循环每次推进前检查该标记）
        handle = OrchestrationHandle()
        bridge = None
        if prev is not None:
            this_identity = f"{template_row['name']}:{template_row['version']}:{entry_provider}"
            if self.turn_identity(prev) != this_identity:
                bridge = self.bridge_payload_for(prev)
        placeholder = ActiveTurn(
            turn_id=turn_id,
            session_id=session_id,
            provider="",
            agent=None,
            workdir=workdir,
            prompt_blocks=prompt_blocks,
            token=secrets.token_urlsafe(32),
            created_at=now,
            orchestration=handle,
        )
        self._active.setdefault(session_id, set()).add(placeholder)
        self._tokens[placeholder.token] = placeholder
        self._orchestrations[turn_id] = placeholder
        await self._publish_turn_frame(placeholder)
        placeholder.task = asyncio.get_running_loop().create_task(
            self._engine.run_turn(
                turn_id=turn_id,
                session_id=session_id,
                template=body,
                workdir=workdir,
                prompt_blocks=prompt_blocks,
                default_provider=default_provider,
                handle=handle,
                bridge=bridge,
                resume_plan=resume_plan,
            )
        )
        return placeholder

    async def publish_or_enqueue(
        self,
        *,
        session_id: str,
        provider: str | None,
        workdir: str,
        prompt_blocks: list[dict],
        agent: str | None = None,
        thought_level: str | None = None,
        template_row: dict | None = None,
        default_provider: str | None = None,
    ) -> PublishStarted | PublishEnqueued:
        """统一发布入口（设计 §4.3）：空闲直接执行；忙或队列非空 → 入队。

        锁内判定：有在途 turn → 入队（202 queued 语义）；空闲但队列非空 →
        保 FIFO——后来者排到队尾、队首立刻启动（封堵「终态落库与排空之间」
        的竞态窗口）；空闲且队列空 → 走既有无锁内核直接发布，行为与原
        publish_turn / publish_orchestrated_turn 完全一致。
        template_row 给定时为编排发布（缺省 provider 经 default_provider 回退）。
        入队前完成与直接发布同口径的 provider 缺省回退解析（设计 §4.2）：
        解析失败入队即 fail-fast（ProviderMissing / OrchestrationPublishError，
        API 层转 400），不产生排队行。
        """
        validate_prompt_blocks(prompt_blocks)
        lock = self._locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            if not await self._store.session_exists(session_id):
                raise SessionNotFound(f"session 不存在：{session_id}")
            active = await self._store.get_active_turn(session_id)
            if active is None and await self._store.count_queued_tasks(session_id) == 0:
                # 空闲且队列空：直接发布（既有路径，行为不变）
                if template_row is not None:
                    ctx = await self._publish_orchestrated_locked(
                        session_id=session_id,
                        workdir=workdir,
                        prompt_blocks=prompt_blocks,
                        template_row=template_row,
                        default_provider=default_provider,
                    )
                else:
                    ctx = await self._open_turn_locked(
                        session_id=session_id,
                        provider=provider or "",
                        workdir=workdir,
                        prompt_blocks=prompt_blocks,
                        agent=agent,
                        thought_level=thought_level,
                        single_identity=f"__single__:{provider}",
                    )
                    ctx.task = asyncio.get_running_loop().create_task(self._run_turn(ctx))
                return PublishStarted(ctx)
            # 忙，或空闲但队列非空：入队（模板快照在入队时冻结）。
            # 入队校验与直接发布同口径（设计 §4.2）：provider 缺省回退解析
            # 前置——解析失败入队即 fail-fast，不产生排队行；解析结果存入
            # 排队行（出队路径无需重复解析）
            resolved_provider = provider
            if not resolved_provider:
                session = await self._store.get_session(session_id)
                resolved_provider = session.get("default_provider") if session else None
            if template_row is not None:
                # 编排：entry 步骤 provider 必须在入队时就能解析（与无锁内核
                # 同口径；出队不再读 templates 表，快照即最终依据）
                body: dict = json.loads(template_row["body_json"])
                entry_provider = (
                    (body.get("steps") or {}).get(body.get("entry"), {}).get("provider")
                ) or resolved_provider
                if not entry_provider:
                    raise OrchestrationPublishError(f"步骤 {body.get('entry')} 无法解析出 provider")
            elif not resolved_provider:
                raise ProviderMissing("缺少 provider（发布参数与会话缺省值都没有）")
            queue_id = await self.queue_manager.enqueue(
                session_id=session_id,
                provider=resolved_provider,
                workdir=workdir,
                prompt_blocks=prompt_blocks,
                agent=agent,
                thought_level=thought_level,
                template_row=template_row,
            )
            if active is None:
                # 空闲但队列非空的竞态分支（§4.3）：队首立刻启动，FIFO 不变量保持
                await self.queue_manager.drain_locked(session_id)
            return PublishEnqueued(queue_id)

    async def drain_session_queue(self, session_id: str) -> bool:
        """编排 turn 终态的排空委派（Engine._finalize_turn 末尾调用，§4.4）。"""
        return await self.queue_manager.drain_queue(session_id)

    async def drain_startup_queues(self) -> int:
        """启动排空（§4.4-3）：对「有排队行且无在途 turn」的会话各排空一次。

        在启动恢复（D14）之后调用：被重启中断的会话已空闲，队首自动开始。
        返回启动即开始执行的会话数。
        """
        started = 0
        for session_id in await self._store.list_queued_task_sessions():
            if await self.queue_manager.drain_queue(session_id):
                started += 1
        return started

    async def open_turn(
        self,
        *,
        session_id: str,
        provider: str,
        workdir: str,
        prompt_blocks: list[dict],
        agent: str | None = None,
        thought_level: str | None = None,
        ensure_session: bool = True,
        single_identity: str | None = None,
    ) -> ActiveTurn:
        """登记在途 turn（不 spawn）：锁内「查会话 → 查在途 → 插行 → 登记」。

        同时插入隐式 `_main` job 行（C1：简单 turn 的执行单位；messages /
        events 按其 job_id 归因）。ensure_session=True 时在锁内校验会话存在
        （SessionNotFound）——与 DELETE 共用同一把锁（D13），封堵「校验存在 /
        无在途」与删除之间的交错竞态。测试与 /ws/baton 单测可直接用它拿到
        令牌与上下文（不经过真实子进程）。
        """
        lock = self._locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            return await self._open_turn_locked(
                session_id=session_id,
                provider=provider,
                workdir=workdir,
                prompt_blocks=prompt_blocks,
                agent=agent,
                thought_level=thought_level,
                ensure_session=ensure_session,
                single_identity=single_identity,
            )

    async def _open_turn_locked(
        self,
        *,
        session_id: str,
        provider: str,
        workdir: str,
        prompt_blocks: list[dict],
        agent: str | None = None,
        thought_level: str | None = None,
        ensure_session: bool = True,
        single_identity: str | None = None,
        turn_id: str | None = None,
    ) -> ActiveTurn:
        """open_turn 的无锁内核（调用方必须已持有该会话的发布锁，D13）。

        行为与 open_turn 完全一致：查会话 → 查在途 → 插行 → 登记。单独
        拆出是为了后续排队发布入口能在同一把锁内复用登记逻辑（本阶段
        不改任何对外行为）。turn_id 可由调用方预生成传入（排队出队要先
        广播带 turn_id 的 dequeue 帧）；缺省进程内生成。
        """
        if ensure_session and not await self._store.session_exists(session_id):
            raise SessionNotFound(f"session 不存在：{session_id}")
        active = await self._store.get_active_turn(session_id)
        if active is not None:
            raise SessionBusy(f"session 已有在途 turn：{active['turn_id']}")
        # W11 归属重写：暂存附件移入本会话目录、块里的 uri 改写为最终路径。
        # 在查在途之后、插行之前——会话忙不搬运文件；暂存缺失（超时清理或
        # 已被取走）抛 StagingFileMissing 由 API 层转 400，不落任何行。
        # 此后 insert_turn / insert_message 与下发块同源（三处一致），重写
        # 先于 W3 附件拼接（附加段引用最终路径）。
        if self._uploads is not None:
            prompt_blocks = self._uploads.claim(session_id, prompt_blocks)
        turn_id = turn_id or new_turn_id()
        job_id = new_job_id()
        now = now_ts()
        # C6 桥接判定（锁内，与编排发布同口径）：与上一 turn 编排标识
        # 不同时，下发侧 prompt 糖化为桥接格式（用户输入 + 上一轮任务的
        # 结果 + 背景说明）；用户消息仍记录用户原始输入（历史 API 记用户
        # 原话，prompt_json / 下发为桥接全文，§4.10.3 同款解耦）
        # W3 附件路径拼接：非桥接分支在原始块列表后追加附加块；桥接分支
        # 在桥接文本块后追加（独立文本块，不并入桥接文本；附加段由原始块
        # 里的 file:// resource_link 生成）。turn 行与 user 消息记用户块
        # （见下方 insert_turn / insert_message），只有 job 行与 ctx 用加工
        # 后的下发块（§10.4 口径）；唯一例外：块列表经上方 W11 归属重写后，
        # 上传附件的 uri 三处一致已是最终路径
        job_prompt_blocks = append_attachment_hint(prompt_blocks)
        prev = await self._store.get_last_turn(session_id)
        if (
            single_identity is not None
            and prev is not None
            and self.turn_identity(prev) != single_identity
        ):
            bridge = self.bridge_payload_for(prev)
            prompt_text = render_sugared_single_prompt(
                user_input=text_content(prompt_blocks),
                prev_response=bridge["prev_response"],
                history_url=bridge["history_url"],
            )
            job_prompt_blocks = [
                {"type": "text", "text": prompt_text},
                *attachment_hint_blocks(prompt_blocks),
            ]
        await self._store.insert_turn(
            turn_id=turn_id,
            session_id=session_id,
            provider=provider,
            agent=agent,
            thought_level=thought_level,
            workdir=workdir,
            prompt_blocks=prompt_blocks,
            status="pending",
            created_at=now,
        )
        # 「最近任务活动时间」口径的第一个刷新点：turn 发布（pending 建立）
        await self._store.touch_session_activity(session_id, now)
        # 隐式 `_main` job（§4.0 不变量：每个 turn 至少有一个 job；
        # conversation 为 NULL，等价主槽）
        await self._store.insert_job(
            job_id=job_id,
            turn_id=turn_id,
            session_id=session_id,
            kind="step",
            step_id="_main",
            iteration=1,
            seq=1,
            provider=provider,
            agent=agent,
            workdir=workdir,
            conversation=None,
            thought_level=thought_level,
            prompt_json=json.dumps(job_prompt_blocks, ensure_ascii=False),
            status="pending",
            created_at=now,
        )
        # user prompt 落库（§7.3：发布请求内同步完成，保证历史可见；
        # origin=podium，message_id 由 podium 合成，发布即闭合；
        # 归因到隐式 _main job）
        await self._store.insert_message(
            turn_id=turn_id,
            session_id=session_id,
            message_id=f"p_{turn_id}",
            role="user",
            origin="podium",
            content_blocks=prompt_blocks,
            content_text=text_content(prompt_blocks),
            started_at=now,
            ended_at=now,
            job_id=job_id,
        )
        ctx = ActiveTurn(
            turn_id=turn_id,
            session_id=session_id,
            provider=provider,
            agent=agent,
            workdir=workdir,
            prompt_blocks=job_prompt_blocks,
            token=secrets.token_urlsafe(32),
            created_at=now,
            thought_level=thought_level,
            job_id=job_id,
            job_provider=provider,
        )
        self._active.setdefault(session_id, set()).add(ctx)
        self._tokens[ctx.token] = ctx
        # turn 帧：pending（创建）即推（订阅者先于 spawn 收到创建快照）
        await self._publish_turn_frame(ctx)
        return ctx

    def session_lock(self, session_id: str) -> asyncio.Lock:
        """会话的发布锁（D13：DELETE 与发布共用，调用方显式 async with）。"""
        return self._locks.setdefault(session_id, asyncio.Lock())

    # ---- 执行（委派 JobRunner）与终态 ----

    async def _run_turn(self, ctx: ActiveTurn) -> None:
        """执行隐式 _main job（spawn/监控/对账/冲刷在 JobRunner）→ turn 终态落库。"""
        outcome: JobOutcome = await self._runner.run_job(ctx)
        request = ctx.human_request
        if request is not None and request.get("action") == ON_HUMAN_REQUEST_TERMINATE:
            # 人工请求收尾（terminate）：turn 终态 = completed +
            # stop_reason=human_request（无错误码），回复 = 问题原文。
            # 简单 turn 没有模板，缺省就是 terminate。
            await self._finalize(
                ctx,
                status="completed",
                stop_reason=HUMAN_REQUEST_STOP_REASON,
                response_text=await self._engine.human_request_reply(
                    ctx.turn_id, ctx.job_id, request
                ),
            )
            return
        await self._finalize(
            ctx,
            status=outcome.status,
            error_code=outcome.error_code,
            error_message=outcome.error_message,
            exit_code=outcome.exit_code,
        )

    async def _publish_turn_frame(self, ctx: ActiveTurn) -> None:
        """turn 帧广播（§8.4：创建 / 运行 / 终态每次变更推全量快照）。"""
        row = await self._store.get_turn(ctx.turn_id)
        if row is not None:
            self._bus.publish(
                session_id=ctx.session_id,
                turn_id=ctx.turn_id,
                frame={"frame": "turn", "turn_id": ctx.turn_id, "turn": turn_to_api(row)},
            )

    async def _finalize(
        self,
        ctx: ActiveTurn,
        *,
        status: str,
        error_code: str | None = None,
        error_message: str | None = None,
        exit_code: int | None = None,
        stop_reason: str | None = None,
        response_text: str | None = None,
    ) -> None:
        """终态落库 + 释放活跃映射 / 令牌 + 总线广播（唯一释放出口）。

        stop_reason：人工请求收尾时写 human_request（podium 的判定值，与
        agent 自己上报的 stop_reason 是两个来源）。
        response_text：显式给定回复时用它（人工请求收尾：问题原文）；不给则
        按既有规则取该 turn 最终 assistant 消息。
        """
        fields: dict[str, Any] = {"status": status, "finished_at": now_ts()}
        if exit_code is not None:
            fields["exit_code"] = exit_code
        if error_code is not None:
            fields["error_code"] = error_code
        if error_message is not None:
            fields["error_message"] = error_message
        if stop_reason:
            fields["stop_reason"] = stop_reason
        if response_text is not None:
            fields["response_text"] = response_text
        elif status == "completed" and ctx.job_id is not None:
            # C6 收敛（§4.11.4）：simple turn 的 final_response 缺省自动对齐
            # ——回复 = 该 turn 最终 assistant 消息全文（失败 / 中断终态为空）
            messages = await self._store.list_job_messages(
                ctx.turn_id, ctx.job_id, role="assistant"
            )
            if messages:
                fields["response_text"] = messages[-1]["content_text"]
        await self._store.update_turn(ctx.turn_id, **fields)
        # 「最近任务活动时间」口径的第二个刷新点：turn 终态写入
        await self._store.touch_session_activity(ctx.session_id, fields["finished_at"])

        contexts = self._active.get(ctx.session_id)
        if contexts is not None:
            contexts.discard(ctx)
            if not contexts:
                self._active.pop(ctx.session_id, None)
        self._tokens.pop(ctx.token, None)
        # D13：session 无在途 turn 后清理锁字典条目（防无限增长）
        self._cleanup_lock_if_idle(ctx.session_id)

        # turn 帧：终态（对账后全量快照）
        await self._publish_turn_frame(ctx)

        # 排队队列的终态钩子（设计 §4.4）：终态落库、映射释放、终态帧广播
        # 之后排空一次——队列非空则队首（或抢占优先项）自动开始执行
        await self.queue_manager.drain_queue(ctx.session_id)

    # ---- 生命周期 ----

    async def recover_on_startup(self) -> int:
        """启动恢复（D14）：全部非终态 turn 与非终态 job 置 incomplete。

        必须在起监听之前调用。
        """
        count = await self._store.mark_nonterminal_incomplete("server_restarted", now_ts())
        job_count = await self._store.mark_nonterminal_jobs_incomplete("server_restarted", now_ts())
        if count or job_count:
            logger.warning(
                "启动恢复：%s 个非终态 turn、%s 个非终态 job 置 incomplete（server_restarted）",
                count,
                job_count,
            )
        return count

    async def shutdown_gracefully(self, timeout: float = SHUTDOWN_GRACE_SECONDS) -> None:
        """关停（§6.7）：对在途 baton 发 SIGTERM，最多等 timeout 秒收尸，超时硬杀。

        进程退出后还要等对账任务跑完（finalize 落库必须在关库之前完成）；
        编排 turn 等其引擎任务收尾（含当前 job 的对账与 turn 终态落库）。
        """
        active = [ctx for contexts in self._active.values() for ctx in contexts]
        if not active:
            return
        procs = [
            ctx.process
            for ctx in active
            if ctx.process is not None and ctx.process.returncode is None
        ]
        for proc in procs:
            proc.terminate()
        # 人工等待（C5）：等待器不会自行唤醒——关停时以 None 唤醒全部编排
        # turn 的等待器，引擎按各自路径收口（等待 job 落 cancelled / 已提交
        # 则按提交结果继续），保证下面的收尾等待有界
        for ctx in active:
            if ctx.orchestration is not None:
                self._engine.abandon_human_waiters(ctx.turn_id)
        try:
            async with asyncio.timeout(timeout):
                await asyncio.gather(*(proc.wait() for proc in procs))
        except TimeoutError:
            logger.warning("关停超时（%.0fs），对残余 baton 硬杀", timeout)
            for proc in procs:
                if proc.returncode is None:
                    proc.kill()
        # 对账任务收尾（kill 后 proc.wait 立即返回，任务会很快跑完）
        tasks = [ctx.task for ctx in active if ctx.task is not None and not ctx.task.done()]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    # ---- 查询 ----

    def active_turn(self, session_id: str) -> ActiveTurn | None:
        """会话的在途上下文（无则 None；多在途时任取其一——占位上下文或
        某个分支上下文，仅供"会话是否在途"类判定）。"""
        contexts = self._active.get(session_id)
        return next(iter(contexts)) if contexts else None

    def active_contexts(self, session_id: str) -> list[ActiveTurn]:
        """会话的全部在途上下文（T3 多在途）。"""
        return list(self._active.get(session_id) or ())

    @property
    def active_count(self) -> int:
        """在途上下文总数（跨会话累计）。"""
        return sum(len(contexts) for contexts in self._active.values())

    @staticmethod
    def nonterminal_statuses() -> tuple[str, ...]:
        return NONTERMINAL_STATUSES
