"""catalog 条目 → Provider 实例的注册与查找，以及 mode 感知的安装探测。

按 catalog 条目的 mode 字段（acp | exec | zcode）路由到对应实现。
"""

from __future__ import annotations

from dataclasses import dataclass

from baton.catalog import ProviderEntry, check_install
from baton.providers.base import Provider


@dataclass(frozen=True)
class InstallProbe:
    """mode 感知的安装探测结果。

    zcode 的可用性不是「一条命令在不在 PATH 上」能判定的（CLI 在安装包内、
    还要配套的 node 解释器与 provider 表），detail 里携带探测到的真实路径，
    失败时携带全部候选与失败原因。
    """

    ok: bool
    detail: str


def probe_install(entry: ProviderEntry) -> InstallProbe:
    """按 mode 分派的安装探测：providers list / doctor / 启动自检共用。

    acp / exec 沿用 catalog 的 check_install（PATH 可达性）；zcode 走
    providers/zcode/resolve.py 的完整解析链（入口 → node → provider 表）。
    """
    if entry.mode == "zcode":
        from baton.providers.zcode.resolve import probe_install as zcode_probe

        ok, detail = zcode_probe()
        return InstallProbe(ok=ok, detail=detail)
    installed = check_install(entry)
    if installed:
        return InstallProbe(ok=True, detail=installed)
    return InstallProbe(ok=False, detail=f"找不到命令 `{entry.command}`")


def build_provider(entry: ProviderEntry) -> Provider:
    """按 catalog 条目构建 Provider 实例。"""
    if entry.mode == "acp":
        from baton.providers.acp.session import AcpProvider

        return AcpProvider(entry)
    if entry.mode == "exec":
        from baton.providers.exec_mode.runner import ExecProvider

        return ExecProvider(entry)
    if entry.mode == "zcode":
        from baton.providers.zcode.session import ZcodeProvider

        return ZcodeProvider(entry)
    from baton.catalog import StartupCheckError

    raise StartupCheckError(f"provider {entry.name} 的 mode={entry.mode} 不受支持")
