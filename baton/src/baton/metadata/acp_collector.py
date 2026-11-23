"""ACP 主通道采集器（设计文档 §4.7.1）。

metadata 没有 turn / binding / 归一化语义，直接组装协议层三件套
（AgentTransport + RpcConnection + handshake），完整序列：

    spawn（cwd 与 session/new 的 cwd 一致，§4.4）
    → initialize（默认 10s 超时，提炼 agentInfo）
    → session/new（默认 10s 超时；available_commands_update 通知先于应答
      到达——读循环回调天然支持乱序，通知独立收集、不等待、不丢弃；
      应答后仍无通知时再等一个短暂窗口，兼容 kimi 这类应答后才发通知
      的 agent，设计 D5）
    → 解析 configOptions：category=model 的 select 选项 → models
      （currentValue 为默认）；category=mode 的 select 选项 → primary agents
      （currentValue 为默认 mode 标记）；category=thought_level 的 select
      选项 → 推理力度档位（currentValue 标默认档，设计 D6）。
      skills 无 ACP 来源，恒为空列表。
    → session/close（尽力而为）→ 关进程（跑完即回收，不留孤儿）

任何一步失败（spawn 失败 / 超时 / 错误应答）抛 MetadataCollectError，
主通道失败的退出码语义由命令编排层处理。

数据归一：wire 上来的 name / description 一律压成单行——描述含换行会
破坏人类可读格式的按行渲染（M1 审阅意见）。
"""

from __future__ import annotations

import asyncio
import contextlib

from baton.catalog import ProviderEntry
from baton.metadata.collector import MetadataCollectError
from baton.metadata.model import (
    AGENT_KIND_PRIMARY,
    AgentEntry,
    ChannelResult,
    CommandEntry,
    ModelEntry,
    ThoughtLevelEntry,
    normalize_text,
)
from baton.providers.acp.handshake import extract_agent_info, request_initialize
from baton.providers.acp.rpc import RpcConnection, RpcError
from baton.providers.acp.transport import AgentTransport

CHANNEL_ACP = "acp"

# 各步骤默认超时（秒）：对齐 run 链路对 agent 启动的容忍度（设计文档 §4.7.1）
DEFAULT_TIMEOUT_SECONDS = 10.0
# session/close 的收尾窗口：数据已拿全，关会话失败不影响采集结果
_CLOSE_TIMEOUT_SECONDS = 2.0
# 应答后命令通知的等待窗口（秒，设计 D5）：实测 kimi 的
# available_commands_update 在 session/new 应答之后 1 秒内才到，按现状会漏采。
# 应答拿到后若还没收到任何命令通知，就等这么久再收尾——读循环仍在跑，
# 期间到达的通知自然进列表；睡满即止，不无限等。应答前已收到通知的
# provider（opencode）不进等待，零代价。对从不发命令通知的 agent，
# 每次采集固定多等这么久，属既定代价。
COMMAND_NOTIFICATION_GRACE_SECONDS = 1.5


class AcpMetadataCollector:
    """ACP 主通道：spawn agent → initialize → session/new → 解析能力。"""

    channel = CHANNEL_ACP

    def __init__(
        self, entry: ProviderEntry, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    ) -> None:
        self._entry = entry
        self._timeout_seconds = timeout_seconds
        self._transport: AgentTransport | None = None

    @property
    def transport(self) -> AgentTransport | None:
        """最近一次 collect 的传输层（测试收尾断言进程回收用）。"""
        return self._transport

    async def collect(self, cwd: str) -> ChannelResult:
        """采集一个视角目录下的能力（cwd 同时用于 spawn 与 session/new）。"""
        command_updates: list[dict] = []

        def on_notification(method: str, params: dict) -> None:
            # 通知先于 session/new 应答到达（§3.2.1 实测时间线）：读循环回调
            # 独立收集，不等应答；只截获 available_commands_update，其余丢弃。
            if method != "session/update":
                return
            update = params.get("update")
            if (
                isinstance(update, dict)
                and update.get("sessionUpdate") == "available_commands_update"
            ):
                command_updates.append(update)

        transport = AgentTransport(
            command=self._entry.command,
            # cursor 的条目 args 是 run 通道（print stream-json）的参数；采集
            # 通道按声明取 ACP 子命令 argv，未声明时维持既有行为（用 args）
            args=list(getattr(self._entry, "metadata_acp_args", None) or self._entry.args),
            cwd=cwd,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
        )
        self._transport = transport
        rpc = RpcConnection(
            transport=transport,
            notification_handler=on_notification,
            server_request_handler=None,
        )
        session_id: str | None = None
        try:
            await rpc.start()
            raw_init = await asyncio.wait_for(
                request_initialize(rpc), timeout=self._timeout_seconds
            )
            agent_info = extract_agent_info(raw_init)
            # 声明式 authenticate（cursor 必经：不认证 session/new 报 -32000）。
            # 只有条目显式声明 auth_method 才发——kimi 的 initialize 应答也带
            # authMethods（login / terminal 型），但它从不 authenticate 也能
            # 工作，按应答自动注入会扰动 kimi。
            auth_method = getattr(self._entry, "auth_method", None)
            if auth_method:
                await asyncio.wait_for(
                    rpc.request("authenticate", {"methodId": auth_method}),
                    timeout=self._timeout_seconds,
                )
            result = await asyncio.wait_for(
                rpc.request("session/new", {"cwd": cwd, "mcpServers": []}),
                timeout=self._timeout_seconds,
            )
            session_id = str(result.get("sessionId") or "")
            if not command_updates:
                # 应答后才发命令通知的 agent（kimi 实测时序）：给一个短暂
                # 等待窗口。读循环由传输层后台任务驱动，睡眠期间到达的
                # 通知会照常进 command_updates；睡满即止，不无限等。
                await asyncio.sleep(COMMAND_NOTIFICATION_GRACE_SECONDS)
        except (RpcError, ConnectionError, OSError, TimeoutError) as exc:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"ACP primary channel failed: {exc}"
            ) from exc
        finally:
            await _close(rpc, session_id)

        models, agents, thought_levels = _parse_config_options(result.get("configOptions"))
        return ChannelResult(
            channel=self.channel,
            models=models,
            agents=agents,
            commands=self._parse_commands(command_updates),
            thought_levels=thought_levels,
            agent_name=agent_info.agent_name,
            agent_version=agent_info.agent_version,
        )

    def _parse_commands(self, command_updates: list[dict]) -> list[CommandEntry]:
        """Parse ACP command notifications.

        Provider-specific ACP collectors may override this classification hook
        without changing the generic ACP collection sequence.
        """
        return _parse_commands(command_updates)


async def _close(rpc: RpcConnection, session_id: str | None) -> None:
    """session/close 尽力而为，随后关进程。数据已拿全，收尾失败不影响结果。"""
    if session_id:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(
                rpc.request("session/close", {"sessionId": session_id}),
                timeout=_CLOSE_TIMEOUT_SECONDS,
            )
    await rpc.close()


def _parse_config_options(
    config_options: object,
) -> tuple[list[ModelEntry], list[AgentEntry], list[ThoughtLevelEntry]]:
    """解析 session/new 应答的 configOptions（§3.2.1）。

    category=model 的 select 选项 → models（currentValue 为默认模型）；
    category=mode 的 select 选项 → primary agents（currentValue 为默认 mode）；
    category=thought_level 的 select 选项 → 推理力度档位（currentValue 标默认档，
    反映采集会话缺省模型的档位选择器，设计 D6）。
    其余类别与畸形条目一律忽略，不让脏数据炸采集。
    """
    models: list[ModelEntry] = []
    agents: list[AgentEntry] = []
    thought_levels: list[ThoughtLevelEntry] = []
    if not isinstance(config_options, list):
        return models, agents, thought_levels
    for group in config_options:
        if not isinstance(group, dict):
            continue
        category = group.get("category")
        if category not in ("model", "mode", "thought_level"):
            continue
        options = group.get("options")
        if not isinstance(options, list):
            continue
        current_value = group.get("currentValue")
        for item in options:
            if not isinstance(item, dict):
                continue
            value = item.get("value")
            if not isinstance(value, str) or not value:
                continue
            is_default = value == current_value
            raw_name = item.get("name")
            name = (
                normalize_text(raw_name) if isinstance(raw_name, str) and raw_name.strip() else ""
            )
            if category == "model":
                provider_id, _, model_id = value.rpartition("/")
                models.append(
                    ModelEntry(
                        id=value,
                        provider_id=provider_id or value,
                        model_id=model_id or value,
                        name=name or model_id or value,
                        default=is_default,
                    )
                )
            elif category == "thought_level":
                thought_levels.append(
                    ThoughtLevelEntry(value=value, name=name or value, default=is_default)
                )
            else:
                raw_description = item.get("description")
                agents.append(
                    AgentEntry(
                        id=value,
                        name=name or value,
                        kind=AGENT_KIND_PRIMARY,
                        description=normalize_text(raw_description)
                        if isinstance(raw_description, str)
                        else "",
                        # 只有默认 mode 带标记；其余 None = 无标记，JSON 里省略该键
                        default=True if is_default else None,
                    )
                )
    return models, agents, thought_levels


def _parse_commands(command_updates: list[dict]) -> list[CommandEntry]:
    """解析累计的 available_commands_update 通知（可能多条，合并层按 name 去重）。

    命令列表字段两种实测形态都认：opencode 用 `commands`，kimi 用 ACP
    规范字段 `availableCommands`（2026-10-20 真机验证发现，漏采回修）。
    """
    commands: list[CommandEntry] = []
    for update in command_updates:
        if not isinstance(update, dict):
            continue
        items = update.get("commands")
        if not isinstance(items, list):
            items = update.get("availableCommands")
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            raw_name = item.get("name")
            if not isinstance(raw_name, str) or not raw_name:
                continue
            raw_description = item.get("description")
            commands.append(
                CommandEntry(
                    # name 也过公共归一（§4.7.6：command 的 name 不豁免）
                    name=normalize_text(raw_name),
                    description=normalize_text(raw_description)
                    if isinstance(raw_description, str)
                    else "",
                )
            )
    return commands
