"""zcode 模式的 Provider 与 AgentSession 实现。

一次 open_session 的完整序列：
spawn（启动链路解析出的 argv + 环境变量）→ 无握手（zcode 没有 initialize）→
binding 为空走 session/create（mode 取 --agent 或 yolo）、命中 binding 走
session/resume → session/subscribe 订阅事件流（事件只经订阅推送，这一步
不做完就发 prompt 会收不到任何事件）→ --agent 补发 session/setMode、
--thought-level 补发 session/setThoughtLevel（失败降级不阻断）。

prompt() 与 ACP 的最大结构差异：session/send 的应答只有 accepted（当次接受
确认），turn 结果完全靠事件流的 turn.completed / turn.failed 判终。
事件经 providers/zcode/events.py 翻译成 ACP 形态 update 字典后，交给既有
acp/normalizer 归一化——消息分段、工具行为判定、targets 绝对化零重复实现。

失败路径：agent 崩溃 / 协议错误 → error 事件 + 合成 turn_finished(error)，
server 的 turn 状态机不悬空；session/send 被拒（busy 等 RpcError）同样走
error 收尾。
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

from baton.catalog import ProviderEntry, StartupCheckError, fidelity_of
from baton.events import (
    EVENT_ERROR,
    EVENT_HUMAN_REQUEST,
    EVENT_HUMAN_REQUEST_CLOSED,
    EVENT_NOTICE,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    TOOL_STATUS_CANCELLED,
    TOOL_STATUS_COMPLETED,
    TOOL_STATUS_FAILED,
    BatonEvent,
    make_event,
)
from baton.providers.acp.normalizer import Normalizer
from baton.providers.acp.rpc import RpcConnection, RpcError
from baton.providers.acp.session import new_baton_instance
from baton.providers.acp.transport import AgentTransport
from baton.providers.base import Binding, TurnContext, build_turn_usage
from baton.providers.human_request import (
    ZCODE_REQUEST_PERMISSION,
    ZCODE_REQUEST_USER_INPUT,
    HumanRequest,
    HumanRequestGate,
    decline_zcode_permission,
    decline_zcode_user_input,
    is_zcode_mode_switch_request,
    normalize_zcode_permission,
    normalize_zcode_user_input,
    translate_zcode_permission_answer,
    translate_zcode_user_input_answer,
)
from baton.providers.no_response import (
    NoResponsePolicy,
    NoResponseTimeout,
    NoResponseWatch,
)
from baton.providers.zcode.account import coding_plan_request_auth
from baton.providers.zcode.disk_models import _default_home
from baton.providers.zcode.events import TurnOutcome, ZcodeEventTranslator
from baton.providers.zcode.modes import DEFAULT_MODE, MODE_VOCABULARY
from baton.providers.zcode.patch import ZcodePatch
from baton.providers.zcode.resolve import (
    BUILTIN_PROVIDER_ENV,
    ZcodeLaunch,
    resolve_launch,
    supports_auto_resolution_off,
)

logger = logging.getLogger("baton.zcode.session")

# prompt 摘要截断长度（turn_started 的 prompt_summary）
_SUMMARY_MAX = 50

_STOP_ERROR = "error"


def _canonical_turn_usage(usage: dict | None) -> dict | None:
    """把 turn.completed 的原生 usage 整理成 build_turn_usage 的统一键形。

    zcode 的 inputTokens 把缓存读取（cacheReadTokens）也算在内（3.15.3 实测：
    totalTokens = inputTokens + outputTokens，cacheReadTokens 不进 total），
    而协议键 input_tokens 的统一含义是「不含缓存读取的输入」（与 opencode /
    kimi 对齐），所以在这里减掉并单独出 cachedReadTokens 键。
    同理 zcode 的 outputTokens 把推理输出（reasoningTokens）也算在内（zcode
    本地会话库每条消息的统计如此——input 含缓存读、output 含推理，开源项目
    kimi-builders/usage 的 zcode 解析器及其冻结的测试数据可证；turn.completed
    与本地库是同一套统计的两个出口），所以减掉后由 build_turn_usage 把
    reasoningTokens 单独映射成 reasoning_output_tokens。
    cacheWriteTokens 不动，由 build_turn_usage 直接映射成 cache_write_tokens。
    防御规则：参与减法的两个键不都是数字、或差值为负（上游语义变了）时
    该路原样透传，不虚构分项。
    """
    if not isinstance(usage, dict):
        return usage
    canonical = dict(usage)
    input_tokens = usage.get("inputTokens")
    cache_read = usage.get("cacheReadTokens")
    if isinstance(input_tokens, (int, float)) and isinstance(cache_read, (int, float)):
        fresh_input = input_tokens - cache_read
        if fresh_input >= 0:
            canonical["inputTokens"] = fresh_input
            canonical["cachedReadTokens"] = cache_read
    output_tokens = usage.get("outputTokens")
    reasoning = usage.get("reasoningTokens")
    if isinstance(output_tokens, (int, float)) and isinstance(reasoning, (int, float)):
        fresh_output = output_tokens - reasoning
        if fresh_output >= 0:
            canonical["outputTokens"] = fresh_output
    return canonical


# setModel 档位梯子的候选上限（对齐 zcode-acp 的预算；防止超长 variants 拖慢建会话）
_MAX_LEVEL_ATTEMPTS = 5


def _model_attempts(variants: list[str], thought_level: str | None) -> list[str | None]:
    """setModel 档位降级梯子的候选序列（对齐 zcode-acp ladder 语义）。

    首选：用户显式指定的档位；其次：不带档位（后端取模型默认）；
    最后：模型声明的其余档位逐个尝试。None 表示不带 options。
    """
    attempts: list[str | None] = []
    if thought_level:
        attempts.append(thought_level)
    attempts.append(None)
    for variant in variants:
        if len(attempts) >= _MAX_LEVEL_ATTEMPTS:
            break
        if variant != thought_level:
            attempts.append(variant)
    return attempts


class ZcodeAgentInfo:
    """zcode 无 initialize 握手，能力摘要由适配层按已知事实给出。"""

    agent_name = "zcode"
    agent_version: str | None = None

    def capability_summary(self) -> str:
        """probe / session_started 用的人类可读能力摘要。"""
        return f"send, resume, setMode({'/'.join(MODE_VOCABULARY)}), setThoughtLevel"


class ZcodeProvider:
    """zcode 模式 provider：每 turn 一个 app-server 子进程（决策 6）。"""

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
        # 的反向请求在挂起前被直接拒绝，不上报人工请求
        self._decline_mode_switch = decline_mode_switch
        # 无响应双计时（Issue #278）：server spawn 时下发，未传 = 关闭
        self._no_response = no_response
        # 启动链路解析器（实例属性：测试注入假后端时替换，生产用模块实现）
        self._resolve = resolve_launch

    async def start(self) -> None:
        """启动自检：完整启动链路解析（入口 / node / provider 表）。不 spawn 进程。"""
        self._resolve()

    async def open_session(
        self,
        workdir: str,
        binding: Binding | None,
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        *,
        human_request_wait: bool = True,
    ) -> ZcodeSession:
        """spawn → create / resume → subscribe → setMode / setThoughtLevel / setModel。

        human_request_wait 为 False 时表示没有 server 可询问（probe 调试模式）：
        人工请求照样上报，但不挂起等待，直接以终止语义应答。
        """
        launch = self._resolve()
        builtin_path = launch.env.get(BUILTIN_PROVIDER_ENV)
        home = Path(_default_home())
        transport = AgentTransport(
            command=launch.argv[0],
            args=launch.argv[1:],
            cwd=workdir,
            env=launch.env or None,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
            on_overlong=lambda limit: rpc.handle_overlong_line(limit),
        )
        rpc = RpcConnection(
            transport=transport,
            notification_handler=lambda method, params: _on_notification(rpc, method, params),
            # 反向请求：人工请求（interaction/requestUserInput 与
            # interaction/requestPermission）挂起上报，等 server 的决定命令；
            # 其余方法按既有形态应答（见 _serve_zcode_request）。
            server_request_handler=lambda method, params: _serve_zcode_request(
                rpc, method, params, builtin_path, home, launch.cli_version
            ),
            omit_jsonrpc=True,
        )
        await rpc.start()
        session = ZcodeSession(
            entry=self._entry,
            rpc=rpc,
            workdir=workdir,
            builtin_path=builtin_path,
            home=home,
            human_request_wait=human_request_wait,
            cli_version=launch.cli_version,
            decline_mode_switch=self._decline_mode_switch,
            no_response=self._no_response,
        )
        try:
            await session._establish(launch, binding)  # noqa: SLF001 - 同模块内构建
            if agent and session.resumed != "new":
                # mode 在 create 时已带上；resume 场景补切（对齐评审决策 11：
                # 必须在 session_started 上报之前完成）
                await session.apply_mode(agent)
            # 模型与档位绑定：显式 --model 走指定模型的 setModel 降级梯子（Issue #21）；
            # 否则维持既有行为——已设模型时仅在有显式档位时走 setThoughtLevel；
            # 未设模型（真机 create 后的常态）走默认模型的 setModel 降级梯子。参数为空时
            # 也要执行——默认选模型这一步不可省。
            await session._settle_model(thought_level, model)
        except BaseException:
            await session.close()  # 建会话失败不留 agent 孤儿进程
            raise
        return session

    async def stop(self) -> None:
        """provider 级资源回收：无。"""


def _on_notification(rpc: RpcConnection, method: str, params: dict) -> None:
    """通知分发：session/event 进会话队列；其余记排障尾巴即弃。"""
    session: ZcodeSession | None = getattr(rpc, "_baton_session", None)
    if session is not None:
        session.feed_notification(method, params)
    elif method != "session/event":
        rpc.transport.stderr_tail.append(f"[baton:notification] {method}")


def _serve_zcode_request(
    rpc: RpcConnection,
    method: str,
    params: dict,
    builtin_path: str | None,
    home: Path,
    cli_version: str | None = None,
):
    """zcode 反向请求的应答入口：交给会话处理。

    会话在位时走会话的规则（人工请求挂起上报，其余按既有形态应答）；会话
    还没建好时按既有形态应答。
    """
    session = getattr(rpc, "_baton_session", None)
    if session is None:
        return _serve_zcode_builtin(method, params, builtin_path, home, cli_version)
    return session.handle_server_request(method, params)


def _serve_zcode_builtin(
    method: str,
    params: dict,
    builtin_path: str | None,
    home: Path,
    cli_version: str | None = None,
) -> dict:
    """zcode 非人工请求的应答（同步回调）。

    服务两个方法（3.15.x 起逐步实测，两个方法应答形态互不相同）：
    - interaction/requestProviderRuntimeHeaders：账号模型的运行时凭据。
      能服务 → {headersApplied: true, requestAuth: {apiKey}}；不能 →
      {headersApplied: false, errorMessage}（后端据此失败，不悬挂）。
    - session/requestRuntimePreferences（materialization / user-execution
      两个 scope 都会出现）：应答 {nativeSearchEnhancementsEnabled: false}；
      已验证版本（3.17.x 起）追加 askUserQuestionAutoResolutionEnabled=false
      关闭 CLI 的提问自动应答（Issue #66）。
    其余方法抛错，由 RpcConnection 回方法不存在（后端走失败路径，不悬挂）。
    """
    if method == "interaction/requestProviderRuntimeHeaders":
        selection = params.get("modelSelection")
        provider_id = params.get("providerId")
        if isinstance(selection, dict) and isinstance(selection.get("providerId"), str):
            provider_id = selection["providerId"]
        auth = coding_plan_request_auth(provider_id, builtin_path, home)
        if auth is not None:
            return {"headersApplied": True, "requestAuth": auth}
        return {
            "headersApplied": False,
            "errorMessage": (
                "baton cannot supply runtime credentials for this provider (no plan API key found)"
            ),
        }
    if method == "session/requestRuntimePreferences":
        response: dict = {"nativeSearchEnhancementsEnabled": False}
        if supports_auto_resolution_off(cli_version):
            # 提问自动应答开关（3.17.x 实测）：CLI 缺省开启一个 300 秒的定时器，
            # 到点自动以空答案结束 AskUserQuestion 并继续执行，用户的答案送不到
            # agent（Issue #66）。这里显式关闭，提问等待回到与其他 provider 一致
            # 的「无时限等待，用户可取消」。CLI 对该字段的缺省值是 true——不带
            # 键等于开启，所以关闭必须显式声明。
            response["askUserQuestionAutoResolutionEnabled"] = False
        else:
            logger.info(
                "zcode CLI version %s is unverified for the question auto-answer "
                "switch; runtime preferences use the default behavior",
                cli_version if cli_version is not None else "unknown",
            )
        return response
    raise LookupError(method)


class ZcodeSession:
    """一次 zcode 会话：执行 turn、产出归一化事件流。"""

    def __init__(
        self,
        entry: ProviderEntry,
        rpc: RpcConnection,
        workdir: str,
        builtin_path: str | None = None,
        home: Path | None = None,
        *,
        human_request_wait: bool = True,
        cli_version: str | None = None,
        decline_mode_switch: bool = True,
        no_response: NoResponsePolicy | None = None,
    ) -> None:
        self._entry = entry
        self._rpc = rpc
        self._workdir = workdir
        self._builtin_path = builtin_path
        self._home = home if home is not None else Path(_default_home())
        # CLI 版本（启动链路解析读出）：非人工请求应答的版本防护用
        self._cli_version = cli_version
        self._queue: asyncio.Queue = asyncio.Queue()
        self._closed = False
        self._baton_instance = new_baton_instance()
        self.agent_session_id = ""
        self.resumed = "new"
        # 无响应双计时（Issue #278）：spawn 未传时为 None = 关闭，行为不变。
        # 当前轮的 watch 挂在 _no_response_watch 上，人工请求决定送达时据此续表
        self._no_response = no_response
        self._no_response_watch: NoResponseWatch | None = None
        self._create_result: dict = {}
        # resume 时从 session/read 读到的初始标题（None = 无可上报）
        self._initial_title: dict | None = None
        # 人工请求（授权与提问合一）：挂起上报，等 server 的决定命令
        self._human_gate = HumanRequestGate(waiting=human_request_wait)
        # 模式切换审批自动拒绝（--decline-mode-switch，默认开启）：命中识别
        # 条件的 ExitPlanMode 反向请求不挂起、不上报，直接按拒绝形态应答
        self._decline_mode_switch = decline_mode_switch
        # 自动拒绝产生的 notice 事件排队（prompt 循环里取出并上行；
        # 拦截点在反向请求回调里，不经过 prompt 的事件流，需要这条中转）
        self._pending_notices: list[dict] = []
        # 本轮是否在执行：不在执行时收到人工请求不挂起（agent 已经收尾了）
        self._turn_active = False
        # thought_level 降级原因（设计 D4）：None = 未尝试或已生效
        self.thought_level_apply_error: str | None = None
        # 默认模型绑定失败原因（真机 create 后会话不绑模型，必须显式 setModel）
        self.model_apply_error: str | None = None
        self._agent_info = ZcodeAgentInfo()
        rpc._baton_session = self  # noqa: SLF001 - 通知回路的反向接线

    # ---- 通知入口（rpc 回调） ----

    def feed_notification(self, method: str, params: dict) -> None:
        """通知进队；prompt 循环里按 method 分流处理。"""
        self._queue.put_nowait((method, params))

    # ---- 人工请求（反向请求） ----

    async def handle_server_request(self, method: str, params: dict) -> dict:
        """agent 反向请求：人工请求挂起上报等 server 决定；其余按既有形态应答。

        zcode 有两个人工请求方法：interaction/requestUserInput（提问类）与
        interaction/requestPermission（授权类），协议文档 §7.1.1 有完整清单。
        """
        if method == ZCODE_REQUEST_USER_INPUT:
            if self._decline_mode_switch and is_zcode_mode_switch_request(params):
                return self._auto_decline_mode_switch()
            request = normalize_zcode_user_input(params, self._human_gate.next_request_id())
            return await self._human_gate.await_decision(
                request,
                translate_zcode_user_input_answer,
                decline_zcode_user_input,
                turn_active=self._turn_active,
            )
        if method == ZCODE_REQUEST_PERMISSION:
            request = normalize_zcode_permission(params, self._human_gate.next_request_id())
            return await self._human_gate.await_decision(
                request,
                translate_zcode_permission_answer,
                decline_zcode_permission,
                turn_active=self._turn_active,
            )
        return _serve_zcode_builtin(
            method, params, self._builtin_path, self._home, self._cli_version
        )

    def _auto_decline_mode_switch(self) -> dict:
        """模式切换审批自动拒绝（--decline-mode-switch，协议文档 §7.1.1 的例外）。

        ExitPlanMode 是 zcode 从 plan 模式切到执行模式前的计划审批，与无人值守
        的自动化执行不符：命中识别条件时不生成 request_id、不挂起、不上报
        human_request 事件，直接按该方法的拒绝形态应答（与桌面客户端拒绝计划
        同一形态，decline_zcode_user_input 的返回值），agent 收到拒绝后按自己
        的路径继续。轨迹两条：baton 日志一行 + notice 事件一条（prompt 循环里
        取出上行；probe 调试模式同样生效）。
        """
        logger.info(
            "auto-declined a zcode mode-switch approval request (ExitPlanMode, --decline-mode-switch)"
        )
        self._pending_notices.append(
            {
                "severity": "info",
                "title": "Auto-declined mode-switch approval",
                "description": (
                    "zcode asked to leave plan mode (ExitPlanMode); the request was "
                    "auto-declined by the default --decline-mode-switch behavior, "
                    "and the agent continues on its own path."
                ),
            }
        )
        return {"action": "decline"}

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

    def resolve_human_request(
        self,
        request_id: object,
        action: object,
        choice: object,
        text: object,
        answers: object = None,
    ) -> bool:
        """执行 server 下发的人工请求决定（human_request_resolve 命令）。

        answers 是多问题请求的逐问答案（{choice, text} 对象数组）。返回 True
        表示找到了对应的挂起请求；False 表示找不到（迟到的决定，幂等回绝）。
        """
        resolved = self._human_gate.resolve(request_id, action, choice, text, answers)
        if resolved and self._no_response_watch is not None:
            # 决定送达即恢复计时（挂起期间 watch 已暂停，这里把决定当活动续表）
            self._no_response_watch.note_activity()
        return resolved

    # ---- 会话建立 ----

    async def _establish(self, launch: ZcodeLaunch, binding: Binding | None) -> None:
        """create（无 binding）/ resume（命中 binding）+ 事件流订阅。"""
        await self._push_account_config(launch)
        workspace = {"workspacePath": self._workdir, "workspaceKey": self._workdir}
        if binding is None or not binding.agent_session_id:
            result = await self._rpc.request(
                "session/create",
                {"workspace": workspace, "mode": DEFAULT_MODE},
            )
            session_info = result.get("session")
            self.agent_session_id = str(
                session_info.get("sessionId", "") if isinstance(session_info, dict) else ""
            )
            self.resumed = "new"
            self._create_result = result
        else:
            self.agent_session_id = binding.agent_session_id
            await self._rpc.request(
                "session/resume", {"sessionId": self.agent_session_id, "workspace": workspace}
            )
            self.resumed = "resume"
            # resume 应答与 create 同构（带 settings），供 thought_level 值域校验
            result = await self._rpc.request("session/read", {"sessionId": self.agent_session_id})
            self._create_result = result
            # resume 读到的当前标题：兜底上一个进程退出后才异步生成的标题
            # （titleUpdated 推送晚到时本进程收不到，靠下一次 resume 读回）。
            # 只取有信息量的来源（generated / custom）；first_input / default
            # 与 server 自己的截断派生重复，上报只会制造噪音。
            session_info = result.get("session")
            if isinstance(session_info, dict):
                title = str(session_info.get("title") or "")
                title_source = str(session_info.get("titleSource") or "")
                if title and title_source in ("generated", "custom"):
                    self._initial_title = {"title": title, "source": title_source}

        # 事件只经订阅流推送：订阅完成前不发 prompt（否则收不到任何事件）。
        # afterSeq 刻意省略——显式传值会让后端物化错过的重放窗口（全量事件
        # 日志），首次订阅不需要它。
        await self._rpc.request(
            "session/subscribe",
            {
                "sessionId": self.agent_session_id,
                "deliveryKind": "desktop-continuous",
                "includeSnapshot": False,
            },
        )

    async def _push_account_config(self, launch: ZcodeLaunch) -> None:
        """把账号 provider 快照推给后端（恢复桌面平齐，尽力而为）。

        headless 启动没有宿主推 provider/updateAccountConfig，所有账号 provider
        保持 entitled:false，账号模型从注册表消失（setModel 报「Provider
        Registry 中不存在 Model」）。推送实现在 account.push_account_config
        （metadata 主通道共用同一入口）：失败不阻断建会话；老 CLI 不认识该
        方法（-32601）是安静的空操作。
        """
        from baton.providers.zcode.account import push_account_config

        await push_account_config(
            self._rpc, launch.env.get(BUILTIN_PROVIDER_ENV), Path(_default_home())
        )

    async def apply_mode(self, agent: str) -> None:
        """切换执行模式（--agent，评审决策 11：在 session_started 上报前调用）。

        词表是固定五个值（协议不报可用列表）；未知值仍照发让后端裁决，
        后端拒绝 → StartupCheckError（启动自检失败，退出码 2）。
        """
        try:
            await self._rpc.request(
                "session/setMode", {"sessionId": self.agent_session_id, "mode": agent}
            )
        except RpcError as exc:
            known = ", ".join(MODE_VOCABULARY)
            raise StartupCheckError(
                f"agent is not accepted: {agent} is not in the list of agents available "
                f'in provider "zcode" ({known}); backend reason: {exc}'
            ) from exc

    async def _settle_model(self, thought_level: str | None, model: str | None = None) -> None:
        """绑定模型与档位（在 session_started 上报前调用）。

        三条路径：
        - 显式 --model（Issue #21）：以请求值为唯一候选走 session/setModel 降级梯子
          （值是 metadata models 条目的 id，provider_id/model_id 形态）；全部候选
          被拒时把原因写入 model_apply_error，不抛异常；
        - 会话已绑定模型（settings.model.current 非空）且未给 --model：仅在有
          --thought-level 时走 session/setThoughtLevel（原路径不变）；
        - 会话未绑定模型（真机 create 后的常见状态）且未给 --model：默认模型优先取会话应答
          的 settings.model.available 第一项（后端注册表验证过可用的清单，
          账号快照 push 之后才有内容），为空再回退磁盘模型清单；走
          session/setModel 降级梯子——首选档位（--thought-level）→ 不带档位 →
          逐个候选档位（对齐 zcode-acp 的 ladder 语义；声明了档位的模型必须
          带 options.reasoningLevel，否则后端拒绝）。

        全部候选被拒时把原因写入 model_apply_error / thought_level_apply_error，
        不抛异常——turn 会随后被后端以可读错误拒绝收尾。
        """
        if model:
            await self._apply_requested_model(model, thought_level)
            return
        current = self._current_model_ref()
        if current is not None:
            if thought_level:
                await self.apply_thought_level(thought_level)
            return

        candidates = self._available_models()
        if not candidates:
            from baton.providers.zcode.disk_models import _default_home, disk_models

            models, _ = disk_models(Path(_default_home()))
            candidates = [(m.provider_id, m.model_id, m.variants) for m in models]
        if not candidates:
            self.model_apply_error = (
                "model_apply_failed: the session has no model bound, and no model could be "
                "found from the backend or on disk (no provider/model rules found under "
                "the zcode data directory)"
            )
            return
        provider_id, model_id, variants = candidates[0]
        await self._set_model_ladder(provider_id, model_id, variants, thought_level, explicit=False)

    async def _apply_requested_model(self, model: str, thought_level: str | None) -> None:
        """显式 --model 的注入路径（Issue #21）：以请求值为唯一候选走 setModel 降级梯子。

        值取 metadata models 条目的 id（provider_id/model_id 形态）；无 "/" 前缀
        的形态无法寻址 provider，按结构化原因降级。档位梯子首选 --thought-level
        （给了的话），该模型声明了 variants 时逐个候选——全部候选被拒把原因写入
        model_apply_error，不抛异常。
        """
        provider_id, sep, model_id = model.rpartition("/")
        if not sep or not provider_id or not model_id:
            self.model_apply_error = f"model_apply_failed: the model id must look like provider_id/model_id; got: {model}"
            return
        variants: list[str] = []
        for pid, mid, levels in self._available_models():
            if pid == provider_id and mid == model_id:
                variants = levels
                break
        await self._set_model_ladder(provider_id, model_id, variants, thought_level, explicit=True)

    async def _set_model_ladder(
        self,
        provider_id: str,
        model_id: str,
        variants: list[str],
        thought_level: str | None,
        *,
        explicit: bool,
    ) -> None:
        """session/setModel 降级梯子（默认模型与显式 --model 共用的执行体）。

        候选序 = 首选档位（--thought-level）→ 不带档位 → 逐个候选档位；档位相关
        的拒绝换下一个候选继续，档位无关的失败立即终止。explicit=True（--model）
        时全部候选被拒把原因写入 model_apply_error；explicit=False（默认模型）时
        维持既有文案。用户显式指定的档位没能在梯子中生效时按设计 D4 降级上报
        thought_level_apply_error。
        """
        chosen_level: str | None = None
        last_error: Exception | None = None
        for attempt in _model_attempts(variants, thought_level):
            model: dict = {"providerId": provider_id, "modelId": model_id}
            if attempt is not None:
                model["options"] = {"reasoningLevel": attempt}
            try:
                await self._rpc.request(
                    "session/setModel",
                    {
                        "sessionId": self.agent_session_id,
                        "model": model,
                        "persistAsWorkspaceLastUsed": False,
                    },
                )
            except RpcError as exc:
                # 档位相关的拒绝换下一个候选继续；档位无关的失败立即终止
                if "reasoning level" not in str(exc).lower():
                    last_error = exc
                    break
                last_error = exc
                continue
            chosen_level = attempt
            break

        if chosen_level is None and last_error is not None:
            if explicit:
                self.model_apply_error = f"model_apply_failed: model {provider_id}/{model_id} was rejected ({last_error})"
            else:
                self.model_apply_error = (
                    f"model_apply_failed: the default model {provider_id}/{model_id} "
                    f"was rejected ({last_error})"
                )
        if thought_level and thought_level != chosen_level:
            # 用户显式指定的档位没能在梯子中生效：按设计 D4 降级上报
            suffix = f" (effective: {chosen_level})" if chosen_level else " (not applied)"
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: the level {thought_level} was not accepted{suffix}"
            )

    def _available_models(self) -> list[tuple[str, str, list[str]]]:
        """会话应答 settings.model.available 的可用模型（providerId, modelId, 档位）。"""
        settings = self._create_result.get("settings")
        if not isinstance(settings, dict):
            return []
        model = settings.get("model")
        if not isinstance(model, dict):
            return []
        available = model.get("available")
        if not isinstance(available, list):
            return []
        result: list[tuple[str, str, list[str]]] = []
        for item in available:
            if not isinstance(item, dict):
                continue
            ref = item.get("ref")
            if not isinstance(ref, dict):
                continue
            provider_id = ref.get("providerId")
            model_id = ref.get("modelId")
            if not isinstance(provider_id, str) or not provider_id:
                continue
            if not isinstance(model_id, str) or not model_id:
                continue
            levels: list[str] = []
            reasoning = item.get("reasoning")
            if isinstance(reasoning, dict) and isinstance(reasoning.get("levels"), list):
                levels = [
                    str(level.get("value"))
                    for level in reasoning["levels"]
                    if isinstance(level, dict) and level.get("value") is not None
                ]
            result.append((provider_id, model_id, levels))
        return result

    def _current_model_ref(self) -> dict | None:
        """会话已绑定的模型 {providerId, modelId}；未绑定返回 None。"""
        settings = self._create_result.get("settings")
        if not isinstance(settings, dict):
            return None
        model = settings.get("model")
        if not isinstance(model, dict):
            return None
        current = model.get("current")
        if not isinstance(current, dict):
            return None
        if not isinstance(current.get("providerId"), str):
            return None
        if not isinstance(current.get("modelId"), str):
            return None
        return current

    async def apply_thought_level(self, thought_level: str) -> None:
        """设置推理力度档位（设计 D1 / D4 / D5；会话已绑定模型时的路径）。

        值域校验用 create / read 应答的 settings.model.available（当前模型条目
        的 reasoning.levels）。降级不抛异常（与 --agent 刻意不对称）：
        ① 应答里没有可用模型；② 值不在该模型档位列表；③ 后端拒绝设置。
        三种情形都把结构化原因写入 self.thought_level_apply_error 后返回，
        turn 继续执行；传输层死亡（ConnectionError）不在捕获范围，仍向上抛。
        """
        values = self._thought_level_values()
        if values is not None and thought_level not in values:
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: the level {thought_level} is not in the list "
                f"of available values (available: {', '.join(values)})"
            )
            return
        try:
            await self._rpc.request(
                "session/setThoughtLevel",
                {"sessionId": self.agent_session_id, "thoughtLevel": thought_level},
            )
        except RpcError as exc:
            suffix = f" (available: {', '.join(values)})" if values is not None else ""
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: the backend rejected the setting ({exc}){suffix}"
            )

    def _thought_level_values(self) -> list[str] | None:
        """当前模型的档位值域；应答缺模型信息时返回 None（跳过预检，直接下发）。"""
        settings = self._create_result.get("settings")
        if not isinstance(settings, dict):
            return None
        model = settings.get("model")
        if not isinstance(model, dict):
            return None
        current = model.get("current")
        if not isinstance(current, dict):
            return None
        provider_id = current.get("providerId")
        model_id = current.get("modelId")
        available = model.get("available")
        if not isinstance(available, list):
            return None
        for item in available:
            if not isinstance(item, dict):
                continue
            ref = item.get("ref")
            if not isinstance(ref, dict):
                continue
            if ref.get("providerId") != provider_id or ref.get("modelId") != model_id:
                continue
            reasoning = item.get("reasoning")
            if not isinstance(reasoning, dict):
                return None
            levels = reasoning.get("levels")
            if not isinstance(levels, list):
                return None
            return [
                str(level.get("value"))
                for level in levels
                if isinstance(level, dict) and level.get("value") is not None
            ]
        return None

    # ---- 属性 ----

    @property
    def fidelity(self) -> str:
        """保真度静态标定：catalog missing 非空即 partial（标定逻辑归 catalog）。"""
        return fidelity_of(self._entry)

    @property
    def agent_info(self) -> ZcodeAgentInfo:
        return self._agent_info

    @property
    def baton_instance(self) -> str:
        return self._baton_instance

    def initial_title(self) -> dict | None:
        """resume 读到的会话标题（{"title", "source"}），无可上报时 None。

        zcode 专属能力（app.py 按鸭子类型取用，其余 provider 没有此方法）：
        generated 标题常在本进程退出后才异步生成，靠下一次 resume 的
        session/read 兜底读回。
        """
        return self._initial_title

    # ---- turn 执行 ----

    async def prompt(self, turn: TurnContext, blocks: list[dict]):
        """执行一个 turn，产出归一化事件流。

        事件顺序：turn_started → message_chunk / tool_call / usage… → turn_finished。
        终态判据是事件流的 turn.completed / turn.failed（session/send 应答只是
        接受确认）；agent 崩溃或 send 被拒时：error + 合成 turn_finished(error)。
        """
        normalizer = Normalizer(
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
            workdir=self._workdir,
            # 子代理归属（tool.updated 的 source/agentId → _meta）经补丁翻译，
            # 与 opencode 的 _meta 私有信号同一条通道
            patch=ZcodePatch(),
        )
        # 未决去重的键要用到 session id：同一进程内固定，绑定一次即可（Issue #106 恢复）
        self._human_gate.bind_session(turn.session_id)
        content, dropped = _content_from_blocks(blocks)
        for block_type in dropped:
            self._rpc.transport.stderr_tail.append(
                f"[baton:dropped-block] zcode does not support {block_type} blocks yet; skipped"
            )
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

        translator = ZcodeEventTranslator()
        started = time.monotonic()
        stop_reason: str | None = None
        failure: Exception | None = None
        turn_usage: dict | None = None
        terminal: TurnOutcome | None = None
        self._turn_active = True
        # 无响应双计时（Issue #278）：一个 turn 一个 watch；挂到 self 上，
        # 人工请求决定送达时据此续表
        watch = NoResponseWatch(self._no_response)
        self._no_response_watch = watch
        send_task = asyncio.create_task(
            self._rpc.request(
                "session/send", {"sessionId": self.agent_session_id, "content": content}
            )
        )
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
                # 单一取帧路径：队列有帧取帧（不等待），空则等一小会儿；
                # 取到的帧必须处理——丢弃会让事件流缺帧
                if self._queue.empty():
                    # 退出判据：终态事件 + 接受确认已完成；或连接已断
                    # （zcode 的 send 应答只是接受确认，可能早于终态很久返回，
                    # 进程死后终态永远不会来，必须按连接丢失收尾而不是空等）
                    if terminal is not None and (send_task.done() or self._rpc.closed):
                        break
                    if send_task.done():
                        try:
                            send_task.result()
                        except (RpcError, ConnectionError) as exc:
                            failure = exc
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
                method, params = frame
                if method != "session/event":
                    continue
                outcome = translator.handle(params)
                for update in outcome.updates:
                    for event in normalizer.handle_update(update, turn):
                        yield event
                        # agent 中途自行结束提问的识别（协议文档 §7.1.5 的轮次
                        # 中途形态，Issue #66）：AskUserQuestion 工具调用到达
                        # 终态而对应提问仍挂起 → 关闭**全部**同批挂起项（含
                        # 未决去重共用的重发条目，Issue #106）并上报
                        # human_request_closed，server 据此撤掉等待态（否则
                        # 界面会一直显示等待作答，迟到的答案被 agent 丢弃）。
                        closed_batch = self._close_self_resolved_question(event)
                        if closed_batch:
                            yield self._human_request_closed_event(closed_batch[0], turn)
                if outcome.turn is not None and outcome.turn.done:
                    terminal = outcome.turn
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
            if not send_task.done():
                send_task.cancel()

        duration_ms = int((time.monotonic() - started) * 1000)
        normalizer.end_turn()

        if terminal is not None:
            stop_reason = terminal.stop_reason or _STOP_ERROR
            turn_usage = terminal.usage
            if terminal.failed:
                yield self._error_event(
                    turn,
                    code="agent_turn_failed",
                    message=terminal.error_message or "zcode turn failed",
                    recoverable=False,
                )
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
            # "size"?, "cost"?}：input / output / cache_read / cache_write /
            # reasoning_output 取 turn.completed 的计费级 usage（zcode 3.15.3
            # 实测携带 inputTokens / outputTokens / cacheReadTokens /
            # cacheWriteTokens / reasoningTokens 等，先经
            # _canonical_turn_usage 减掉缓存读取与推理输出对齐统一口径），
            # used / size 取会话期间最后一条
            # usage_update（session.updated 的累计汇总），cost 无数据不出键
            "usage": build_turn_usage(
                _canonical_turn_usage(turn_usage), normalizer.last_usage_update()
            ),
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

    async def cancel(self) -> None:
        """取消在途 turn：session/stop 通知（后端应以 cancelled 收尾本 turn）。"""
        if self._closed:
            return
        await self._rpc.notify("session/stop", {"sessionId": self.agent_session_id})

    def kill_child(self) -> None:
        """同步立即终止 agent 子进程（父死路径专用，无优雅窗口）。

        委托 transport（Process.kill 同步可用）；spawn 时的 PDEATHSIG 作内核级
        异常保护。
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

        zcode 的人工请求载荷没有子代理信号（事件方向有——tool.updated 的
        source/agentId，见 events 翻译层；请求方向实测未见）：subagent 如实
        保持 None，不做假归属。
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

    def _close_self_resolved_question(self, event: BatonEvent) -> list[HumanRequest]:
        """提问被 agent 自行结束的识别：挂起中的提问请求 + AskUserQuestion 工具调用到达终态。

        zcode 的请求没有底层工具调用标识，按事件顺序关联：提问类请求总是先于
        它的工具调用终态帧上报，挂起期间遇到该工具调用的终态即视为该批请求
        已被放弃，关闭**全部**挂起提问（重试放弃时未决去重共用挂起的全部
        重发条目一起关，Issue #106——只关最早一条会让其余条目永久无响应、
        turn 卡死）。同一轮并发多批不同提问的极端场景也一并关闭（协议文档
        §7.1.5 的已知局限，正常流程不会出现）。正常应答路径的工具收尾走到
        这里时挂起早已结束，安静返回空列表。
        """
        if not self._human_gate.waiting or event.event != EVENT_TOOL_CALL:
            return []
        if event.data.get("title") != "AskUserQuestion":
            return []
        if event.data.get("status") not in (
            TOOL_STATUS_COMPLETED,
            TOOL_STATUS_FAILED,
            TOOL_STATUS_CANCELLED,
        ):
            return []
        return self._human_gate.close_all_self_resolved()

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


def _content_from_blocks(blocks: list[dict]) -> tuple[str, list[str]]:
    """prompt 块 → 纯文本 content（zcode 的 session/send 只收字符串）。

    text 块按顺序以空行拼接；其余块类型（image / resource_link 等）本阶段
    不支持，返回类型名列表供调用方记排障尾巴（对应 catalog missing 的
    image_prompt）。
    """
    parts: list[str] = []
    dropped: list[str] = []
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text", ""))
            if text.strip():
                parts.append(text)
        else:
            dropped.append(str(block.get("type")) if isinstance(block, dict) else "non-dict block")
    return "\n\n".join(parts), dropped
