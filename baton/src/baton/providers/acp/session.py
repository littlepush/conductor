"""ACP 模式的 Provider 与 AgentSession 实现。

一次 open_session 的完整序列（设计文档 §3.2 / §2.3）：
spawn agent 子进程 → initialize（能力探测 + 补丁匹配）→ 按恢复策略建会话：
- new：session/new，成功后由调用方写回 binding；
- resume：session/resume（不 replay，首选）；
- load：session/load，replay 流就地吞掉不重报（server 库里已有全部历史）。

prompt() 产出归一化事件流：turn_started → 内容/工具/计划事件 → turn_finished；
agent 崩溃 / 协议错误时合成 error + turn_finished(stop_reason=error)，
保证 server 侧 turn 状态机不悬空（§2.7 保证 6）。
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import time
from dataclasses import replace
from urllib.parse import unquote, urlparse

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
    EVENT_NOTICE,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    BatonEvent,
    make_event,
)
from baton.providers import kimi_telemetry
from baton.providers.acp.handshake import (
    AgentInfo,
    choose_recovery,
    extract_agent_info,
    request_initialize,
)
from baton.providers.acp.normalizer import Normalizer
from baton.providers.acp.patches import AgentCompatibilityPatch, match_patch
from baton.providers.acp.rpc import RpcConnection, RpcError
from baton.providers.acp.transport import AgentTransport
from baton.providers.base import Binding, TurnContext, build_turn_usage
from baton.providers.human_request import (
    ACP_ELICITATION_CREATE,
    ACP_REQUEST_PERMISSION,
    KIND_QUESTION,
    AnswerTranslator,
    DeclineTranslator,
    HumanRequest,
    HumanRequestAnswerInvalid,
    HumanRequestGate,
    HumanRequestTerminated,
    acp_allow_once_outcome,
    acp_free_text_direct,
    acp_multi_answer_content,
    answers_followup_text,
    decline_acp_elicitation,
    decline_acp_permission,
    decline_answer_decision,
    is_acp_mode_switch_permission,
    is_free_text_decision,
    is_opencode_question_permission,
    normalize_acp_elicitation,
    normalize_acp_request,
    translate_acp_answer,
    translate_acp_elicitation_answer,
)
from baton.providers.no_response import (
    NoResponsePolicy,
    NoResponseTimeout,
    NoResponseWatch,
)

# prompt 摘要截断长度（turn_started 的 prompt_summary）
_SUMMARY_MAX = 50

# kimi 本地遥测的写入等待窗口（Issue #63 设计 D6）：turn 终态到达后先等
# 这一小段再读 wire.jsonl，给 agent 留出把最后一条 usage.record 写完的时间。
# 只影响声明了 usage_telemetry 的 provider 的 turn_finished 时延（当前仅 kimi）。
# 命名对齐 metadata 模块 COMMAND_NOTIFICATION_GRACE_SECONDS 的既有风格。
WIRE_FLUSH_GRACE_SECONDS = 0.25

_STOP_ERROR = "error"

_LOG = logging.getLogger(__name__)


class AcpProvider:
    """acp 模式 provider：每 turn 一个 agent 子进程（决策 6）。"""

    def __init__(
        self,
        entry: ProviderEntry,
        *,
        decline_mode_switch: bool = True,
        no_response: NoResponsePolicy | None = None,
    ) -> None:
        self._entry = entry
        self.name = entry.name
        self.mode = entry.mode
        # 模式切换审批自动拒绝（--decline-mode-switch，默认开启）：ExitPlanMode
        # 的授权请求在挂起前被直接拒绝，不上报人工请求（与 zcode 同一例外）
        self._decline_mode_switch = decline_mode_switch
        # 无响应双计时（Issue #278）：server spawn 时下发，未传 = 关闭
        self._no_response = no_response
        # 当前会话建立所处的阶段（initialize / session/load / agent_mode）：
        # 建立失败时 app 层据此写文件日志记录失败阶段，成功后清回 None
        self.current_phase: str | None = None

    async def start(self) -> None:
        """启动自检：安装校验（catalog 命中已在 resolve 保证）。不 spawn 进程。

        校验通过后把 command 换成解析出的绝对路径——PATH 里没有该命令时
        照样能拉起 agent（设计决定 D-7 的三层解析）。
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
    ) -> AcpSession:
        """spawn → initialize → 按恢复策略建会话。

        agent 非空时随后切换 mode；thought_level 非空时随后设置推理力度档位
        （失败降级不抛异常，原因记录在 session.thought_level_apply_error）；
        model 非空时随后指定模型（失败降级不抛异常，原因记录在
        session.model_apply_error）。
        agent 为空且条目声明 default_mode 时，按设计 D2 语义应用默认模式
        （new 失败抛 StartupCheckError；resume / load 失败降级记入
        session.default_mode_apply_error）。
        human_request_wait 为 False 时表示没有 server 可询问（probe 调试模式）：
        人工请求照样上报，但不挂起等待，直接以终止语义应答。
        """
        transport = AgentTransport(
            command=self._entry.command,
            args=list(self._entry.args),
            cwd=workdir,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
            on_overlong=lambda limit: rpc.handle_overlong_line(limit),
        )
        rpc = RpcConnection(
            transport=transport,
            notification_handler=lambda method, params: _on_notification(rpc, method, params),
            # agent 反向请求：人工请求（session/request_permission、
            # elicitation/create）挂起上报，等 server 的决定命令；
            # provider 声明之外的方法回方法不存在。
            server_request_handler=lambda method, params: _serve_server_request(
                rpc, method, params
            ),
        )
        await rpc.start()
        self.current_phase = "initialize"
        try:
            raw = await request_initialize(rpc)
            probe = extract_agent_info(raw)
        except (RpcError, ConnectionError):
            await rpc.close()
            raise

        # 补丁匹配（catalog compat_patch 三态：auto / 补丁名 / none），
        # 匹配后先给 rewrite_initialize_result 一次能力勘误的机会
        patch = match_patch(self._entry.compat_patch, probe.agent_name, probe.agent_version)
        if patch is not None:
            raw = patch.rewrite_initialize_result(raw) or raw
        agent_info = extract_agent_info(raw)

        recovery = choose_recovery(agent_info, binding)
        session = AcpSession(
            entry=self._entry,
            rpc=rpc,
            agent_info=agent_info,
            patch=patch,
            workdir=workdir,
            human_request_wait=human_request_wait,
            decline_mode_switch=self._decline_mode_switch,
            no_response=self._no_response,
        )
        try:
            self.current_phase = "session/load"
            await session._establish(recovery, binding)  # noqa: SLF001 - 同模块内构建
            if agent:
                # agent 切换必须在 session_started 上报之前完成（评审决策 11 / v1.8.1）
                self.current_phase = "agent_mode"
                await session.apply_agent_selection(agent)
            elif self._entry.default_mode:
                # catalog 声明的默认模式（设计 D2）：无 --agent 时每次建会话都幂等应用
                # （resume 应答的 currentModeId 不可信，不能据此跳过）。new 失败即
                # StartupCheckError 上抛（退出码 2）；resume / load 失败降级记入
                # default_mode_apply_error，由 app 层以 error 事件上报，不阻断 turn。
                self.current_phase = "agent_mode"
                await session.apply_default_mode()
            if thought_level:
                # 档位设置同样在 session_started 之前；失败降级不阻断（设计 D3 / D4）
                await session.apply_thought_level(thought_level)
            if model:
                # 模型指定同样在 session_started 之前；失败降级不阻断（Issue #21，
                # 降级口径与 thought_level 完全同构）
                await session.apply_model(model)
            self.current_phase = None
        except BaseException:
            await session.close()  # 切换失败不留 agent 孤儿进程
            raise
        return session

    async def stop(self) -> None:
        """provider 级资源回收：无。"""


def _on_notification(rpc: RpcConnection, method: str, params: dict) -> None:
    """通知分发：session/update 进会话队列；其余记排障尾巴即弃。"""
    session = getattr(rpc, "_baton_session", None)
    if method == "session/update" and session is not None:
        session.feed_update(params)
    else:
        rpc.transport.stderr_tail.append(f"[baton:notification] {method}")


def _serve_server_request(rpc: RpcConnection, method: str, params: dict):
    """agent 反向请求的应答入口：交给会话处理。

    会话在位时走会话的规则（人工请求挂起上报，声明外的方法回方法不存在）；
    会话还没建好时按现状回方法不存在。
    """
    session = getattr(rpc, "_baton_session", None)
    if session is None:
        raise LookupError(f"baton does not support {method}")
    return session.handle_server_request(method, params)


def _is_already_in_mode_rejection(exc: RpcError, mode_id: str) -> bool:
    """Whether the agent rejected a mode switch because it is already in that mode.

    kimi answers session/set_mode with -32603 and data={"details": "Already in
    plan mode"} when asked to enter the mode the session already holds; the
    mode persists with the session across processes. The match is deliberately
    narrow: both "already in" and the requested mode id must appear in the
    rendered error text, so any other failure keeps the existing fatal
    handling (Issue #211).
    """
    text = str(exc).lower()
    return "already in" in text and mode_id.lower() in text


def new_baton_instance() -> str:
    """进程随机标识（决策：attach 上报、重连复用；envelope 保留为排障归属）。

    尾段 6 位十六进制（设计 §2.5 示例 baton@host/3f9a2c），P2 起承担重连映射。
    """
    return f"baton@{socket.gethostname()}/{os.urandom(3).hex()}"


class AcpSession:
    """一次 ACP 会话：执行 turn、产出归一化事件流。"""

    def __init__(
        self,
        entry: ProviderEntry,
        rpc: RpcConnection,
        agent_info: AgentInfo,
        patch: AgentCompatibilityPatch | None,
        workdir: str,
        *,
        human_request_wait: bool = True,
        decline_mode_switch: bool = True,
        no_response: NoResponsePolicy | None = None,
    ) -> None:
        self._entry = entry
        self._rpc = rpc
        self._agent_info = agent_info
        self._patch = patch
        self._workdir = workdir
        self._queue: asyncio.Queue = asyncio.Queue()
        self._swallow_replay = False
        self._closed = False
        self._baton_instance = new_baton_instance()
        self.agent_session_id = ""
        self.resumed = "new"
        # 无响应双计时（Issue #278）：spawn 未传时为 None = 关闭，行为不变。
        # 当前轮的 watch 挂在 _no_response_watch 上，人工请求决定送达时据此续表
        self._no_response = no_response
        self._no_response_watch: NoResponseWatch | None = None
        # 模式切换审批自动拒绝（--decline-mode-switch，默认开启）：命中识别
        # 条件的 ExitPlanMode 授权请求不挂起、不上报，直接按取消形态应答
        self._decline_mode_switch = decline_mode_switch
        # 自动拒绝产生的 notice 事件排队（prompt 循环里取出并上行；拦截点在
        # 反向请求回调里，不经过 prompt 的事件流，需要这条中转）
        self._pending_notices: list[dict] = []
        # resume 读回的会话标题（{"title", "source"}；None = 无可上报）。
        # kimi 声明 title_read 时由 _establish 填充（providers/kimi_title.py），
        # 其余 provider 恒 None——app.py establish 按鸭子类型取用
        self._initial_title: dict | None = None
        # 人工请求（授权与提问合一）：挂起上报，等 server 的决定命令
        self._human_gate = HumanRequestGate(waiting=human_request_wait)
        # 子代理归属登记表（子代理 session id → 名称）：session/update 的私有
        # _meta 信号经补丁登记；人工请求的载荷缺 _meta 时按 toolCallId 前缀
        # 回退查这张表（opencode v2.1.2 实测：elicitation/create 只带前缀）
        self._subagent_labels: dict[str, str] = {}
        # 本轮是否在执行：不在执行时收到人工请求不挂起（agent 已经收尾了）
        self._turn_active = False
        # 自由文本应答的接续状态（协议文档 §7.1.7）：无法直达的请求以拒绝形态
        # 应答后，待补发给 agent 的文本（同连接再发一次 session/prompt）；None =
        # 无接续。补发前的窗口期里 agent 重问按 _followup_reasks 计数自动拒绝。
        self._followup_text: str | None = None
        self._followup_reasks = 0
        # 接续回填的内部取消标记（Issue #120）：登记接续文本后 baton 主动结束
        # 当前轮（abort_cycle_for_followup 置位并发 session/cancel），模型不再
        # 带着「用户未作答」的中间结论继续跑；prompt() 的接续循环凭它区分
        # 内部取消与 podium 下发的用户取消（后者清位并作废接续文本）。
        self._followup_abort = False
        # 用户取消已发生的标记：cancel() 置位。决定唤醒（挂起 Future 的等待方
        # 恢复执行）可能晚于用户取消到达，abort_cycle_for_followup 靠它让位——
        # 用户取消之后不再置内部取消标记，接续文本按取消语义作废。
        self._user_cancelled = False
        # thought_level 降级原因（设计 D4）：None = 未尝试或已生效；
        # 非空 = 结构化原因文本（含错误码前缀），app 层据此上报 error 事件（W2 接线）。
        # open_session 不因此抛异常；仅 ConnectionError（传输层死亡）走既有 exit 4 路径。
        self.thought_level_apply_error: str | None = None
        # model 降级原因（Issue #21）：None = 未尝试或已生效；非空 = 结构化原因文本，
        # app 层据此上报 model_apply_failed error 事件。语义同 thought_level_apply_error。
        self.model_apply_error: str | None = None
        # default_mode 降级原因（设计 D2）：仅 resume / load 建会话时可能非空
        # （new 失败直接抛 StartupCheckError，不会走到降级）。语义同 thought_level_apply_error。
        self.default_mode_apply_error: str | None = None
        rpc._baton_session = self  # noqa: SLF001 - 通知回路的反向接线

    # ---- 通知入口（rpc 回调） ----

    def feed_update(self, params: dict) -> None:
        """session/update 通知进队；replay 吞噬期只吞不排。

        子代理归属登记在这里同步做（不等消费队列）：帧按序到达同一条
        stdio 连接，先到的 update 先登记——后到的 elicitation 反向请求
        按 toolCallId 前缀回退时，登记表一定已含此前所有 update 的信号
        （放消费循环里做会与反向请求任务竞速：队列还没出队，提问先到，
        回退查空，2026-11-04 CI 实测踩中）。
        """
        update = params.get("update")
        if isinstance(update, dict):
            self._remember_subagent(update)
        if self._swallow_replay:
            return
        self._queue.put_nowait(params)

    # ---- 人工请求（反向请求） ----

    async def handle_server_request(self, method: str, params: dict) -> dict:
        """agent 反向请求：人工请求挂起上报等 server 决定；其余方法回方法不存在。

        两个方法（协议文档 §7.1.1）：
        - `session/request_permission`：授权类与提问类共用，靠 toolCall.title 区分；
        - `elicitation/create`：表单形态的提问请求，一律是提问类。

        opencode 配了 permission.question=ask 时会多发一条 toolCall.title 是
        "question" 的授权请求——它只是要放行提问工具，不是提问本身，baton 直接
        自动放行（只放这一次），不上报成人工请求。

        另一个例外（--decline-mode-switch，默认开启）：toolCall.title 是
        ExitPlanMode 的模式切换审批请求（kimi 真机形态，Issue #220）在挂起前
        被直接按取消形态应答，不上报成人工请求（与 zcode 同一例外）。
        """
        if method == ACP_ELICITATION_CREATE:
            request = normalize_acp_elicitation(params, self._human_gate.next_request_id())
            return await self._await_human_decision(
                replace(request, subagent=self._request_subagent(params)),
                translate_acp_elicitation_answer,
                decline_acp_elicitation,
            )
        if method != ACP_REQUEST_PERMISSION:
            raise LookupError(f"baton does not support {method}")
        if self._decline_mode_switch and is_acp_mode_switch_permission(params):
            return self._auto_decline_mode_switch()
        if is_opencode_question_permission(params):
            return acp_allow_once_outcome(params)
        request = normalize_acp_request(params, self._human_gate.next_request_id())
        return await self._await_human_decision(
            replace(request, subagent=self._request_subagent(params)),
            translate_acp_answer,
            decline_acp_permission,
        )

    def _request_subagent(self, params: dict) -> str | None:
        """人工请求的子代理归属，两级解析：

        1. 请求载荷 _meta 里的私有信号经补丁翻译（有的 agent 直接带）；
        2. 载荷缺 _meta 时（opencode v2.1.2 实测：elicitation/create 不带），
           取 toolCallId 的 session 前缀（"ses_xxx:call_yyy" 的 ses_xxx——
           子代理的工具调用 id 都这样前缀，主 agent 是裸 id），回退查
           session/update 登记过的「子代理 session id → 名称」表。

        两级都取不到如实为 None，不做假归属（主 agent 的请求本来就该 None）。
        """
        if self._patch is not None:
            meta = params.get("_meta")
            if isinstance(meta, dict):
                label = self._patch.interpret_meta(meta)
                if label:
                    return label
        prefix = _tool_call_session_prefix(params)
        return self._subagent_labels.get(prefix) if prefix else None

    def _auto_decline_mode_switch(self) -> dict:
        """模式切换审批自动拒绝（--decline-mode-switch，协议文档 §7.1.1 的例外）。

        ExitPlanMode 是 agent 从 plan 模式切到执行模式前的计划审批（kimi 真机
        形态走 session/request_permission），与无人值守的自动化执行不符：命中
        识别条件时不生成 request_id、不挂起、不上报 human_request 事件，直接
        按 ACP 规范定义的取消形态应答（decline_acp_permission 的同一返回值，
        协议文档 §7.1.3），agent 收到取消后按自己的路径继续。轨迹两条：baton
        日志一行 + notice 事件一条（prompt 循环里取出上行；probe 调试模式同样
        生效）。
        """
        _LOG.info(
            "auto-declined an ACP mode-switch approval request (ExitPlanMode, --decline-mode-switch)"
        )
        self._pending_notices.append(
            {
                "severity": "info",
                "title": "Auto-declined mode-switch approval",
                "description": (
                    "the agent asked to leave plan mode (ExitPlanMode); the request was "
                    "auto-declined by the default --decline-mode-switch behavior, "
                    "and the agent continues on its own path."
                ),
            }
        )
        return {"outcome": {"outcome": "cancelled"}}

    def _take_pending_notice(self) -> dict | None:
        """取一条排队的自动拒绝 notice（没有则 None；prompt 循环里逐条上行）。"""
        if self._pending_notices:
            return self._pending_notices.pop(0)
        return None

    def _notice_event(self, notice: dict, turn: TurnContext) -> BatonEvent:
        """自动拒绝 notice → notice 事件（协议文档 §5.2 的 notice，键形不变）。"""
        return make_event(
            EVENT_NOTICE,
            {
                "severity": notice.get("severity"),
                "title": notice.get("title"),
                "description": notice.get("description"),
            },
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )

    def _remember_subagent(self, update: dict) -> None:
        """从 session/update 的私有 _meta 登记子代理归属（session id → 名称）。

        在 feed_update 里对原始帧执行（改写钩子之前的形态），replay 的
        历史 update 也照登（同一子代理重复登记幂等，名称以最新为准）。
        补丁翻译不出该信号（未实测 / 无补丁）时静默跳过。
        """
        if self._patch is None:
            return
        meta = update.get("_meta")
        if not isinstance(meta, dict):
            return
        pair = self._patch.child_session_of(meta)
        if pair is not None:
            self._subagent_labels[pair[0]] = pair[1]

    def resolve_human_request(
        self,
        request_id: object,
        action: object,
        choice: object,
        text: object,
        answers: object = None,
    ) -> bool:
        """执行 server 下发的人工请求决定（human_request_resolve 命令）。

        answers 是多问题请求的逐问答案（{choice, text} 对象数组；ACP 表单有
        多个问题字段时使用）。返回 True 表示找到了对应的挂起请求；False 表示
        找不到（迟到的决定，幂等回绝）。
        """
        resolved = self._human_gate.resolve(request_id, action, choice, text, answers)
        if resolved and self._no_response_watch is not None:
            # 决定送达即恢复计时（挂起期间 watch 已暂停，这里把决定当活动续表）
            self._no_response_watch.note_activity()
        return resolved

    async def _await_human_decision(
        self,
        request: HumanRequest,
        translate: AnswerTranslator,
        decline_translate: DeclineTranslator,
    ) -> dict:
        """挂起等 server 的决定命令，再按决定应答 agent。

        四条出路：
        - 决定是 answer：把决定翻译成该 provider 的应答格式，agent 继续执行；
        - 决定是 decline：合成成 DECLINE_TEXT 的文本应答（Issue #102：拒绝的
          语义是「用户拒绝做选择，请用推荐答案继续」，不是取消提问），再走
          answer 的送达路径（直达或接续）；
        - 决定是 terminate：以专用错误码应答（协议文档 §7.1.4），agent 收尾；
        - 没有 server 可询问（probe 模式）或本轮已结束：不挂起，直接以终止
          语义应答——agent 不悬挂。

        同一个底层请求在等待决定期间重发时共用同一个挂起（未决去重，Issue
        #106 恢复）：不重复上报，决定下来所有底层请求一起得到应答；决定
        做出之后的同键重放不复用（决定复用维持删除，Issue #102）。

        自由文本应答的分流（协议文档 §7.1.3 / §7.1.7）：表单带自由填写字段
        的请求把 text 直接填进去（直达）；其余形态以拒绝形态应答 agent、把
        text 登记为接续，并立即主动结束当前轮（abort_cycle_for_followup，
        Issue #120——模型不再带着「用户未作答」的中间结论继续跑），随后
        同连接补发一次 session/prompt（prompt 的接续循环消费），上层只见
        一个 turn。多问题的逐问答案（{choice, text}）同路：全部可按字段
        写回就直达（自由输入写该问的 _custom 字段），任一问写不回就整体走
        接续（逐问答案拼成一段文本）。decline 决定先合成成 DECLINE_TEXT
        的文本应答（Issue #102：拒绝的语义是「请用推荐答案继续」），再进
        上面的分流。
        """
        if (
            self._followup_text is not None
            and request.kind == KIND_QUESTION
            and self._followup_reasks < 2
        ):
            # 接续待发窗口里 agent 重问：自动按拒绝形态应答、不问用户（上限
            # 2 次；超限恢复下面的正常挂起上报，让用户决定）。授权类不自动
            # 拒绝——静默拒绝工具调用不安全，照常问用户。
            self._followup_reasks += 1
            return decline_translate(request)
        if not self._human_gate.waiting:
            self._human_gate.report(request)
            raise HumanRequestTerminated()
        if not self._turn_active:
            raise HumanRequestTerminated()
        future = self._human_gate.register(request)
        try:
            decision = await future
        finally:
            self._human_gate.unregister(request.request_id)
        if decision.action == "terminate":
            raise HumanRequestTerminated()
        if decision.action == "decline":
            decision = decline_answer_decision(request)
        if decision.action != "answer":
            raise HumanRequestAnswerInvalid(f"unknown decision action: {decision.action}")
        if is_free_text_decision(decision):
            # 自由文本应答（choice 空、text 非空）：授权类没有自由文本语义，
            # 回参数非法（server 校验之外的双层防御）；提问类能直达就直达
            # （填自由填写字段），否则拒绝应答 + 登记接续（§7.1.7）。
            if request.kind != KIND_QUESTION:
                raise HumanRequestAnswerInvalid(
                    "permission requests do not support free-text responses; choose an option"
                )
            direct = acp_free_text_direct(request, decision.text)
            if direct is not None:
                return direct
            self._followup_text = decision.text
            self._followup_reasks = 0
            await self.abort_cycle_for_followup()
            return decline_translate(request)
        if decision.answers:
            # 多问题逐问答案：全部可按字段写回（含自由输入进 _custom 字段）
            # 就直达；任一问写不回（kimi 表单没有 _custom）整体转接续。
            content = acp_multi_answer_content(request, decision)
            if content is not None:
                return {"action": "accept", "content": content}
            self._followup_text = answers_followup_text(request, decision)
            self._followup_reasks = 0
            await self.abort_cycle_for_followup()
            return decline_translate(request)
        return translate(request, decision)

    # ---- 会话建立 ----

    async def _establish(self, recovery: str, binding: Binding | None) -> None:
        """按恢复策略建会话：new / resume / load（吞 replay）。"""
        params = {"cwd": self._workdir, "mcpServers": []}
        if recovery == "new":
            result = await self._rpc.request("session/new", params)
            self.agent_session_id = str(result.get("sessionId", ""))
            self.resumed = "new"
            self._establish_result = result
            return

        assert binding is not None and binding.agent_session_id
        self.agent_session_id = binding.agent_session_id
        session_params = {**params, "sessionId": self.agent_session_id}
        if recovery == "resume":
            result = await self._rpc.request("session/resume", session_params)
            self.resumed = "resume"
            self._establish_result = result
            self._read_local_title()
            return

        # load：agent 会先重放历史（session/update 流），应答在后 —— 重放就地吞掉
        self._swallow_replay = True
        try:
            result = await self._rpc.request("session/load", session_params)
        finally:
            self._swallow_replay = False
        self.resumed = "load"
        self._establish_result = result
        self._read_local_title()

    def _read_local_title(self) -> None:
        """按 catalog 声明从 agent 本地状态读回会话标题（resume / load 后）。

        kimi 专属（title_read="kimi-state"）：无头 ACP 模式没有标题生成触发点
        （生成只在 kimi 自己的 TUI / 桌面端里发生，且会话锁独占），标题只能
        在两次 turn 之间被别的 kimi 实例生成，靠这里读回。失败静默（标题是
        旁路信息）。未声明的 provider 不读任何本地文件。
        """
        if self._entry.title_read != "kimi-state" or not self.agent_session_id:
            return
        from baton.providers.kimi_title import read_initial_title

        self._initial_title = read_initial_title(self.agent_session_id)

    def initial_title(self) -> dict | None:
        """resume 读回的会话标题（{"title", "source"}），无可上报时 None。"""
        return self._initial_title

    async def apply_agent_selection(self, agent: str) -> None:
        """按能力择优切换 agent mode（评审决策 11；在 session_started 上报前调用）。

        失败抛 StartupCheckError（启动自检失败，退出码 2），不降级。
        """
        await self._switch_mode(agent)

    async def apply_default_mode(self) -> None:
        """应用 catalog 声明的 default_mode（设计 D2；在 session_started 上报前调用）。

        失败语义按会话建立方式分级：
        - new：_switch_mode 的 StartupCheckError 直接上抛（退出码 2）——新会话切不成
          默认模式时后续每个特权工具都会失败，早失败早暴露，且新会话无状态可损失；
        - resume / load：仅捕获 StartupCheckError 与 RpcError，把结构化原因写入
          default_mode_apply_error 后返回（resume 场景下模式大概率已持久化，失败
          只意味着能力上报形态变化，不该让进行中的会话永久无法续接）。
        ConnectionError（传输层死亡）不在捕获范围，照 apply_thought_level 的既有
        先例继续上抛，走既有传输层死亡路径（exit 4）。
        """
        mode = self._entry.default_mode
        assert mode is not None  # 调用方（open_session）已保证非空
        if self.resumed == "new":
            await self._switch_mode(mode)
            return
        try:
            await self._switch_mode(mode)
        except (StartupCheckError, RpcError) as exc:
            self.default_mode_apply_error = f"default_mode_apply_failed: {exc}"

    async def _switch_mode(self, mode_id: str) -> None:
        """按能力择优切换 mode（--agent 与 default_mode 两个入口共用，不复制代码）。

        能力判定与优先级（v1.8.1 定死）：
        1. 会话建立应答声明 `modes.availableModes` → `session/set_mode`；
        2. 否则 `configOptions` 含 category=mode 的 select → `session/set_config_option`；
        3. 都没有，或 mode_id 不在可用列表 → StartupCheckError（启动自检失败，退出码 2）。

        A rejection saying the session is already in the requested mode counts
        as success (Issue #211): kimi persists the mode with the session, so a
        resumed session whose previous run switched the mode rejects the
        re-sent switch with -32603 "Already in plan mode".
        """
        result = getattr(self, "_establish_result", None)
        if not isinstance(result, dict):
            raise StartupCheckError(
                f"the provider reported no session capabilities, so the mode cannot be switched: {mode_id}"
            )

        modes = result.get("modes")
        if isinstance(modes, dict) and isinstance(modes.get("availableModes"), list):
            available_ids = [
                str(item.get("id"))
                for item in modes["availableModes"]
                if isinstance(item, dict) and item.get("id")
            ]
            if mode_id not in available_ids:
                raise StartupCheckError(
                    f"the mode is not in the list of available modes: {mode_id} "
                    f"(available: {available_ids or 'none'})"
                )
            await self._request_mode_switch(
                mode_id,
                "session/set_mode",
                {"sessionId": self.agent_session_id, "modeId": mode_id},
            )
            return

        mode_ids: list[str] = []
        config_id = ""
        config_options = result.get("configOptions")
        if isinstance(config_options, list):
            for group in config_options:
                if not isinstance(group, dict) or group.get("category") != "mode":
                    continue
                # 新协议要求按 configId（组的 id 字段）寻址，动态取值禁止硬编码
                config_id = str(group.get("id", ""))
                options = group.get("options")
                if not isinstance(options, list):
                    continue
                for item in options:
                    if isinstance(item, dict) and isinstance(item.get("value"), str):
                        mode_ids.append(item["value"])
        if mode_ids:
            if mode_id not in mode_ids:
                raise StartupCheckError(
                    f"the mode is not in the list of available modes: {mode_id} "
                    f"(available: {mode_ids})"
                )
            # 新协议按 configId（组的 id 字段）寻址，动态取值禁止硬编码；
            # 组没声明 id（旧 agent 形态）时直接用旧参数 category
            params: dict = (
                {"sessionId": self.agent_session_id, "configId": config_id, "value": mode_id}
                if config_id
                else {"sessionId": self.agent_session_id, "category": "mode", "value": mode_id}
            )
            try:
                await self._request_mode_switch(mode_id, "session/set_config_option", params)
            except RpcError as exc:
                # 旧版兼容：老 agent 不认识 configId 参数（-32602）时退回旧参数
                # {sessionId, category, value} 再试一次；其余错误照常上抛
                if exc.code != -32602 or "category" in params:
                    raise
                await self._request_mode_switch(
                    mode_id,
                    "session/set_config_option",
                    {
                        "sessionId": self.agent_session_id,
                        "category": "mode",
                        "value": mode_id,
                    },
                )
            return

        raise StartupCheckError(
            f"the provider declares no mode capability (no modes / no configOptions mode), "
            f"so the mode cannot be switched: {mode_id}"
        )

    async def _request_mode_switch(self, mode_id: str, method: str, params: dict) -> None:
        """Send one mode-switch request; an "already in that mode" rejection counts as success.

        The current mode reported on resume is not trustworthy (providers.md
        "resume 跨进程" experiment row), so the switch is always re-sent, and a
        rejection that names the requested mode as already active is the only
        reliable signal that the target state is already in effect (Issue #211).
        """
        try:
            await self._rpc.request(method, params)
        except RpcError as exc:
            if _is_already_in_mode_rejection(exc, mode_id):
                return
            raise

    async def apply_thought_level(self, thought_level: str) -> None:
        """设置推理力度档位（设计 D1 / D4 / D5；在 session_started 上报前调用）。

        流程：按 category="thought_level" 检索 configOptions（configId 动态获取，
        禁止硬编码如 "effort"）→ 值在该选项 options 列表内才下发
        session/set_config_option（参数键统一用 configId，见 §6.1）。

        降级不抛异常（与 --agent 的 StartupCheckError 刻意不对称）：
        ① 无 thought_level 选项；② 值不在 options 列表；③ agent 应答 RpcError。
        三种情形都把结构化原因写入 self.thought_level_apply_error 后返回，
        turn 继续执行；传输层死亡（ConnectionError）不在捕获范围，仍向上抛。
        """
        result = getattr(self, "_establish_result", None)
        config_options = result.get("configOptions") if isinstance(result, dict) else None
        group: dict | None = None
        if isinstance(config_options, list):
            for item in config_options:
                if isinstance(item, dict) and item.get("category") == "thought_level":
                    group = item
                    break

        options = group.get("options") if isinstance(group, dict) else None
        config_id = str(group.get("id", "")) if isinstance(group, dict) else ""
        if not isinstance(options, list) or not options or not config_id:
            if group is None:
                # 情形①：模型无 variants 时该选项整体消失（实测 F4），档位维持 agent 自身值
                self.thought_level_apply_error = (
                    "thought_level_apply_failed: the provider declares no thought_level "
                    f"option, so the level cannot be set: {thought_level}"
                )
            else:
                # 畸形形态归并降级：选项声明了 category 但缺 id / options，同样不阻断
                self.thought_level_apply_error = (
                    "thought_level_apply_failed: the thought_level option has an unexpected "
                    f"shape (missing id or options), so the level cannot be set: {thought_level}"
                )
            return

        values = [
            str(item.get("value"))
            for item in options
            if isinstance(item, dict) and item.get("value") is not None
        ]
        values_text = ", ".join(values)
        if thought_level not in values:
            # 情形②：值域随模型变化（实测 F4/F5），提前拦截避免依赖 agent 报错语义
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: the level {thought_level} is not in the list "
                f"of available values (available: {values_text})"
            )
            return

        try:
            await self._rpc.request(
                "session/set_config_option",
                {"sessionId": self.agent_session_id, "configId": config_id, "value": thought_level},
            )
        except RpcError as exc:
            # 情形③：agent 拒绝（实测 F3，如 -32602）；降级继续
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: the agent rejected the setting ({exc}); "
                f"available values: {values_text}"
            )

    async def apply_model(self, model: str) -> None:
        """指定模型（Issue #21；在 session_started 上报前调用）。

        流程与 apply_thought_level 同构：按 category="model" 检索 configOptions
        （configId 动态获取）→ 值（provider_id/model_id 形态，与 metadata 采集层
        的解析口径一致）在该选项 options 列表内才下发 session/set_config_option。

        降级不抛异常：① 无 model 选项；② 值不在 options 列表；③ agent 应答
        RpcError——三种情形都把结构化原因写入 self.model_apply_error 后返回；
        传输层死亡（ConnectionError）不在捕获范围，仍向上抛。
        """
        result = getattr(self, "_establish_result", None)
        config_options = result.get("configOptions") if isinstance(result, dict) else None
        group: dict | None = None
        if isinstance(config_options, list):
            for item in config_options:
                if isinstance(item, dict) and item.get("category") == "model":
                    group = item
                    break

        options = group.get("options") if isinstance(group, dict) else None
        config_id = str(group.get("id", "")) if isinstance(group, dict) else ""
        if not isinstance(options, list) or not options or not config_id:
            if group is None:
                self.model_apply_error = (
                    f"model_apply_failed: the provider declares no model option, "
                    f"so the model cannot be set: {model}"
                )
            else:
                self.model_apply_error = (
                    "model_apply_failed: the model option has an unexpected shape "
                    f"(missing id or options), so the model cannot be set: {model}"
                )
            return

        values = [
            str(item.get("value"))
            for item in options
            if isinstance(item, dict) and item.get("value") is not None
        ]
        values_text = ", ".join(values)
        if model not in values:
            self.model_apply_error = (
                f"model_apply_failed: the model {model} is not in the list of available "
                f"models (available: {values_text})"
            )
            return

        try:
            await self._rpc.request(
                "session/set_config_option",
                {"sessionId": self.agent_session_id, "configId": config_id, "value": model},
            )
        except RpcError as exc:
            self.model_apply_error = (
                f"model_apply_failed: the agent rejected the setting ({exc}); "
                f"available models: {values_text}"
            )

    # ---- 属性 ----

    @property
    def fidelity(self) -> str:
        """保真度静态标定：catalog missing 非空即 partial（标定逻辑归 catalog）。"""
        return fidelity_of(self._entry)

    @property
    def agent_info(self) -> AgentInfo:
        return self._agent_info

    @property
    def baton_instance(self) -> str:
        return self._baton_instance

    # ---- turn 执行 ----

    async def prompt(self, turn: TurnContext, blocks: list[dict]):
        """执行一个 turn，产出归一化事件流。

        事件顺序：turn_started → message_chunk / tool_call / plan… → turn_finished。
        agent 崩溃或协议错误时：error + 合成 turn_finished(error)。

        自由文本应答的接续（协议文档 §7.1.7）：某个提问以拒绝形态应答且登记
        了接续文本时，本方法不结束 turn——上报一条 role=user 的消息 chunk
        （接续原文），同连接再发一次 session/prompt（接续文本），最终只上报
        一个 turn_finished（stop_reason 取末轮、usage 各轮合并、duration_ms
        贯穿计算）。ACP 轮边界不上报，上层（podium）只见一个 turn。
        """
        normalizer = Normalizer(
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
            workdir=self._workdir,
            patch=self._patch,
        )
        # 未决去重的键要用到 session id：同一进程内固定，绑定一次即可（Issue #106 恢复）
        self._human_gate.bind_session(turn.session_id)
        if self._patch is not None:
            # 补丁改写下行 prompt 块（None = 原样）
            blocks = self._patch.rewrite_prompt_blocks(blocks) or blocks
        # 通用层：给缺 name 的 resource_link 块从 uri 补文件名（ACP 校验该
        # 字段必填，opencode / kimi 都会拒绝缺 name 的块），补丁之后执行，
        # 保证发给任何 ACP agent 的块结构完整
        blocks = _ensure_resource_link_names(blocks)
        yield make_event(
            EVENT_TURN_STARTED,
            {
                "prompt_summary": _prompt_summary(blocks),
                "block_count": len(blocks),
            },
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )

        started = time.monotonic()
        stop_reason: str | None = None
        failure: Exception | None = None
        usage: dict | None = None
        cycle_blocks = blocks
        while True:
            outcome: dict = {}
            async for event in self._run_prompt_cycle(normalizer, turn, cycle_blocks, outcome):
                yield event
            usage = _merge_cycle_usage(usage, outcome.get("usage"))
            cycle_failure = outcome.get("failure")
            if cycle_failure is not None:
                failure = cycle_failure
                break
            stop_reason = outcome.get("stop_reason")
            # 接续只在没有失败且有接续文本时进行。cancelled 分两种（Issue #120）：
            # baton 为回填发起的内部取消（_followup_abort 置位）——按既定设计
            # 主动结束当前轮，接续文本照常注入补发下一轮；podium 下发的用户取消
            # ——接续文本随取消作废（与用户放弃等待同类）。
            if self._followup_text is None:
                break
            if stop_reason == "cancelled" and not self._followup_abort:
                break
            self._followup_abort = False
            text = self._followup_text
            self._followup_text = None
            self._followup_reasks = 0
            # 末轮消息闭合（下一 chunk 开新消息，绝不跨 ACP 轮复用合成 ID），
            # 接续的用户原文走同一条消息 chunk 通道（role=user）
            normalizer.end_turn()
            for event in normalizer.synthetic_user_chunk(text, turn):
                yield event
            cycle_blocks = [{"type": "text", "text": text}]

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
            stop_reason = _STOP_ERROR

        data = {
            "stop_reason": stop_reason or _STOP_ERROR,
            # 协议键形 {"input_tokens"?, "output_tokens"?, "cache_read_tokens"?,
            # "cache_write_tokens"?, "reasoning_output_tokens"?, "used"?,
            # "size"?, "cost"?}；接续轮的 usage 按 _merge_cycle_usage 合并
            # （token 类逐轮相加，used / size / cost 是会话累计值取末轮）；
            # agent 不提供的数据如实缺键 / 整体 None（如 kimi 2.1.1 恒为 None）
            "usage": usage,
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

    async def _run_prompt_cycle(
        self,
        normalizer: Normalizer,
        turn: TurnContext,
        blocks: list[dict],
        outcome: dict,
    ):
        """单个 ACP 轮：下发 session/prompt、转发事件流直到应答。

        结果写进 outcome（异步生成器无法返回值）：
        - "stop_reason"：session/prompt 应答的 stopReason（应答为错误时缺省）；
        - "failure"：RpcError / ConnectionError（协议错误或连接断开）；
        - "usage"：本轮的 turn usage（session/prompt 应答 usage 与本轮最后一条
          usage_update 合成；本地遥测补充按轮做——快照在本轮下发前记录）。
        """
        response_usage: dict | None = None
        # kimi 本地遥测补充（Issue #63）：catalog 声明 usage_telemetry 的 provider
        # 才做（当前仅 kimi 声明 "kimi-wire"）。轮开始（下发 session/prompt 前）
        # 记录 wire.jsonl 字节偏移快照；快照失败返回 None（内部已记 warning），
        # 终态后没有归属依据、跳过收集。探测模式（baton probe）走同一条链路。
        telemetry_snapshot: dict[str, int] | None = None
        if self._entry.usage_telemetry:
            telemetry_snapshot = kimi_telemetry.snapshot_wire_offsets(self.agent_session_id)
        self._turn_active = True
        # 无响应双计时（Issue #278）：每个 ACP 轮一个 watch（接续补发轮各拿
        # 各的首 token 窗口）；挂到 self 上，人工请求决定送达时据此续表
        watch = NoResponseWatch(self._no_response)
        self._no_response_watch = watch
        request_task = asyncio.create_task(
            self._rpc.request(
                "session/prompt", {"sessionId": self.agent_session_id, "prompt": blocks}
            )
        )
        stop_reason: str | None = None
        failure: Exception | None = None
        try:
            while True:
                # 无响应计时到点：按 error 收尾（上层 podium 走既有 error 判定
                # 切换下一个 provider 候选）；在途请求由 finally 取消
                expired = watch.expired()
                if expired is not None:
                    failure = NoResponseTimeout(expired)
                    break
                # 自动拒绝的 notice 优先上行（拦截点在反向请求回调里，经这条
                # 中转进入事件流；逐条取，一次循环一条）
                pending = self._take_pending_notice()
                if pending is not None:
                    watch.note_activity()
                    yield self._notice_event(pending, turn)
                    continue
                # 人工请求通知优先（罕见，但挂起中的 agent 在等这个决定）；
                # 通知本身是活动，之后 agent 挂起等人工 → 暂停计时
                notice = self._human_gate.take_notice()
                if notice is not None:
                    watch.note_activity()
                    watch.suspend()
                    yield self._human_request_event(notice, turn)
                    continue
                if request_task.done():
                    # 应答已到：排空在途通知与人工请求通知
                    # （应答前的更新保证先于 turn_finished）
                    while not self._queue.empty():
                        for event in self._normalize(normalizer, self._queue.get_nowait(), turn):
                            yield event
                    notice = self._human_gate.take_notice()
                    if notice is not None:
                        yield self._human_request_event(notice, turn)
                    pending = self._take_pending_notice()
                    if pending is not None:
                        yield self._notice_event(pending, turn)
                    try:
                        result = request_task.result()
                        stop_reason = str(result.get("stopReason", _STOP_ERROR))
                        if isinstance(result.get("usage"), dict):
                            response_usage = result["usage"]
                    except (RpcError, ConnectionError) as exc:
                        failure = exc
                    break
                try:
                    update = await asyncio.wait_for(self._queue.get(), timeout=0.05)
                except TimeoutError:
                    continue
                watch.note_activity()
                for event in self._normalize(normalizer, update, turn):
                    yield event
        finally:
            self._turn_active = False
            # 本轮结束：挂起中的人工请求不再等人工（agent 自行收尾或连接已断）
            self._human_gate.release_all()
            # 排队里还没上行的自动拒绝 notice 转到调试通道（事件流已闭合，
            # 拦截点的日志仍然有记录）
            while self._pending_notices:
                leftover = self._pending_notices.pop(0)
                self._rpc.transport.stderr_tail.append(
                    f"[baton:auto-decline] {leftover.get('title')}: {leftover.get('description')}"
                )
            # 消费方提前退出时，不让在途请求悬挂
            if not request_task.done():
                request_task.cancel()

        usage = build_turn_usage(response_usage, normalizer.last_usage_update())
        # 本地遥测补充（Issue #63 阶段 2 接线）：error 收尾的轮不补充
        # （与既有「error turn 无 usage」行为一致）；cancelled 收尾照常补充。
        if failure is None and self._entry.usage_telemetry and telemetry_snapshot is not None:
            usage = await self._supplement_turn_usage(usage, telemetry_snapshot)

        outcome["stop_reason"] = stop_reason
        outcome["failure"] = failure
        outcome["usage"] = usage

    async def cancel(self) -> None:
        """取消在途 turn（podium 下发的用户取消）：session/cancel 通知（agent 应以 cancelled 收尾）。

        用户取消优先于接续回填（Issue #120）：置位 _user_cancelled 并清除内部
        取消标记——无论与内部取消的到达顺序如何，prompt() 的接续循环都按用户
        取消收尾（接续文本随取消作废，§7.1.7 的失败与取消语义）。
        """
        self._user_cancelled = True
        self._followup_abort = False
        await self._send_cancel()

    async def abort_cycle_for_followup(self) -> None:
        """为接续回填主动结束当前轮（Issue #120）：内部取消，非用户取消。

        登记接续文本后立即发送 session/cancel：当前轮以 cancelled 收尾，模型
        不再带着「用户未作答」的中间结论继续跑后续工作；prompt() 的接续循环
        凭 _followup_abort 识别内部取消并注入接续文本补发下一轮（上层仍只见
        一个 turn）。用户取消（cancel()）随时清除标记、覆盖本语义；决定唤醒
        晚于用户取消到达时（挂起 Future 恢复执行在后），这里靠 _user_cancelled
        让位，不再置内部取消标记。
        """
        if self._closed or self._user_cancelled:
            return
        self._followup_abort = True
        await self._send_cancel()

    async def _send_cancel(self) -> None:
        if self._closed:
            return
        await self._rpc.notify("session/cancel", {"sessionId": self.agent_session_id})

    def kill_child(self) -> None:
        """同步立即终止 agent 子进程（父死路径专用，无优雅窗口）。

        委托 transport（Process.kill 同步可用）；spawn 时的 PDEATHSIG 作内核级兜底。
        """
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

        子代理归属走 envelope 的 subagent 字段（决策 17）：请求自身带信号时
        透传；缺信号时按 toolCallId 前缀回退登记表（见 _request_subagent）；
        两级都取不到如实为 None。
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

    def _normalize(
        self, normalizer: Normalizer, params: dict, turn: TurnContext
    ) -> list[BatonEvent]:
        """一条 session/update → 事件列表（经补丁改写钩子）。"""
        update = params.get("update")
        if not isinstance(update, dict):
            return []
        if self._patch is not None:
            rewritten = self._patch.rewrite_session_update(update)
            if rewritten is None:
                pass  # None = 原样保留
            elif isinstance(rewritten, list):
                events: list[BatonEvent] = []
                for item in rewritten:
                    if isinstance(item, dict):
                        events.extend(normalizer.handle_update(item, turn))
                return events
            elif isinstance(rewritten, dict):
                update = rewritten
        return normalizer.handle_update(update, turn)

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

    async def _supplement_turn_usage(
        self, usage: dict | None, snapshot: dict[str, int]
    ) -> dict | None:
        """turn 终态后从 kimi 本地遥测增量收集，补 usage 里缺失的键（Issue #63）。

        流程（设计 D6 / §六 ②③④）：先等 WIRE_FLUSH_GRACE_SECONDS 的写入等待
        窗口（给 agent 留出把最后一条 usage.record 写完的时间），再从 turn 开始
        时的快照偏移处读到文件末尾累加。

        合并规则（设计 D4）：ACP 通道数据优先——应答里已有的键不动，只补缺失键；
        遥测收集结果为 None（失败 / 无合格记录）时缺键，不虚构 0。

        全程异常保护（设计 D7）：任何失败只记 warning、按缺键处理，不上报
        error 事件、不阻断 turn_finished 正常收尾。
        """
        try:
            await asyncio.sleep(WIRE_FLUSH_GRACE_SECONDS)
            supplement = kimi_telemetry.collect_turn_usage(self.agent_session_id, snapshot)
            if supplement is None:
                return usage
            merged = dict(usage) if usage else {}
            for key, value in supplement.items():
                if key not in merged:
                    merged[key] = value
            return merged or None
        except Exception:
            _LOG.warning(
                "kimi usage telemetry: the end-of-turn supplement failed; treating the keys as missing",
                exc_info=True,
            )
            return usage


def _tool_call_session_prefix(params: dict) -> str | None:
    """人工请求载荷里 toolCallId 的 session 前缀（"ses_xxx:call_yyy" → ses_xxx）。

    表单形态（elicitation/create）的 toolCallId 在 params 顶层，权限形态
    （session/request_permission）在 params.toolCall 里——两处都看。主 agent
    的工具调用 id 不带前缀（没有冒号），返回 None。
    """
    for holder in (params, params.get("toolCall")):
        if isinstance(holder, dict):
            tool_call_id = holder.get("toolCallId")
            if isinstance(tool_call_id, str) and ":" in tool_call_id:
                prefix = tool_call_id.split(":", 1)[0]
                if prefix:
                    return prefix
    return None


def _resource_link_name(uri: str) -> str:
    """从块 uri 提取文件名（resource_link 补 name 用）。

    file:///a/b/my%20pic.png → my pic.png；提取不出文件名时回退用 uri 本身。
    """
    name = os.path.basename(unquote(urlparse(uri).path))
    return name or uri


def _ensure_resource_link_names(blocks: list[dict]) -> list[dict]:
    """给缺 name 的 resource_link 块从 uri 补文件名，返回修正后的块列表。

    ACP 规范要求 resource_link 块必填 name，server（podium）组装的块可能
    只有 type + uri，直接转发会被 opencode / kimi 的参数校验拒绝
    （-32602 Invalid params）。这里对所有 ACP provider 统一补齐：已有
    name 的块保持原样；没有缺口的列表原样返回（不复制列表、不原地改
    块字典，避免影响调用方持有的数据）。
    """
    patched: list[dict] | None = None
    for index, block in enumerate(blocks):
        if not isinstance(block, dict) or block.get("type") != "resource_link" or block.get("name"):
            continue
        if patched is None:
            patched = list(blocks)
        patched[index] = {
            **block,
            "name": _resource_link_name(str(block.get("uri", ""))),
        }
    return blocks if patched is None else patched


def _prompt_summary(blocks: list[dict]) -> str:
    """首段文本截断（turn_started 的 prompt_summary）。"""
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text", "")).strip()
            if text:
                return text[:_SUMMARY_MAX]
    return ""


# turn usage 里「按轮相加」的 token 类键（协议文档 §5.2 的五类互斥口径：
# 这些是每轮各自的增量，接续轮要逐轮累加）；used / size / cost 是 agent 侧
# 会话累计值，接续轮取末轮的值即可，相加会重复计数。
_USAGE_TOKEN_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "reasoning_output_tokens",
)


def _merge_cycle_usage(total: dict | None, add: dict | None) -> dict | None:
    """把接续轮的 usage 并进累计值（协议文档 §7.1.7 的合并口径）。

    - token 类键：两侧都有就相加，只有一侧有就取那一侧；
    - used / size / cost：会话累计值，取后到的一轮（add 有值时覆盖）；
    - 两侧都 None → None（error 轮或 agent 不提供时维持既有「整体 None」语义）。
    """
    if total is None:
        return add
    if add is None:
        return total
    merged = dict(total)
    for key, value in add.items():
        if key in _USAGE_TOKEN_KEYS:
            base = merged.get(key)
            merged[key] = value if base is None else base + value
        else:
            merged[key] = value
    return merged
