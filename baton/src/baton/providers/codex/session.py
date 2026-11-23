"""codex 模式的 Provider 与 AgentSession 实现（app-server 私有方言）。

一次 open_session 的完整序列：
spawn（三层解析出的 codex 路径 + `app-server`）→ initialize 握手（clientInfo，
应答带 userAgent / codexHome，随后主动推 account/updated 等通知）→ initialized
通知 → binding 为空走 thread/start（approvalPolicy=never + sandbox=
danger-full-access）、命中 binding 走 thread/resume（threadId 方式）。

prompt() 与 ACP 的最大结构差异：turn/start 的应答只是受理确认（result.turn
带 turn id），turn 终态完全靠事件流的 turn/completed 通知判（zcode「应答只有
accepted、终态看事件」同构）。事件经 providers/codex/events.py 翻译成 ACP
形态 update 字典后，交给既有 acp/normalizer 归一化——消息分段、工具行为判定、
targets 绝对化零重复实现。

model / effort（--model / --thought-level）都是 turn/start 的 turn 级参数且
持久生效；model 下发前把目录 id（provider_id/model_id 形态）还原成 codex
原生裸名（_native_model_id，codex 只认裸名）；被拒时走降级梯子
（原样 → 去 effort → 去 model → 去 sandboxPolicy），降级原因记入
model_apply_error / thought_level_apply_error / sandbox_apply_error
（既有语义：error 事件上报，turn 不阻断；全部候选被拒时以 send 被拒的
既有路径收尾）。

审批策略：approvalPolicy=never（与 kimi default_mode=yolo、cursor -f、zcode
默认 yolo 同一原则——编排场景无人值守优先）；沙箱 thread/start 固定
danger-full-access（Issue #187：受限沙箱下 Chrome 子进程继承 seatbelt 档案
启动即死、swift test 嵌套沙箱被拒，与 kimi / zcode / cursor 的无沙箱形态对齐），
turn/start 再带同值 sandboxPolicy 覆盖旧 binding 恢复的线程（详见
_turn_start_params）；命令 / 文件修改 / 权限三类授权
反向请求在 never 下不触发，链路仍按协议实现（策略变化时自然生效）。
提问类反向请求（item/tool/requestUserInput）在 never 下照常出现，挂起上报等
server 决定；载荷的 itemId 用作 tool_call_id（未决去重的标识键），item 到达
终态而提问仍挂起时关闭全部挂起提问并上报 human_request_closed——codex 的
requestUserInput 带 autoResolutionMs（已 deprecated、改由 isBlocking 承载），
存在 agent 自动作答的历史行为，防护沿 zcode AskUserQuestion 的既定方案。
spawn 时恒定注入 -c 进程级 feature 覆盖强制阻塞式提问（Issue #193，见
_FORCE_BLOCKING_QUESTION_ARGS）。

失败路径：agent 崩溃 / 协议错误 → error 事件 + 合成 turn_finished(error)，
server 的 turn 状态机不悬空；turn/start 被拒（RpcError）同样走 error 收尾。
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import replace

from baton.catalog import (
    ProviderEntry,
    StartupCheckError,
    fidelity_of,
    provider_binary_error,
    resolve_provider_binary,
)
from baton.events import (
    EVENT_ERROR,
    EVENT_HUMAN_REQUEST,
    EVENT_HUMAN_REQUEST_CLOSED,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    BatonEvent,
    make_event,
)
from baton.providers.acp.normalizer import Normalizer
from baton.providers.acp.rpc import RpcConnection, RpcError
from baton.providers.acp.session import new_baton_instance
from baton.providers.acp.transport import AgentTransport
from baton.providers.base import Binding, TurnContext
from baton.providers.codex.events import CodexEventTranslator, TurnOutcome
from baton.providers.codex.patch import CodexPatch
from baton.providers.human_request import (
    DECISION_CLOSED,
    DECLINE_TEXT,
    HumanRequest,
    HumanRequestDecision,
    HumanRequestGate,
    HumanRequestTerminated,
    decline_answer_decision,
    decline_codex_permission,
    decline_codex_user_input,
    normalize_codex_async_questions,
    normalize_codex_permission,
    normalize_codex_user_input,
    translate_codex_permission_answer,
    translate_codex_user_input_answer,
)
from baton.providers.no_response import (
    NoResponsePolicy,
    NoResponseTimeout,
    NoResponseWatch,
)
from baton.usage import (
    TOKEN_KEYS,
    USAGE_ERROR_MISSING,
    USAGE_STATUS_COMPLETE,
    USAGE_STATUS_PARTIAL,
    USAGE_STATUS_UNAVAILABLE,
    build_usage_v2,
    with_usage_metadata,
)

logger = logging.getLogger("baton.codex.session")

# prompt 摘要截断长度（turn_started 的 prompt_summary）
_SUMMARY_MAX = 50

# 强制阻塞式提问的 spawn 覆盖（Issue #193）：codex 的提问有两套机制——阻塞式
# request_user_input（原生只在 Plan 模式可用，走 item/tool/requestUserInput
# 反向请求，本 provider 已实现整条链路）与执行模式默认注入的异步工具
# request_user_input_async（立即返回 accepted、不产生任何 item 或反向请求，
# 编排链路完全感知不到，提问在 codex 自有界面上凭空消失）。feature 开关
# default_mode_request_user_input 把阻塞式工具带进默认执行模式；-c 是进程级
# 覆盖，不写用户 config.toml，旧版本遇到不认识的 feature 键静默忽略
# （0.169.0-alpha.11.1 真机验证，不拒启），因此无须版本判定、恒定传参。
# 注意打开后两套工具并存，模型仍可能自选异步工具——异步形态的归一上报
# （rawResponseItem 通知翻译）另立 issue 跟踪，不在本次范围。
_FORCE_BLOCKING_QUESTION_ARGS: tuple[str, ...] = (
    "-c",
    "features.default_mode_request_user_input=true",
)

# initialize 应答的 userAgent 里 CLI 版本的形态（真机实测：
# "baton-probe/0.167.0-alpha.4.1 (Mac OS 26.6.2; arm64) …"）
_USER_AGENT_VERSION = re.compile(r"/(\d+\.\d+\.\d+\S*)")

# 建立阶段的「会话恢复」步骤名（Issue #289）：current_phase 在 thread/resume
# 发出前置为此值；建立时限超时（等不来 session_started）时 run 主流程把它
# 连同失败原因打进 stdout（"… (phase: session/resume)"）。podium 判定「恢复
# 已存会话失败 → 一次新建会话备用尝试」按此确认恢复请求确实发起过——绑定
# 查询失败时 baton 会按新会话走，仅有绑定存在证明不了这一点。podium 导入
# 本常量做匹配，两侧不会各自硬编码后失配。
SESSION_RESUME_PHASE = "session/resume"
RESUME_PHASE_STDOUT_MARKER = f"phase: {SESSION_RESUME_PHASE}"


def _native_model_id(model: str) -> str:
    """metadata 目录 id（provider_id/model_id 形态）→ codex 原生裸名。

    codex 的模型条目没有 provider 维度，目录里的 `openai/` 前缀是采集层按
    ModelEntry 契约拼的固定值（metadata/codex_rpc.py），codex 自身只认裸名
    ——带前缀下发 turn/start 会被拒（modelNotFound，GitLab Issue #179）。
    取最后一个 `/` 之后的段（zcode 同款拆法）；无 `/` 的裸名原样放行（codex
    原生形态，直接传也合法）。
    """
    _, sep, model_id = model.rpartition("/")
    return model_id if sep else model


class CodexAgentInfo:
    """codex 的能力摘要：名称来自目录事实，版本从 initialize 的 userAgent 提取。"""

    agent_name = "codex"

    def __init__(self, agent_version: str | None = None) -> None:
        self.agent_version = agent_version

    def capability_summary(self) -> str:
        """probe / session_started 用的人类可读能力摘要。"""
        return "stream events, resume(threadId), model, effort, tokenUsage, human requests"


class CodexProvider:
    """codex 模式 provider：每 turn 一个 app-server 子进程（决策 6）。"""

    def __init__(
        self,
        entry: ProviderEntry,
        *,
        no_response: NoResponsePolicy | None = None,
    ) -> None:
        self._entry = entry
        self.name = entry.name
        self.mode = entry.mode
        # 无响应双计时（Issue #278）：server spawn 时下发，未传 = 关闭
        self._no_response = no_response

    async def start(self) -> None:
        """启动自检：三层解析可执行文件。不 spawn 进程。

        校验通过后把 command 换成解析出的绝对路径——PATH 里没有该命令时
        照样能拉起 agent（设计决定 D-7 的三层解析，与 exec / cursor 同款）。
        """
        resolution = resolve_provider_binary(self._entry)
        if not resolution.path:
            raise StartupCheckError(provider_binary_error(self._entry, resolution))
        self._entry = replace(self._entry, command=resolution.path)

    async def open_session(
        self,
        workdir: str,
        binding: Binding | None,
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        *,
        human_request_wait: bool = True,
    ) -> CodexSession:
        """spawn → initialize → thread/start / resume。

        --agent：codex 没有 mode / agent 词表（执行形态由 approvalPolicy 与
        sandbox 决定，会话层固定无人值守组合），显式传值即启动自检失败
        （退出码 2，对齐评审决策 11 的未知值语义）。
        human_request_wait 为 False 时表示没有 server 可询问（probe 调试模式）：
        人工请求照样上报，但不挂起等待，直接以终止语义应答。
        """
        if agent:
            raise StartupCheckError(
                'agent is not supported here: provider "codex" has no agent selection '
                "(its execution shape is fixed by the unattended preset); clear the "
                "step's agent field or use a provider that supports agents"
            )
        command = self._entry.command
        transport = AgentTransport(
            command=command,
            # -c 覆盖必须排在子命令之前（codex 全局选项），catalog 的
            # app-server 恒在 entry.args 首位，前置拼接即正确
            args=[*_FORCE_BLOCKING_QUESTION_ARGS, *self._entry.args],
            cwd=workdir,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
            on_overlong=lambda limit: rpc.handle_overlong_line(limit),
        )
        rpc = RpcConnection(
            transport=transport,
            notification_handler=lambda method, params: _on_notification(rpc, method, params),
            # 反向请求：三类授权与提问挂起上报，等 server 的决定命令；
            # 其余方法回方法不存在（agent 走失败路径，不悬挂）
            server_request_handler=lambda method, params: _serve_codex_request(rpc, method, params),
        )
        await rpc.start()
        session = CodexSession(
            entry=self._entry,
            rpc=rpc,
            workdir=workdir,
            thought_level=thought_level,
            model=model,
            human_request_wait=human_request_wait,
            no_response=self._no_response,
        )
        try:
            await session._establish(binding)  # noqa: SLF001 - 同模块内构建
        except BaseException:
            await session.close()  # 建会话失败不留 agent 孤儿进程
            raise
        return session

    async def stop(self) -> None:
        """provider 级资源回收：无。"""


def _on_notification(rpc: RpcConnection, method: str, params: dict) -> None:
    """通知分发：全部进会话队列（翻译在 prompt 循环里做）；会话未建立时记尾巴。"""
    session: CodexSession | None = getattr(rpc, "_baton_session", None)
    if session is not None:
        session.feed_notification(method, params)
    else:
        rpc.transport.stderr_tail.append(f"[baton:notification] {method}")


def _serve_codex_request(rpc: RpcConnection, method: str, params: dict):
    """codex 反向请求的应答入口：交给会话处理。

    会话在位时走会话的规则（人工请求挂起上报，其余回方法不存在）；会话还没
    建好时直接回方法不存在（建会话阶段不会有合法的人工请求）。
    """
    session = getattr(rpc, "_baton_session", None)
    if session is None:
        raise LookupError(method)
    return session.handle_server_request(method, params)


class CodexSession:
    """一次 codex 会话：执行 turn、产出归一化事件流。"""

    def __init__(
        self,
        entry: ProviderEntry,
        rpc: RpcConnection,
        workdir: str,
        thought_level: str | None = None,
        model: str | None = None,
        *,
        human_request_wait: bool = True,
        no_response: NoResponsePolicy | None = None,
    ) -> None:
        self._entry = entry
        self._rpc = rpc
        self._workdir = workdir
        # turn 级参数：prompt() 时随 turn/start 下发（turn 级覆盖且持久生效）
        self._thought_level = thought_level
        self._model = model
        # 建立阶段追踪（Issue #289）：initialize / session/start / session/resume
        # 按当前等待中的步骤置值，establish 完成后清回 None。建立时限超时（等
        # 不来 session_started）时 run 主流程把该值打进 stdout 失败行——podium
        # 靠它确认「恢复已存会话」确实发起过，而不是别的阶段卡住
        self.current_phase: str | None = None
        self._queue: asyncio.Queue = asyncio.Queue()
        self._closed = False
        self._baton_instance = new_baton_instance()
        self.agent_session_id = ""
        self.resumed = "new"
        # 无响应双计时（Issue #278）：spawn 未传时为 None = 关闭，行为不变。
        # 当前轮的 watch 挂在 _no_response_watch 上，人工请求决定送达时据此续表
        self._no_response = no_response
        self._no_response_watch: NoResponseWatch | None = None
        # thread/start 应答里的会话初始 model / 档位（能力摘要与排障用）
        self._thread_info: dict = {}
        # 本 turn 的 codex turn id（turn/start 应答产生；取消时 turn/interrupt 用）
        self._codex_turn_id: str | None = None
        # 人工请求（授权与提问合一）：挂起上报，等 server 的决定命令
        self._human_gate = HumanRequestGate(waiting=human_request_wait)
        # 本轮是否在执行：不在执行时收到人工请求不挂起（agent 已经收尾了）
        self._turn_active = False
        # 异步提问挂起态（Issue #194）：当前轮已打断、正在等 server 的决定
        # 命令。cancel() 凭它走取消分支（无轮可打断，置位 _hold_cancel 让
        # prompt 的等待循环醒来、按 cancelled 语义收尾）
        self._holding_async = False
        self._hold_cancel = asyncio.Event()
        # 档位 / 模型 / 沙箱降级原因（设计 D4 / Issue #21 语义；沙箱见 #187）
        self.thought_level_apply_error: str | None = None
        self.model_apply_error: str | None = None
        self.sandbox_apply_error: str | None = None
        self._agent_info = CodexAgentInfo()
        rpc._baton_session = self  # noqa: SLF001 - 通知回路的反向接线

    # ---- 通知入口（rpc 回调） ----

    def feed_notification(self, method: str, params: dict) -> None:
        """通知进队；prompt 循环里逐条翻译。"""
        self._queue.put_nowait((method, params))

    # ---- 人工请求（反向请求） ----

    async def handle_server_request(self, method: str, params: dict) -> dict:
        """agent 反向请求：人工请求挂起上报等 server 决定；其余方法不存在。

        codex 的人工请求方法（协议 schema，0.167.0-alpha.4.1）：
        - item/tool/requestUserInput：提问类，questions[] 带 id / header /
          question / options；应答 {answers: {问题id: {answers: [文字数组]}}}；
        - item/commandExecution/requestApproval 与 item/fileChange/
          requestApproval：授权类，应答 {decision: 固定枚举}；
        - item/permissions/requestApproval：权限授权，应答是权限 profile 形态
          （GrantedPermissionProfile）——构造复杂且 approvalPolicy=never 首期
          不触发，按终止语义应答（agent 收到 -32001 走失败路径，不悬挂），
          如实记录在 providers.md codex 章节已知边界；
        - mcpServer/elicitation/request：MCP 提问经宿主转发的形态，同上按
          终止语义应答（首期不挂起）。
        """
        if method == "item/tool/requestUserInput":
            request = normalize_codex_user_input(params, self._human_gate.next_request_id())
            return await self._human_gate.await_decision(
                request,
                translate_codex_user_input_answer,
                decline_codex_user_input,
                turn_active=self._turn_active,
            )
        if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
            request = normalize_codex_permission(method, params, self._human_gate.next_request_id())
            return await self._human_gate.await_decision(
                request,
                translate_codex_permission_answer,
                decline_codex_permission,
                turn_active=self._turn_active,
            )
        # 其余方法（含 permissions / elicitation）：本环境不允许等待人工
        raise HumanRequestTerminated()

    def resolve_human_request(
        self,
        request_id: object,
        action: object,
        choice: object,
        text: object,
        answers: object = None,
    ) -> bool:
        """执行 server 下发的人工请求决定（human_request_resolve 命令）。

        返回 True 表示找到了对应的挂起请求；False 表示找不到（迟到的决定，
        幂等回绝）。
        """
        resolved = self._human_gate.resolve(request_id, action, choice, text, answers)
        if resolved and self._no_response_watch is not None:
            # 决定送达即恢复计时（挂起期间 watch 已暂停，这里把决定当活动续表）
            self._no_response_watch.note_activity()
        return resolved

    # ---- 会话建立 ----

    async def _establish(self, binding: Binding | None) -> None:
        """initialize → initialized → thread/start（无 binding）/ thread/resume。"""
        # 步骤级 INFO（Issue #229 观察项）：codex 活着但不应答时，文件日志
        # 能直接看出卡在哪个请求上（这三个请求本身无超时，靠外层护栏收场）。
        # current_phase 随每步更新：建立时限超时打进 stdout 失败行（Issue #289）
        self.current_phase = "initialize"
        logger.info("establish: sending initialize")
        result = await self._rpc.request(
            "initialize",
            {
                "clientInfo": {
                    "name": "baton",
                    "title": "baton",
                    "version": self._baton_version(),
                }
            },
        )
        await self._rpc.notify("initialized", {})
        # 能力摘要的版本：userAgent 形如 "baton/0.167.0-alpha.4.1 (Mac OS …)"
        # （前缀是 clientInfo.name），从中抽出 codex CLI 自身版本
        user_agent = str(result.get("userAgent") or "")
        match = _USER_AGENT_VERSION.search(user_agent)
        self._agent_info = CodexAgentInfo(match.group(1) if match else None)
        logger.info(
            "establish: initialize done (codex version: %s)", self._agent_info.agent_version
        )

        thread_result: dict = {}
        if binding is None or not binding.agent_session_id:
            self.current_phase = "session/start"
            logger.info("establish: sending thread/start (new conversation)")
            thread_result = await self._rpc.request(
                "thread/start",
                {
                    "cwd": self._workdir,
                    "approvalPolicy": "never",
                    "sandbox": "danger-full-access",
                },
            )
            self.resumed = "new"
        else:
            self.agent_session_id = binding.agent_session_id
            self.current_phase = SESSION_RESUME_PHASE
            logger.info("establish: sending thread/resume (threadId=%s)", binding.agent_session_id)
            thread_result = await self._rpc.request(
                "thread/resume", {"threadId": binding.agent_session_id}
            )
            self.resumed = "resume"
        # 建立完成：清掉阶段标记（此后的失败与会话建立无关）
        self.current_phase = None
        logger.info("establish: thread ready (id=%s)", self.agent_session_id)
        thread = thread_result.get("thread") if isinstance(thread_result, dict) else None
        if isinstance(thread, dict):
            self.agent_session_id = str(thread.get("id") or self.agent_session_id)
            self._thread_info = {
                key: thread.get(key)
                for key in ("model", "modelProvider", "reasoningEffort")
                if thread.get(key) is not None
            }
        if not self.agent_session_id:
            raise ConnectionError(
                "codex session setup failed: the thread/start response has no thread id"
            )

    def _baton_version(self) -> str:
        """baton 自身版本（initialize 的 clientInfo）。"""
        from baton import __version__

        return __version__

    # ---- 属性 ----

    @property
    def fidelity(self) -> str:
        """保真度静态标定：catalog missing 非空即 partial（标定逻辑归 catalog）。"""
        return fidelity_of(self._entry)

    @property
    def agent_info(self) -> CodexAgentInfo:
        return self._agent_info

    @property
    def baton_instance(self) -> str:
        return self._baton_instance

    def capability_line(self) -> str:
        """会话初始 model / 档位的排障摘要（probe 输出用，无值时空串）。"""
        parts = [f"{key}={value}" for key, value in self._thread_info.items()]
        return ", ".join(parts)

    # ---- turn 执行 ----

    async def prompt(self, turn: TurnContext, blocks: list[dict]):
        """执行一个 turn，产出归一化事件流。

        事件顺序：turn_started → message_chunk / tool_call / usage… → turn_finished。
        终态判据是事件流的 turn/completed（turn/start 应答只是受理确认）；
        agent 崩溃或 turn/start 被拒时：error + 合成 turn_finished(error)。

        异步提问的接续（Issue #194，协议 §7.1.7 的 codex 版）：模型调用
        request_user_input_async 时 codex 不发反向请求（提问只是 item 流里
        一个 delivery=async 的 agentMessage）。检测到后打断当前轮（或沿用
        自然收尾的轮边界），把窗口内收集到的全部提问合成一次 human_request
        上报并挂起等 server 决定；决定到达后以 role=user 接续原文上报、
        同线程 turn/start 续发，最终只上报一个 turn_finished（stop_reason
        取末轮、usage 各轮合并、duration 贯穿计算）。轮边界不上报，上层
        （podium）只见一个 turn。
        """
        normalizer = Normalizer(
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
            workdir=self._workdir,
            # 子代理归属（subAgentActivity / collabAgentToolCall → _meta）
            # 经补丁翻译，与 zcode 的私有信号同一条通道
            patch=CodexPatch(),
        )
        self._human_gate.bind_session(turn.session_id)
        content, dropped = _input_from_blocks(blocks)
        for block_type in dropped:
            self._rpc.transport.stderr_tail.append(
                f"[baton:dropped-block] codex does not support {block_type} blocks yet; skipped"
            )
        # 技能分词翻译在 app 层完成（translate_prompt_blocks）；codex 的会话内
        # 技能调用语法未确认，TRANSLATIONS 未登记 → 原样透传
        yield make_event(
            EVENT_TURN_STARTED,
            {
                "prompt_summary": content[:_SUMMARY_MAX],
                "block_count": len(blocks),
            },
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )

        translator = CodexEventTranslator(
            thread_id=self.agent_session_id,
            resumed=self.resumed == "resume",
        )
        started = time.monotonic()
        stop_reason: str | None = None
        failure: Exception | None = None
        merged_usage: dict | None = None
        self._turn_active = True
        try:
            while True:
                round_outcome: dict = {}
                async for event in self._run_round(
                    translator, normalizer, turn, content, round_outcome
                ):
                    yield event
                merged_usage = _merge_round_usage(merged_usage, round_outcome.get("usage"))
                failure = round_outcome.get("failure")
                if failure is not None:
                    break
                async_items = round_outcome.get("async_questions") or []
                if not async_items:
                    stop_reason = round_outcome.get("stop_reason")
                    failed_message = round_outcome.get("failed_message")
                    if failed_message:
                        yield self._error_event(
                            turn,
                            code="agent_turn_failed",
                            message=failed_message,
                            recoverable=False,
                        )
                    break
                # —— 异步提问：轮边界已到（_run_round 内已打断或自然收尾），
                # 合成一次 human_request 上报并挂起等 server 的决定命令
                request = normalize_codex_async_questions(
                    async_items, self._human_gate.next_request_id()
                )
                self._holding_async = True
                self._hold_cancel.clear()
                future = self._human_gate.register(request)
                # register 排队的那条通知立刻取回变成事件（挂起在事件之后）
                notice = self._human_gate.take_notice()
                if notice is not None:
                    yield self._human_request_event(notice, turn)
                decision: HumanRequestDecision | None = None
                cancelled = False
                try:
                    wait_task = asyncio.ensure_future(future)
                    while True:
                        done, _ = await asyncio.wait({wait_task}, timeout=0.2)
                        if done:
                            decision = wait_task.result()
                            break
                        if self._hold_cancel.is_set():
                            # 用户取消（cancel() 的挂起分支）：接续文本作废，
                            # 按 cancelled 语义收尾（Issue #120 的取消语义）
                            wait_task.cancel()
                            cancelled = True
                            break
                        if self._rpc.closed:
                            # 连接断开（进程退出 / cancel 的关连接路径）：
                            # 决定永远不会来，按连接丢失收尾
                            wait_task.cancel()
                            failure = ConnectionError(
                                "the connection dropped while waiting for the human decision"
                            )
                            break
                finally:
                    self._human_gate.unregister(request.request_id)
                    self._holding_async = False
                if failure is not None or cancelled:
                    if cancelled:
                        stop_reason = "cancelled"
                    break
                if decision is None or decision.action in ("terminate", DECISION_CLOSED):
                    # terminate：本环境不允许等待人工——轮已被我们打断、没有
                    # 反向请求可回 -32001，按取消语义收尾；closed：等待期被
                    # 整体释放（进程收尾路径），同路
                    stop_reason = "cancelled"
                    break
                if decision.action == "decline":
                    # 用户拒绝做选择（Issue #102）：合成 DECLINE_TEXT 文本应答
                    decision = decline_answer_decision(request)
                if decision.action != "answer":
                    # 未知动作（resolve 层不产生）：防御性按取消收尾
                    stop_reason = "cancelled"
                    break
                text = _continuation_text(request, decision)
                # 末轮消息闭合（下一 chunk 开新消息），接续原文走 role=user
                # 的消息 chunk 通道（human_input 标记，server 标 origin=human）
                normalizer.end_turn()
                for event in normalizer.synthetic_user_chunk(text, turn):
                    yield event
                content = text
        finally:
            self._turn_active = False
            # 本轮结束：挂起中的人工请求不再等人工（agent 自行收尾或连接已断）
            self._human_gate.release_all()

        duration_ms = int((time.monotonic() - started) * 1000)
        normalizer.end_turn()

        if failure is not None:
            recoverable = isinstance(failure, ConnectionError)
            # 无响应超时是独立错误码（Issue #278）：诊断时能与普通 agent 错误
            # 区分开（message 写明是首 token 还是事件间隔超时）
            if isinstance(failure, NoResponseTimeout):
                code = "agent_no_response"
            elif recoverable:
                code = "agent_connection_lost"
            else:
                code = "agent_error"
            yield self._error_event(
                turn,
                code=code,
                message=str(failure),
                recoverable=recoverable,
            )
            stop_reason = "error"

        if merged_usage is None:
            merged_usage = build_usage_v2(
                None,
                status=USAGE_STATUS_UNAVAILABLE,
                error=USAGE_ERROR_MISSING,
            )
        data = {
            "stop_reason": stop_reason or "error",
            "usage": with_usage_metadata(merged_usage, normalizer.last_usage_update()),
            "duration_ms": duration_ms,
            "open_tool_calls": normalizer.open_tool_calls(),
        }
        yield make_event(
            EVENT_TURN_FINISHED,
            data,
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )

    async def _run_round(
        self,
        translator: CodexEventTranslator,
        normalizer: Normalizer,
        turn: TurnContext,
        content: str,
        outcome: dict,
    ):
        """单个 codex 轮：turn/start（带降级梯子）→ 帧循环直到轮终态。

        结果写进 outcome（异步生成器无法返回值）：
        - "stop_reason" / "usage" / "failed_message"：轮终态（turn/completed）
          的归档——异步提问的打断轮只当轮边界用，调用方优先看
          "async_questions"；
        - "failure"：turn/start 被拒（全部降级候选耗尽）或连接丢失；
        - "async_questions"：轮内检测到的异步提问原始载荷（检测即打断：
          真机实测 interrupt 约 0.1 秒内让轮以 interrupted 收尾，窗口内后续
          异步提问继续收集、合并一次上报）。
        """
        failure: Exception | None = None
        terminal: TurnOutcome | None = None
        async_items: list[dict] = []
        interrupt_sent = False
        self._codex_turn_id = None
        # 无响应双计时（Issue #278）：每个 codex 轮一个 watch（异步提问的接续
        # 轮各拿各的首 token 窗口）；挂到 self 上，人工请求决定送达时据此续表。
        # turn/start 往返本身是快应答（生成事件走通知流），计时窗口覆盖其后的
        # 帧流；start 等待期间不计时（与旧行为一致）
        watch = NoResponseWatch(self._no_response)
        self._no_response_watch = watch
        # turn/start 带降级梯子（原样 → 去 effort → 去 model）：被拒时
        # 逐层去掉重试；全部候选被拒或连接丢失走 send 被拒的既有路径
        # （error + 合成 turn_finished），不向调用方传播异常
        params = await self._turn_start_params(content)
        try:
            result = await self._rpc.request("turn/start", params)
        except RpcError as exc:
            try:
                result, degraded = await self._retry_turn_start(params, exc)
                self._record_degradations(degraded)
            except RpcError as retry_error:
                failure = retry_error
                result = {}
        except ConnectionError as conn_error:
            # 进程在 turn/start 在途时崩溃：连接失败由 transport 读循环
            # 注入 future，这里转成 failure 走连接丢失收尾
            failure = conn_error
            result = {}
        turn_obj = result.get("turn") if isinstance(result, dict) else None
        turn_id = turn_obj.get("id") if isinstance(turn_obj, dict) else None
        self._codex_turn_id = turn_id if isinstance(turn_id, str) and turn_id else None

        while failure is None:
            # 无响应计时到点：按 error 收尾（上层 podium 走既有 error 判定切换
            # 下一个 provider 候选）
            expired = watch.expired()
            if expired is not None:
                failure = NoResponseTimeout(expired)
                break
            # 人工请求通知优先（挂起中的 agent 在等这个决定）；通知本身是活动，
            # 之后 agent 挂起等人工 → 暂停计时
            notice = self._human_gate.take_notice()
            if notice is not None:
                watch.note_activity()
                watch.suspend()
                yield self._human_request_event(notice, turn)
                continue
            # 单一取帧路径：队列有帧取帧（不等待），空则等一小会儿；
            # 取到的帧必须处理——丢弃会让事件流缺帧
            if self._queue.empty():
                # 退出判据：终态事件已到；或连接已断（进程死后终态永远
                # 不会来，必须按连接丢失收尾而不是空等）
                if terminal is not None:
                    break
                if self._rpc.closed:
                    failure = ConnectionError(
                        "the agent connection closed before the turn terminal event arrived"
                    )
                    break
                try:
                    frame = await asyncio.wait_for(self._queue.get(), timeout=0.05)
                except TimeoutError:
                    continue
            else:
                frame = self._queue.get_nowait()
            watch.note_activity()
            method, frame_params = frame
            translated = translator.handle(method, frame_params)
            for update in translated.updates:
                for event in normalizer.handle_update(update, turn):
                    yield event
            # 异步提问（Issue #194）：检测到即打断当前轮。已有挂起中的
            # 阻塞式提问时让位（打断会把等待中的反向请求一起埋掉），只记
            # 日志——阻塞式为主路径，该组合属极端场景
            if translated.async_questions:
                if self._human_gate.pending_questions():
                    logger.warning(
                        "an async question item arrived while a blocking question is "
                        "already pending; ignoring it (item=%s)",
                        translated.async_questions[0].get("item_id"),
                    )
                else:
                    async_items.extend(translated.async_questions)
                    if terminal is None and not interrupt_sent:
                        interrupt_sent = True
                        await self._interrupt_round()
            # 提问被 agent 自行结束的防护（requestUserInput 带历史性的
            # autoResolutionMs 自动作答参数，isBlocking 之外的行为待真机
            # 复核）：item 到达终态而提问仍挂起 → 关闭全部挂起提问并上报
            # human_request_closed，server 撤掉等待态（协议 §7.1.5）
            if translated.completed_item_ids:
                closed_batch = self._close_self_resolved_questions(translated.completed_item_ids)
                if closed_batch:
                    yield self._human_request_closed_event(closed_batch[0], turn)
            if translated.turn is not None and translated.turn.done:
                terminal = translated.turn
        # 轮边界清队：打断在途时对端可能补发旧轮的迟到帧（如对已收尾轮的
        # interrupt 又回一帧 turn/completed）——下一轮 turn/start 之前队列里
        # 不会再有合法帧，清掉防止旧终态污染下一轮的退出判据
        while True:
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break
        outcome["stop_reason"] = terminal.stop_reason if terminal else None
        outcome["usage"] = terminal.usage if terminal else None
        outcome["failed_message"] = (
            terminal.error_message if terminal is not None and terminal.failed else None
        )
        outcome["failure"] = failure
        outcome["async_questions"] = async_items

    async def _interrupt_round(self) -> None:
        """异步提问路径的轮边界打断：turn/interrupt 当前轮。

        真机实测（0.169.0-alpha.11.1，Issue #194）：约 0.1 秒内以
        turn/completed(interrupted) 收尾，模型在途的 sleep 等待立即中止。
        被拒不重试——轮可能已自然收尾，帧循环按轮边界继续即可。
        """
        if not self._codex_turn_id:
            return
        try:
            await self._rpc.request(
                "turn/interrupt",
                {"threadId": self.agent_session_id, "turnId": self._codex_turn_id},
            )
        except (RpcError, ConnectionError):
            logger.warning(
                "the async-question turn/interrupt was not accepted (the turn may already be finished)"
            )

    async def _turn_start_params(self, content: str) -> dict:
        """turn/start 参数：input 文本块 + 显式 model / effort（有则带）+ 沙箱策略。

        沙箱策略（Issue #187）：danger-full-access——受限沙箱（#182 的
        workspace-write）实测把 Chrome、swift test、git worktree 全拦下：子进程
        继承 seatbelt 档案启动即死，加可写根救不了 Chrome（要写的位置遍布
        ~/Library）。编排场景无人值守 + 固定工作目录，与 kimi yolo / zcode
        yolo / cursor -f / opencode 的无沙箱形态对齐。thread/start 已固定
        同值，turn 级再带一次 sandboxPolicy {dangerFullAccess}：把旧版本
        binding 恢复的线程（thread/resume 沿用建线程时的沙箱）也抬到全放
        开；旧版 codex 拒该字段时降级梯子去掉重试（新线程不受影响）。
        """
        params: dict = {
            "threadId": self.agent_session_id,
            "input": [{"type": "text", "text": content}],
            "sandboxPolicy": {"type": "dangerFullAccess"},
        }
        if self._model:
            params["model"] = _native_model_id(self._model)
        if self._thought_level:
            params["effort"] = self._thought_level
        return params

    async def _retry_turn_start(
        self, failed_params: dict, first_error: RpcError
    ) -> tuple[dict, dict[str, Exception]]:
        """turn/start 降级梯子：原样被拒后去掉 effort、再去掉 model、最后去
        sandboxPolicy 重试（旧版 codex 不认该字段时回退 thread 级沙箱——新
        线程同为全放开不受影响，模型与档位优先保住）。

        返回（首个成功的应答, 降级记录 {键名: 拒绝异常}）；全部被拒时把最后
        一个异常抛回调用方（走 send 被拒的既有 error 收尾路径）。
        """
        degraded: dict[str, Exception] = {}
        last_error = first_error
        for key in ("effort", "model", "sandboxPolicy"):
            if key not in failed_params:
                continue
            params = {k: v for k, v in failed_params.items() if k != key}
            try:
                result = await self._rpc.request("turn/start", params)
            except RpcError as exc:
                last_error = exc
                continue
            degraded[key] = last_error
            return result, degraded
        raise last_error

    def _record_degradations(self, degraded: dict[str, Exception]) -> None:
        """梯子降级原因的结构化记录（app 层以 error 事件上报，turn 不阻断）。"""
        if "effort" in degraded:
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: the level {self._thought_level} was not "
                f"accepted ({degraded['effort']}) (not applied)"
            )
        if "model" in degraded:
            self.model_apply_error = (
                f"model_apply_failed: model {self._model} was rejected ({degraded['model']})"
            )
        if "sandboxPolicy" in degraded:
            self.sandbox_apply_error = (
                "sandbox_apply_failed: the sandbox policy (danger-full-access) was "
                f"rejected ({degraded['sandboxPolicy']}) (not applied for this turn - "
                "falling back to the sandbox set when the thread was created; new "
                "threads are equally unrestricted)"
            )

    async def cancel(self) -> None:
        """取消在途 turn：turn/interrupt（后端应以 interrupted 收尾本 turn）。

        codex 的 interrupt 需要 turnId：取 turn/start 应答里的值；还没拿到
        （启动极早期取消）时降级为关闭连接（进程随连接退出，turn 由连接
        丢失路径收尾）。

        异步提问挂起期间（Issue #194）：当前轮早已以 interrupted 收尾，无轮
        可打断——置位取消标记让 prompt 的等待循环醒来，按 cancelled 语义
        收尾（接续文本作废）。
        """
        if self._closed:
            return
        if self._holding_async:
            self._hold_cancel.set()
            return
        if not self._codex_turn_id:
            await self.close()
            return
        try:
            await self._rpc.request(
                "turn/interrupt",
                {"threadId": self.agent_session_id, "turnId": self._codex_turn_id},
            )
        except (RpcError, ConnectionError):
            # interrupt 被拒（turn 已收尾等）：不重试不悬挂，按连接关闭收尾
            await self.close()

    def kill_child(self) -> None:
        """同步立即终止 agent 子进程（父死路径专用，无优雅窗口）。"""
        self._rpc.transport.kill_child()

    async def close(self) -> None:
        """结束会话并终止 agent 子进程（每 turn 一进程，进程随 turn 退出）。"""
        if self._closed:
            return
        self._closed = True
        await self._rpc.close()

    # ---- 内部 ----

    def _human_request_event(self, request: HumanRequest, turn: TurnContext) -> BatonEvent:
        """人工请求事件（协议文档 §4.2 的载荷形态）。

        codex 的提问载荷没有子代理信号（subAgentActivity 是事件方向的归属，
        请求方向无），subagent 如实保持 None，不做假归属。
        """
        return make_event(
            EVENT_HUMAN_REQUEST,
            request.to_payload(),
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
            subagent=request.subagent,
        )

    def _close_self_resolved_questions(self, completed_item_ids: list[str]) -> list[HumanRequest]:
        """提问被 agent 自行结束的识别：挂起中的提问 + 对应 item 到达终态。

        codex 的 requestUserInput 载荷带 itemId（归一时用作 tool_call_id），
        item 终态帧按 id 精确关联——比 zcode 的文本匹配更可靠。命中即关闭
        **全部**挂起提问（协议文档 §7.1.5 同款语义：同一批重发共用挂起，
        只关一条会让其余条目永久无响应）。正常应答路径的 item 收尾走到这里
        时挂起早已结束，安静返回空列表。
        """
        if not self._human_gate.waiting:
            return []
        pending_ids = set(completed_item_ids)
        for pending in self._human_gate.pending_questions():
            if pending.tool_call_id and pending.tool_call_id in pending_ids:
                return self._human_gate.close_all_self_resolved()
        return []

    def _human_request_closed_event(self, request: HumanRequest, turn: TurnContext) -> BatonEvent:
        """提问被 agent 自行结束的事件（协议文档 §5.2 的 human_request_closed）。"""
        return make_event(
            EVENT_HUMAN_REQUEST_CLOSED,
            {"request_id": request.request_id, "reason": "agent_self_resolved"},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
            subagent=request.subagent,
        )

    def _error_event(
        self, turn: TurnContext, code: str, message: str, recoverable: bool
    ) -> BatonEvent:
        return make_event(
            EVENT_ERROR,
            {"code": code, "message": message, "recoverable": recoverable},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )


# ---- 拒绝形态与输入块映射（decline_* 翻译在 human_request.py） ----


def _merge_round_usage(total: dict | None, add: dict | None) -> dict | None:
    """Merge native Codex rounds without summing schema or status fields."""

    if total is None:
        return dict(add) if add is not None else None
    if add is None:
        return dict(total)

    tokens: dict[str, int] = {}
    for key in TOKEN_KEYS:
        values = [usage.get(key) for usage in (total, add) if isinstance(usage.get(key), int)]
        if values:
            tokens[key] = sum(values)

    statuses = {total.get("usage_status"), add.get("usage_status")}
    error = total.get("usage_error") or add.get("usage_error") or USAGE_ERROR_MISSING
    if statuses == {USAGE_STATUS_COMPLETE}:
        return build_usage_v2(
            tokens,
            status=USAGE_STATUS_COMPLETE,
            error=None,
        )
    if tokens:
        return build_usage_v2(
            tokens,
            status=USAGE_STATUS_PARTIAL,
            error=str(error),
        )
    return build_usage_v2(
        None,
        status=USAGE_STATUS_UNAVAILABLE,
        error=str(error),
    )


def _continuation_text(request: HumanRequest, decision: HumanRequestDecision) -> str:
    """异步提问的决定 → 接续文本（发给 codex 的下一轮用户输入）。

    多问题（answers 与 questions 对上）逐问一行「标题：答案」（选项与
    自由输入按 QuestionAnswer.display 的既有拼法合并）；单问题沿用
    choice / text。codex 把它当普通用户消息，模型按上下文对回自己的提问
    （真机实测收到「用户回答：选 A」后回复「收到，选 A。」）。
    """
    if decision.answers and request.questions:
        lines = []
        for question, answer in zip(request.questions, decision.answers, strict=False):
            lines.append(f"{question.header}: {answer.display()}")
        if lines:
            return "\n".join(lines)
    if decision.choice and decision.text:
        return f"{decision.choice}\n{decision.text}"
    return decision.choice or decision.text or DECLINE_TEXT


def _input_from_blocks(blocks: list[dict]) -> tuple[str, list[str]]:
    """prompt 块 → 文本摘要与被丢弃块类型列表。

    text 块以空行拼接（turn/start 的 input 是单个 text 条目，见
    _turn_start_params）；这里返回的字符串只供 prompt_summary。其余块类型
    （image / resource_link 等）本阶段不支持（图片输入协议上存在——url /
    fileId 形态未真机验证，providers.md codex 章节已知边界），返回类型名
    列表供调用方记排障尾巴。
    """
    texts: list[str] = []
    dropped: list[str] = []
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text", ""))
            if text.strip():
                texts.append(text)
        else:
            dropped.append(str(block.get("type")) if isinstance(block, dict) else "non-dict block")
    return "\n\n".join(texts), dropped
