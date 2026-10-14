"""catalog 条目 → Provider 实例的注册与查找。

按 catalog 条目的 mode 字段（acp | exec）路由到对应实现。
"""

from __future__ import annotations

from baton.catalog import ProviderEntry
from baton.providers.base import Provider


def build_provider(entry: ProviderEntry) -> Provider:
    """按 catalog 条目构建 Provider 实例。"""
    if entry.mode == "acp":
        from baton.providers.acp.session import AcpProvider

        return AcpProvider(entry)
    if entry.mode == "exec":
        from baton.providers.exec_mode.runner import ExecProvider

        return ExecProvider(entry)
    from baton.catalog import StartupCheckError

    raise StartupCheckError(f"provider {entry.name} 的 mode={entry.mode} 不受支持")
