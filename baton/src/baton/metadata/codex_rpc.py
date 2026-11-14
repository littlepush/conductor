"""codex 主通道采集器：spawn app-server → initialize → model/list + skills/list。

metadata 没有 turn / 事件流语义，只取两个只读方法（对齐 codex 的权威数据源
——模型清单与档位值域随账号配置走，协议自带分页；skills 按 cwd 作用域扫描）：

    spawn（三层解析出的 codex 路径 + `app-server`；cwd = 采集视角目录，§4.4）
    → initialize（clientInfo；应答带 userAgent / codexHome）
    → initialized 通知
    → model/list（分页 cursor 翻完）：
        data[].id            → models（id 即 model_id；provider_id 用
                               "openai" 固定值——codex 的模型都出自 OpenAI
                               侧账号体系，协议条目没有 provider 维度）
        当前默认模型（isDefault）的 supportedReasoningEfforts → thought_levels
                             （defaultReasoningEffort 标默认档）
    → skills/list（cwds = [采集视角目录]）：
        data[].skills[]      → skills（name / description）
    → 关进程（跑完即回收，不留孤儿）

不建会话（不调 thread/start）：model/list 与 skills/list 都是线程无关的只读
方法，采集零副作用；agents / commands 无对应来源（codex 没有 mode / agent
词表，斜杠命令不走 app-server），如实为空。
任何一步失败（spawn 失败 / 超时 / 错误应答）抛 MetadataCollectError，
主通道失败的退出码语义由命令编排层处理。所有展示文本字段过公共归一函数
normalize_text（§4.7.6）；凭据 / 费率等敏感字段不进输出（裁剪原则）。
"""

from __future__ import annotations

import asyncio

from baton.catalog import ProviderEntry, provider_binary_error, resolve_provider_binary
from baton.metadata.collector import MetadataCollectError
from baton.metadata.model import (
    ChannelResult,
    ModelEntry,
    SkillEntry,
    ThoughtLevelEntry,
    normalize_text,
)
from baton.providers.acp.rpc import RpcConnection, RpcError
from baton.providers.acp.transport import AgentTransport

CHANNEL_CODEX_RPC = "codex-rpc"

# 各步骤默认超时（秒）：对齐 run 链路对 agent 启动的容忍度
DEFAULT_TIMEOUT_SECONDS = 10.0

# model id 的固定 provider 前缀（models 条目的 id 约定是 provider_id/model_id；
# codex 协议条目没有 provider 维度，账号体系即 OpenAI 侧）
CODEX_PROVIDER_ID = "openai"

# skills/list 应答按 cwd 分组（data[]{cwd, skills[]}）；单视角采集只取
# 与请求 cwd 相同（或唯一）的分组
_SKILLS_PAGE_LIMIT = 100


class CodexRpcCollector:
    """codex 主通道：spawn app-server → initialize → model/list + skills/list。"""

    channel = CHANNEL_CODEX_RPC

    def __init__(
        self, entry: ProviderEntry, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    ) -> None:
        self._entry = entry
        self._timeout_seconds = timeout_seconds

    async def collect(self, cwd: str) -> ChannelResult:
        """采集一个视角目录下的能力（cwd 同时用于 spawn 与 skills 作用域）。"""
        resolution = resolve_provider_binary(self._entry)
        if not resolution.path:
            raise MetadataCollectError(
                self.channel,
                "agent_start_failed",
                provider_binary_error(self._entry, resolution),
            )
        transport = AgentTransport(
            command=resolution.path,
            args=list(self._entry.args),
            cwd=cwd,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
        )
        rpc = RpcConnection(
            transport=transport,
            notification_handler=lambda method, params: None,
            server_request_handler=None,
        )
        try:
            await rpc.start()
            init_result = await asyncio.wait_for(
                rpc.request(
                    "initialize",
                    {
                        "clientInfo": {
                            "name": "baton",
                            "title": "baton",
                            "version": _baton_version(),
                        }
                    },
                ),
                timeout=self._timeout_seconds,
            )
            await rpc.notify("initialized", {})
            models, thought_levels = await self._collect_models(rpc)
            skills = await self._collect_skills(rpc, cwd)
        except (RpcError, ConnectionError, OSError, TimeoutError) as exc:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"codex primary channel failed: {exc}"
            ) from exc
        finally:
            await rpc.close()

        return ChannelResult(
            channel=self.channel,
            models=models,
            skills=skills,
            thought_levels=thought_levels,
            agent_name="codex",
            agent_version=_user_agent_version(init_result),
            warnings=(
                []
                if models
                else [
                    "model list is empty: model/list returned no data "
                    "(not logged in or no models available)"
                ]
            ),
        )

    async def _collect_models(
        self, rpc: RpcConnection
    ) -> tuple[list[ModelEntry], list[ThoughtLevelEntry]]:
        """model/list 分页翻完 → models（variants 带各自档位）+ thought_levels
        （当前默认模型的档位词表）。"""
        models: list[ModelEntry] = []
        thought_levels: list[ThoughtLevelEntry] = []
        cursor: str | None = None
        for _ in range(_MAX_MODEL_PAGES):
            params: dict = {}
            if cursor:
                params["cursor"] = cursor
            result = await asyncio.wait_for(
                rpc.request("model/list", params), timeout=self._timeout_seconds
            )
            data = result.get("data") if isinstance(result, dict) else None
            if isinstance(data, list):
                for item in data:
                    entry = _parse_model(item)
                    if entry is not None:
                        models.append(entry)
                    levels = _parse_efforts(item)
                    if levels is not None and not thought_levels:
                        thought_levels = levels
            next_cursor = result.get("nextCursor") if isinstance(result, dict) else None
            if not isinstance(next_cursor, str) or not next_cursor:
                break
            cursor = next_cursor
        return models, thought_levels

    async def _collect_skills(self, rpc: RpcConnection, cwd: str) -> list[SkillEntry]:
        """skills/list → skills（按采集视角 cwd 分组取用）。"""
        result = await asyncio.wait_for(
            rpc.request("skills/list", {"cwds": [cwd]}), timeout=self._timeout_seconds
        )
        skills: list[SkillEntry] = []
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, list):
            return skills
        for group in data:
            if not isinstance(group, dict):
                continue
            group_cwd = group.get("cwd")
            if isinstance(group_cwd, str) and group_cwd and group_cwd != cwd and len(data) > 1:
                continue
            items = group.get("skills")
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                name = item.get("name")
                if not isinstance(name, str) or not name:
                    continue
                description = item.get("description")
                skills.append(
                    SkillEntry(
                        id=normalize_text(name),
                        name=normalize_text(name),
                        description=normalize_text(description)
                        if isinstance(description, str)
                        else "",
                    )
                )
        return skills


# model/list 的翻页上限（防御性：正常一页 8 条，100 页已远超真实规模）
_MAX_MODEL_PAGES = 100


def _baton_version() -> str:
    """baton 自身版本（initialize 的 clientInfo）。"""
    from baton import __version__

    return __version__


def _user_agent_version(init_result: dict) -> str | None:
    """initialize 应答的 userAgent → codex CLI 版本（真机形态见 session.py）。"""
    import re

    user_agent = str(init_result.get("userAgent") or "") if isinstance(init_result, dict) else ""
    match = re.search(r"/(\d+\.\d+\.\d+\S*)", user_agent)
    return match.group(1) if match else None


def _parse_model(item: object) -> ModelEntry | None:
    """model/list 条目 → ModelEntry（id 即模型 id；isDefault 标默认；
    supportedReasoningEfforts 进 variants）。"""
    if not isinstance(item, dict):
        return None
    model_id = item.get("id")
    if not isinstance(model_id, str) or not model_id:
        return None
    name = item.get("displayName")
    default = item.get("isDefault") is True
    variants: list[str] = []
    efforts = item.get("supportedReasoningEfforts")
    if isinstance(efforts, list):
        for effort in efforts:
            if isinstance(effort, dict) and isinstance(effort.get("reasoningEffort"), str):
                variants.append(effort["reasoningEffort"])
    return ModelEntry(
        id=f"{CODEX_PROVIDER_ID}/{model_id}",
        provider_id=CODEX_PROVIDER_ID,
        model_id=model_id,
        name=normalize_text(name) if isinstance(name, str) and name else model_id,
        default=default,
        variants=variants,
    )


def _parse_efforts(item: object) -> list[ThoughtLevelEntry] | None:
    """当前默认模型的 supportedReasoningEfforts → thought_levels（实例词表）。

    只取 isDefault 条目的档位（档位选择器随当前模型走，设计 D6 同源语义）；
    条目缺 defaultReasoningEffort 时不标默认。
    """
    if not isinstance(item, dict) or item.get("isDefault") is not True:
        return None
    efforts = item.get("supportedReasoningEfforts")
    if not isinstance(efforts, list):
        return None
    default_effort = item.get("defaultReasoningEffort")
    levels: list[ThoughtLevelEntry] = []
    for effort in efforts:
        if not isinstance(effort, dict):
            continue
        value = effort.get("reasoningEffort")
        if not isinstance(value, str) or not value:
            continue
        description = effort.get("description")
        levels.append(
            ThoughtLevelEntry(
                value=value,
                name=normalize_text(description) if isinstance(description, str) else value,
                default=value == default_effort,
            )
        )
    return levels or None
