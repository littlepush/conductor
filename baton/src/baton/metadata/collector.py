"""metadata 采集通道的统一入口：协议 + 按声明路由（设计文档 §4.1 / §4.2）。

一个通道一个实现（收集器）：只负责「spawn 目标 → 拿到原始数据 → 解析成
统一的中间结构 ChannelResult」，不理解合并规则。catalog 条目将按
metadata_collectors 字段声明通道名（有序，第一个是主通道，其成败决定
退出码；其余是补充通道，失败降级为 warning），路由函数按声明顺序构建
收集器实例（与 registry.build_provider 同构）。

通道实现现状（九个通道）：
    "acp"              AcpMetadataCollector（主通道：spawn agent 走 ACP 协议；
                       条目声明 auth_method 时建会话前先 authenticate）
    "opencode-server"  OpencodeServerCollector（opencode 补充通道：HTTP API 补 skills/agents）
    "zcode-rpc"        ZcodeRpcCollector（zcode 主通道：私有 app-server 方言读 settings）
    "zcode-fs"         ZcodeFsCollector（zcode 补充通道：磁盘发现 skills/commands + 配置补 models）
    "kimi-fs"          KimiFsCollector（kimi 补充通道：磁盘发现 skills，用户级双目录 + 启用插件）
    "cursor-fs"        CursorFsCollector（cursor 补充通道：磁盘发现 skills，CLI 内置技能目录）
    "codex-rpc"        CodexRpcCollector（codex 主通道：model/list + skills/list，
                       单通道即主通道，models / 档位 / skills 同源）
    "traex-acp"        TraexAcpCollector（traex 主通道：ACP 设置与命令，并按
                       input hint 区分命令和已加载 skill）
    "traex-models"     TraexModelsCollector（traex 补充通道：debug models
                       精确补齐逐模型推理档位）
"""

from __future__ import annotations

from typing import Protocol

from baton.catalog import ProviderEntry, StartupCheckError
from baton.metadata.model import ChannelResult


class MetadataCollectError(Exception):
    """一个采集通道失败。

    主通道失败 → 该条目 ok=false（退出码语义见设计文档 §4.6）；
    补充通道失败 → 降级为 warning。code 使用设计文档的 error.code 词表
    （如 agent_start_failed / deadline_exceeded）。
    """

    def __init__(self, channel: str, code: str, message: str) -> None:
        self.channel = channel
        self.code = code
        self.message = message
        super().__init__(f"[{channel}] {code}: {message}")


class MetadataCollector(Protocol):
    """一个采集通道的实现契约。

    channel 是通道名（如 "acp" / "opencode-server"）：既是条目 source
    标注的来源，也是合并规则的路由键。
    """

    channel: str

    async def collect(self, cwd: str) -> ChannelResult:
        """采集一个视角目录下的能力。

        cwd 是采集视角目录（全局模式下为中立目录，项目模式下为 --workdir），
        同时用于 spawn 与协议 location（§4.4：两者必须一致）。
        """
        ...


def build_metadata_collectors(entry: ProviderEntry) -> list[MetadataCollector]:
    """按 catalog 条目声明的通道构建收集器（顺序 = 声明顺序，首个为主通道）。

    - 声明为空（含字段尚未声明）→ StartupCheckError：该 provider 不支持
      metadata 采集，退出码 2；
    - 未知 / 未实现通道名 → StartupCheckError：属于开发阶段写错声明的错误。
    """
    channels = getattr(entry, "metadata_collectors", ())
    if not channels:
        raise StartupCheckError(
            f"provider {entry.name} declares no metadata collection channel "
            "(metadata not supported)"
        )
    return [_build_collector(entry, str(channel)) for channel in channels]


def _build_collector(entry: ProviderEntry, channel: str) -> MetadataCollector:
    """通道名 → 收集器实例（延迟导入，避免与实现模块互相牵连）。"""
    if channel == "acp":
        from baton.metadata.acp_collector import AcpMetadataCollector

        return AcpMetadataCollector(entry)
    if channel == "opencode-server":
        from baton.metadata.opencode_server import OpencodeServerCollector

        return OpencodeServerCollector(entry)
    if channel == "zcode-rpc":
        from baton.metadata.zcode_rpc import ZcodeRpcCollector

        return ZcodeRpcCollector(entry)
    if channel == "zcode-fs":
        from baton.metadata.zcode_fs import ZcodeFsCollector

        return ZcodeFsCollector(entry)
    if channel == "kimi-fs":
        from baton.metadata.kimi_fs import KimiFsCollector

        return KimiFsCollector(entry)
    if channel == "cursor-fs":
        from baton.metadata.cursor_fs import CursorFsCollector

        return CursorFsCollector(entry)
    if channel == "codex-rpc":
        from baton.metadata.codex_rpc import CodexRpcCollector

        return CodexRpcCollector(entry)
    if channel == "traex-acp":
        from baton.metadata.traex_acp import TraexAcpCollector

        return TraexAcpCollector(entry)
    if channel == "traex-models":
        from baton.metadata.traex_models import TraexModelsCollector

        return TraexModelsCollector(entry)
    raise StartupCheckError(
        f"provider {entry.name} declares an unknown or unimplemented metadata "
        f"collection channel: {channel}"
    )
