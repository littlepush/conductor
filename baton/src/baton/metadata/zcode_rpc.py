"""zcode 主通道采集器：spawn app-server → 推账号快照 → session/create → 解析 settings。

metadata 没有 turn / 事件流语义，只取 session/create 应答里自带的 settings
快照（对齐 zcode 的权威数据源——模型清单与档位值域随会话的模型配置走）：

    spawn（启动链路解析出的 argv + 环境变量；cwd 与 workspacePath 一致，§4.4）
    → 推账号快照 provider/updateAccountConfig（account.push_account_config，
                      与 run 链路共用；headless 启动没有桌面宿主推送，不推的
                      话 account:* 供应商全部 entitled:false，账号模型不会
                      出现在 settings.model.available 里；尽力而为，老 CLI
                      回 -32601 时安静跳过，create 照常进行）
    → session/create（workspace 指向采集视角目录，mode=yolo）
    → 解析 settings：
        model.available[]  → models（ref.providerId/modelId；当前 ref 为默认；
                             reasoning.levels 为该模型的档位 variants）
        当前模型的 reasoning.levels → thought_levels（defaultLevel 或
                             settings.thoughtLevel.current 标默认档）
        mode 词表（适配层持有的 plan/build/edit/guarded/yolo）→ primary agents
                             （settings.mode.current 为默认 mode 标记）
        skills / commands  无 RPC 来源，恒为空（由 zcode-fs 补充通道承担）
    → 关进程（跑完即回收，不留孤儿）

模型清单的权威来源是这里（账号快照推送生效后的 create 应答）；推送未生效
时 available 为空，models 输出为空并如实 warning，不由磁盘静态目录虚报。
任何一步失败（spawn 失败 / 超时 / 错误应答）抛 MetadataCollectError，
主通道失败的退出码语义由命令编排层处理。所有展示文本字段过公共归一函数
normalize_text（§4.7.6）；apiKey / baseURL 等敏感字段不进输出（裁剪原则）。
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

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
from baton.providers.acp.rpc import RpcConnection, RpcError
from baton.providers.acp.transport import AgentTransport
from baton.providers.zcode.account import push_account_config
from baton.providers.zcode.disk_models import _default_home
from baton.providers.zcode.modes import DEFAULT_MODE, MODE_VOCABULARY, mode_display
from baton.providers.zcode.resolve import BUILTIN_PROVIDER_ENV, ZcodeLaunch, resolve_launch

CHANNEL_ZCODE_RPC = "zcode-rpc"

# 各步骤默认超时（秒）：对齐 run 链路对 agent 启动的容忍度
DEFAULT_TIMEOUT_SECONDS = 10.0

# 推送实现签名：（rpc, builtin 表注入路径, zcode home）→ 是否推送成功
AccountPusher = Callable[[RpcConnection, str | None, Path], Awaitable[bool]]

# settings.model.available 为空时的如实说明（推送未生效 / 本机确实无可用模型）
_EMPTY_MODELS_WARNING = (
    "model list is empty: the account snapshot push did not take effect, "
    "or this machine has no usable models (no logged-in plan and no "
    "third-party provider)"
)


class ZcodeRpcCollector:
    """zcode 主通道：spawn app-server → 推账号快照 → session/create → 解析 settings。"""

    channel = CHANNEL_ZCODE_RPC

    def __init__(
        self,
        entry: ProviderEntry,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        launch_resolver: object | None = None,
        account_pusher: AccountPusher | None = None,
    ) -> None:
        self._entry = entry
        self._timeout_seconds = timeout_seconds
        # 启动链路解析器（测试注入假后端时替换，生产用模块实现）
        self._launch_resolver = launch_resolver if launch_resolver is not None else resolve_launch
        # 账号快照推送实现（测试注入假推送时替换，生产用 account 模块实现，
        # 不读真机磁盘、行为确定）
        self._account_pusher = account_pusher if account_pusher is not None else push_account_config

    async def collect(self, cwd: str) -> ChannelResult:
        """采集一个视角目录下的能力（cwd 同时用于 spawn 与 workspace）。"""
        launch: ZcodeLaunch = self._launch_resolver()  # type: ignore[assignment]
        builtin_path = launch.env.get(BUILTIN_PROVIDER_ENV)
        home = Path(_default_home())
        transport = AgentTransport(
            command=launch.argv[0],
            args=launch.argv[1:],
            cwd=cwd,
            env=launch.env or None,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
        )
        rpc = RpcConnection(
            transport=transport,
            notification_handler=lambda method, params: None,
            server_request_handler=None,
            omit_jsonrpc=True,
        )
        try:
            await rpc.start()
            # 推账号快照（尽力而为）：必须在 create 之前——后端在 create 时
            # 按注册表构建 settings.model.available，迟到推不进本次应答。
            # 推送被拒 / 无可推内容都安静跳过，create 照常进行。
            await asyncio.wait_for(
                self._account_pusher(rpc, builtin_path, home),
                timeout=self._timeout_seconds,
            )
            result = await asyncio.wait_for(
                rpc.request(
                    "session/create",
                    {
                        "workspace": {"workspacePath": cwd, "workspaceKey": cwd},
                        "mode": DEFAULT_MODE,
                    },
                ),
                timeout=self._timeout_seconds,
            )
        except (RpcError, ConnectionError, OSError, TimeoutError) as exc:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"zcode primary channel failed: {exc}"
            ) from exc
        finally:
            await rpc.close()

        settings = result.get("settings") if isinstance(result, dict) else None
        models, thought_levels = _parse_models(settings)
        return ChannelResult(
            channel=self.channel,
            models=models,
            agents=_parse_agents(settings),
            commands=_parse_slash_commands(
                result.get("slashCommands") if isinstance(result, dict) else None
            ),
            thought_levels=thought_levels,
            agent_name="zcode",
            # 推送生效时 create 应答即真实清单；为空说明推送未生效或本机
            # 确实没有可用模型（无登录套餐且无第三方 provider），如实警告、
            # 不由磁盘静态目录虚报（Issue #38）。
            warnings=[] if isinstance(models, list) and models else [_EMPTY_MODELS_WARNING],
        )


# ---- settings 解析（纯函数，可穷举单测）----


def _parse_models(settings: object) -> tuple[list[ModelEntry], list[ThoughtLevelEntry]]:
    """settings.model.available → models（含 variants）；当前模型档位 → thought_levels。"""
    models: list[ModelEntry] = []
    thought_levels: list[ThoughtLevelEntry] = []
    if not isinstance(settings, dict):
        return models, thought_levels
    model = settings.get("model")
    if not isinstance(model, dict):
        return models, thought_levels
    current = model.get("current")
    current_ref = (
        (current.get("providerId"), current.get("modelId")) if isinstance(current, dict) else None
    )
    available = model.get("available")
    if not isinstance(available, list):
        return models, thought_levels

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
        reasoning = item.get("reasoning")
        levels: list[str] = []
        default_level = ""
        if isinstance(reasoning, dict):
            default_level = (
                reasoning.get("defaultLevel")
                if isinstance(reasoning.get("defaultLevel"), str)
                else ""
            )
            raw_levels = reasoning.get("levels")
            if isinstance(raw_levels, list):
                for level in raw_levels:
                    if (
                        isinstance(level, dict)
                        and isinstance(level.get("value"), str)
                        and level["value"]
                    ):
                        levels.append(level["value"])
        models.append(
            ModelEntry(
                id=f"{provider_id}/{model_id}",
                provider_id=provider_id,
                model_id=model_id,
                name=model_id,
                variants=levels,
                default=bool(current_ref and current_ref == (provider_id, model_id)),
            )
        )
        # 档位词表取当前模型（档位选择器随模型走，设计 D6 同源语义）
        if current_ref and current_ref == (provider_id, model_id) and levels:
            thought_current = settings.get("thoughtLevel")
            thought_current_value = (
                thought_current.get("current")
                if isinstance(thought_current, dict)
                and isinstance(thought_current.get("current"), str)
                else ""
            )
            for value in levels:
                thought_levels.append(
                    ThoughtLevelEntry(
                        value=value,
                        name=value,
                        default=value in (default_level, thought_current_value),
                    )
                )
    return models, thought_levels


def _parse_agents(settings: object) -> list[AgentEntry]:
    """mode 词表 → primary agents（settings.mode.current 为默认标记）。"""
    current_mode = ""
    if isinstance(settings, dict):
        mode = settings.get("mode")
        if isinstance(mode, dict) and isinstance(mode.get("current"), str):
            current_mode = mode["current"]
    return [
        AgentEntry(
            id=mode_id,
            name=mode_display(mode_id),
            kind=AGENT_KIND_PRIMARY,
            description="",
            default=True if mode_id == current_mode else None,
        )
        for mode_id in MODE_VOCABULARY
    ]


def _parse_slash_commands(items: object) -> list[CommandEntry]:
    """create 应答的 slashCommands → commands（name / description，inputHint 丢弃）。"""
    commands: list[CommandEntry] = []
    if not isinstance(items, list):
        return commands
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_name = item.get("name")
        if not isinstance(raw_name, str) or not raw_name:
            continue
        raw_description = item.get("description")
        commands.append(
            CommandEntry(
                name=normalize_text(raw_name),
                description=normalize_text(raw_description)
                if isinstance(raw_description, str)
                else "",
            )
        )
    return commands
