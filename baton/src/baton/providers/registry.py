"""Registry module."""

from __future__ import annotations

import os
from dataclasses import dataclass

from baton.catalog import BinaryResolution, ProviderEntry, resolve_provider_binary
from baton.providers.base import Provider
from baton.providers.no_response import NoResponsePolicy


@dataclass(frozen=True)
class InstallProbe:
    """Install Probe."""

    ok: bool
    detail: str
    binary: BinaryResolution | None = None


def probe_install(entry: ProviderEntry) -> InstallProbe:
    """Probe install."""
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
        configured_provider_prefix: str | None = None
        if entry.auth_probe == "kimi":
            from baton.providers.kimi_login import probe_login

            logged_in, reason = probe_login()
            login_command = "kimi login"
        elif entry.auth_probe == "cursor":
            from baton.providers.cursor_login import probe_login as probe_cursor_login

            logged_in, reason = probe_cursor_login()
            login_command = "agent login"
        elif entry.auth_probe == "codex":
            from baton.providers.codex.login import CONFIGURED_PROVIDER_REASON_PREFIX
            from baton.providers.codex.login import probe_login as probe_codex_login

            logged_in, reason = probe_codex_login()
            login_command = "codex login"
            configured_provider_prefix = CONFIGURED_PROVIDER_REASON_PREFIX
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
            if os.environ.get("CONDUCTOR_MANAGED_AUTH_MODE") == "token":
                return InstallProbe(
                    ok=False,
                    detail=f"managed token authentication is unavailable ({reason})",
                    binary=resolution,
                )
            if configured_provider_prefix is not None and reason.startswith(
                configured_provider_prefix
            ):
                return InstallProbe(
                    ok=False,
                    detail=f"installed but the selected model provider is not usable ({reason})",
                    binary=resolution,
                )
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
    """Build provider."""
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
    if entry.mode == "pi":
        from baton.providers.pi.session import PiProvider

        return PiProvider(entry, no_response=no_response)
    from baton.catalog import StartupCheckError

    raise StartupCheckError(f"mode={entry.mode} for provider {entry.name} is not supported")
