"""catalog 条目 → Provider 实例的注册与查找，以及 mode 感知的安装探测。

按 catalog 条目的 mode 字段（acp | traex | exec | zcode | cursor | codex）
路由到对应实现。
"""

from __future__ import annotations

from dataclasses import dataclass

from baton.catalog import BinaryResolution, ProviderEntry, resolve_provider_binary
from baton.providers.base import Provider
from baton.providers.no_response import NoResponsePolicy


@dataclass(frozen=True)
class InstallProbe:
    """mode 感知的安装探测结果。

    zcode 的可用性不是「一条命令在不在 PATH 上」能判定的（CLI 在安装包内、
    还要配套的 node 解释器与 provider 表），detail 里携带探测到的真实路径，
    失败时携带全部候选与失败原因。

    binary 是可执行文件的解析结果（命中哪一层、解析出的绝对路径）；zcode 走
    自己的启动链路解析，这一项为空。
    """

    ok: bool
    detail: str
    binary: BinaryResolution | None = None


def probe_install(entry: ProviderEntry) -> InstallProbe:
    """按 mode 分派的安装探测：providers list / doctor / 启动自检共用。

    acp / exec / cursor / codex 走 catalog 的四层解析（本地覆盖 > 环境变量 >
    PATH 查找 > 内置候选）；
    zcode 走 providers/zcode/resolve.py 的完整解析链（入口 → node → provider 表）。
    """
    if entry.mode == "zcode":
        from baton.providers.zcode.resolve import probe_install as zcode_probe

        ok, detail = zcode_probe()
        return InstallProbe(ok=ok, detail=detail)
    resolution = resolve_provider_binary(entry)
    if not resolution.path:
        return InstallProbe(
            ok=False,
            detail=f"cannot find the command `{entry.command}`",
            binary=resolution,
        )
    if entry.auth_probe:
        # 安装可达后再追加登录态探测：离线探测只看「有没有」，不读凭据内容；
        # providers list / doctor / 启动自检三处共用本入口，一处接线三处生效。
        # 未登录时 run/probe 走 prepare_entry 既有路径以退出码 2 失败。
        if entry.auth_probe == "kimi":
            from baton.providers.kimi_login import probe_login

            logged_in, reason = probe_login()
            login_command = "kimi login"
        elif entry.auth_probe == "cursor":
            from baton.providers.cursor_login import probe_login as probe_cursor_login

            logged_in, reason = probe_cursor_login()
            login_command = "agent login"
        elif entry.auth_probe == "codex":
            from baton.providers.codex.login import probe_login as probe_codex_login

            logged_in, reason = probe_codex_login()
            login_command = "codex login"
        elif entry.auth_probe == "traex":
            from baton.providers.traex.login import probe_login as probe_traex_login

            logged_in, reason = probe_traex_login(resolution.path)
            login_command = "traex login"
        else:
            from baton.catalog import StartupCheckError

            raise StartupCheckError(
                f"auth_probe={entry.auth_probe} for provider {entry.name} is not supported"
            )
        if not logged_in:
            return InstallProbe(
                ok=False,
                detail=f"installed but not logged in; run {login_command} first ({reason})",
                binary=resolution,
            )
    return InstallProbe(ok=True, detail=resolution.path, binary=resolution)


def build_provider(
    entry: ProviderEntry,
    *,
    decline_mode_switch: bool = True,
    no_response: NoResponsePolicy | None = None,
) -> Provider:
    """按 catalog 条目构建 Provider 实例。

    decline_mode_switch（--decline-mode-switch，默认开启）只有 zcode 与 acp
    的实现引用：自动拒绝 ExitPlanMode 的模式切换审批反向请求；其余 provider
    传了也没有效果（静默忽略——cursor 无人工请求能力，codex / exec 未实测到
    该请求）。

    no_response（Issue #278 无响应双计时，server spawn 时下发）只被 acp /
    zcode / codex / cursor 四个流式适配器消费；exec 是一次性命令，总时长
    已有条目级 timeout_seconds 上限，不叠加。
    """
    if entry.mode == "acp":
        from baton.providers.acp.session import AcpProvider

        return AcpProvider(entry, decline_mode_switch=decline_mode_switch, no_response=no_response)
    if entry.mode == "traex":
        from baton.providers.traex.session import TraexProvider

        return TraexProvider(
            entry,
            decline_mode_switch=decline_mode_switch,
            no_response=no_response,
        )
    if entry.mode == "exec":
        from baton.providers.exec_mode.runner import ExecProvider

        return ExecProvider(entry)
    if entry.mode == "zcode":
        from baton.providers.zcode.session import ZcodeProvider

        return ZcodeProvider(
            entry, decline_mode_switch=decline_mode_switch, no_response=no_response
        )
    if entry.mode == "cursor":
        from baton.providers.cursor.session import CursorProvider

        return CursorProvider(entry, no_response=no_response)
    if entry.mode == "codex":
        from baton.providers.codex.session import CodexProvider

        return CodexProvider(entry, no_response=no_response)
    from baton.catalog import StartupCheckError

    raise StartupCheckError(f"mode={entry.mode} for provider {entry.name} is not supported")
