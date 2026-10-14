"""catalog 条目 → Provider 实例的注册与查找。

按 catalog 条目的 mode 字段（acp | exec）路由到对应实现。
exec 模式在 P4 阶段交付，当前构建即报启动自检错误。
"""

from __future__ import annotations

from baton.catalog import ProviderEntry, StartupCheckError
from baton.providers.base import Provider


def build_provider(entry: ProviderEntry) -> Provider:
    """按 catalog 条目构建 Provider 实例。"""
    if entry.mode == "acp":
        from baton.providers.acp.session import AcpProvider

        return AcpProvider(entry)
    raise StartupCheckError(
        f"provider {entry.name} 的 mode={entry.mode} 暂未支持（exec 模式按规划 P4 交付）"
    )
