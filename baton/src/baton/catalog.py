"""Catalog module."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field, replace

from baton.config import CONFIG_FILE

EXIT_CODE_STARTUP_CHECK_FAILED = 2


ENV_PROVIDER_BIN_PREFIX = "BATON_PROVIDER_BIN_"


SOURCE_OVERRIDE = "local override"
SOURCE_ENV = "environment variable"
SOURCE_PATH = "PATH lookup"
SOURCE_BUILTIN = "builtin candidate"


class StartupCheckError(Exception):
    """Startup Check Error."""

    exit_code = EXIT_CODE_STARTUP_CHECK_FAILED


@dataclass(frozen=True)
class ProviderEntry:
    """Provider Entry."""

    name: str
    mode: str
    command: str
    args: list[str] = field(default_factory=list)
    compat_patch: str = "auto"
    missing: tuple[str, ...] = ()
    output_mode: str = "stream"

    prompt_via: str = "stdin"
    parser: str = "plain"
    timeout_seconds: float = 600.0

    metadata_collectors: tuple[str, ...] = ()

    default_mode: str | None = None

    auth_probe: str | None = None

    usage_telemetry: str | None = None

    title_read: str | None = None

    auth_method: str | None = None

    metadata_acp_args: tuple[str, ...] | None = None

    builtin_candidates: tuple[str, ...] = ()


CATALOG: dict[str, ProviderEntry] = {
    "opencode": ProviderEntry(
        name="opencode",
        mode="acp",
        command="opencode",
        args=["acp"],
        compat_patch="auto",
        missing=(),
        metadata_collectors=("acp", "opencode-server"),
        builtin_candidates=(
            "~/.opencode/bin/opencode",
            "/opt/homebrew/bin/opencode",
            "/usr/local/bin/opencode",
        ),
    ),
    # TraeX exposes native ACP through `traex acp serve`. Its model switch
    # response refreshes model-dependent configOptions, so run uses a dedicated
    # adapter while retaining the generic ACP transport and event pipeline.
    "traex": ProviderEntry(
        name="traex",
        mode="traex",
        command="traex",
        args=["acp", "serve"],
        compat_patch="traex",
        missing=(),
        metadata_collectors=("traex-acp", "traex-models"),
        auth_probe="traex",
        builtin_candidates=("~/.local/bin/traex",),
    ),
    "zcode": ProviderEntry(
        name="zcode",
        mode="zcode",
        command="zcode",
        args=["app-server", "--stdio"],
        compat_patch="none",
        missing=("image_prompt",),
        metadata_collectors=("zcode-rpc", "zcode-fs"),
    ),
    "kimi": ProviderEntry(
        name="kimi",
        mode="acp",
        command="kimi",
        args=["acp"],
        compat_patch="auto",
        missing=(),
        metadata_collectors=("acp", "kimi-fs"),
        default_mode="yolo",
        auth_probe="kimi",
        builtin_candidates=("~/.kimi-code/bin/kimi",),
        usage_telemetry="kimi-wire",
        title_read="kimi-state",
    ),
    "cursor": ProviderEntry(
        name="cursor",
        mode="cursor",
        command="cursor-agent",
        args=[
            "-p",
            "--trust",
            "-f",
            "--output-format",
            "stream-json",
            "--stream-partial-output",
        ],
        compat_patch="none",
        missing=(),
        metadata_collectors=("acp", "cursor-fs"),
        metadata_acp_args=("acp",),
        auth_probe="cursor",
        auth_method="cursor_login",
        builtin_candidates=(
            "~/.local/bin/cursor-agent",
            "~/.local/bin/agent",
        ),
    ),
    "codex": ProviderEntry(
        name="codex",
        mode="codex",
        command="codex",
        args=["app-server"],
        compat_patch="none",
        missing=(),
        metadata_collectors=("codex-rpc",),
        auth_probe="codex",
        # /Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/
        builtin_candidates=(
            "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex",
            "~/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex",
            "~/.codex/bin/codex",
        ),
    ),
    "pi": ProviderEntry(
        name="pi",
        mode="pi",
        command="pi",
        args=["--mode", "rpc", "--approve"],
        compat_patch="none",
        missing=("image_prompt", "subagent_attribution", "terminal_extension_ui"),
        metadata_collectors=("pi-rpc",),
        builtin_candidates=(
            "~/.local/bin/pi",
            "~/.pi/agent/bin/pi",
            "/opt/homebrew/bin/pi",
            "/usr/local/bin/pi",
        ),
    ),
}


def resolve(name: str) -> ProviderEntry:
    """Resolve."""
    entry = CATALOG.get(name)
    if entry is None:
        known = ", ".join(sorted(CATALOG)) or "(empty)"
        raise StartupCheckError(
            f"provider not in the built-in catalog: {name} (available: {known})"
        )
    return entry


@dataclass(frozen=True)
class BinaryResolution:
    """Binary Resolution."""

    path: str = ""
    source: str = ""
    attempts: tuple[str, ...] = ()


def provider_bin_env_name(provider_name: str) -> str:
    """Provider bin env name."""
    return ENV_PROVIDER_BIN_PREFIX + provider_name.upper()


def resolve_provider_binary(entry: ProviderEntry) -> BinaryResolution:
    """Resolve provider binary."""
    attempts: list[str] = []

    if "/" in entry.command:
        if os.path.isfile(entry.command):
            return BinaryResolution(
                path=entry.command,
                source=SOURCE_OVERRIDE,
                attempts=tuple(attempts + [f"{SOURCE_OVERRIDE}: {entry.command} (file exists)"]),
            )
        attempts.append(f"{SOURCE_OVERRIDE}: {entry.command} (file does not exist)")
        return BinaryResolution(attempts=tuple(attempts))
    attempts.append(f"{SOURCE_OVERRIDE}: not configured")

    env_name = provider_bin_env_name(entry.name)
    env_value = os.environ.get(env_name, "").strip()
    if not env_value:
        attempts.append(f"{SOURCE_ENV} {env_name}: not set")
    elif not os.path.isabs(env_value):
        attempts.append(
            f"{SOURCE_ENV} {env_name}: must be an absolute path, got '{env_value}' (skipped)"
        )
    elif not os.path.isfile(env_value):
        attempts.append(f"{SOURCE_ENV} {env_name}: {env_value} (file does not exist, skipped)")
    else:
        return BinaryResolution(
            path=env_value,
            source=SOURCE_ENV,
            attempts=tuple(attempts + [f"{SOURCE_ENV} {env_name}: {env_value} (file exists)"]),
        )

    found = shutil.which(entry.command)
    if found:
        return BinaryResolution(
            path=found,
            source=SOURCE_PATH,
            attempts=tuple(attempts + [f"{SOURCE_PATH}: found {found} in PATH"]),
        )
    attempts.append(f"{SOURCE_PATH}: {entry.command} not found in PATH")

    for candidate in entry.builtin_candidates:
        resolved = os.path.expanduser(candidate)
        if os.path.isfile(resolved):
            return BinaryResolution(
                path=resolved,
                source=SOURCE_BUILTIN,
                attempts=tuple(attempts + [f"{SOURCE_BUILTIN}: {resolved} (file exists)"]),
            )
        attempts.append(f"{SOURCE_BUILTIN}: {resolved} (file does not exist)")
    return BinaryResolution(attempts=tuple(attempts))


def provider_binary_error(entry: ProviderEntry, resolution: BinaryResolution) -> str:
    """Provider binary error."""
    env_name = provider_bin_env_name(entry.name)
    lines = [
        f"executable for provider {entry.name} not found (command: {entry.command})",
        "tried the four layers in order:",
    ]
    lines.extend(f"  - {attempt}" for attempt in resolution.attempts)
    lines.append("how to fix (pick one):")
    lines.append(
        f"  1. make sure {entry.name} is installed (builtin candidates cover the official "
    )
    lines.append(
        "     default install locations; a custom directory must be set one of the two ways below)"
    )
    lines.append(
        f"  2. set the environment variable {env_name}=<absolute path of the "
        "executable> (it must be absolute)"
    )
    lines.append(f"  3. add a local override in {CONFIG_FILE}:")
    lines.append(f"     [providers.{entry.name}]")
    lines.append('     command = "<absolute path of the executable>"')
    lines.append(
        "note: with zero configuration baton automatically scans the official "
        "default install locations (including ~/.kimi-code/bin, ~/.local/bin and "
        "spots inside app bundles that are outside PATH); reaching this error "
        "means even the builtin candidates did not match -- most likely not "
        "installed, or installed in a custom directory."
    )
    return "\n".join(lines)


def check_install(entry: ProviderEntry) -> str | None:
    """Check install."""
    return resolve_provider_binary(entry).path or None


def fidelity_of(entry: ProviderEntry) -> str:
    """Fidelity of."""
    from baton.events import FIDELITY_DEGRADED, FIDELITY_FULL, FIDELITY_PARTIAL

    if entry.mode == "exec":
        return FIDELITY_DEGRADED
    return FIDELITY_PARTIAL if entry.missing else FIDELITY_FULL


def apply_override(entry: ProviderEntry, override: dict) -> ProviderEntry:
    """Apply override."""
    unknown = set(override) - {"command", "extra_args", "output_mode"}
    if unknown:
        raise StartupCheckError(
            f"local override has fields that are not allowed: {', '.join(sorted(unknown))} "
            f"(provider: {entry.name})"
        )
    updates: dict = {}
    if "command" in override:
        updates["command"] = str(override["command"])
    if "extra_args" in override:
        extra = [str(a) for a in override["extra_args"]]
        if entry.name == "pi":
            owned = {
                "--mode",
                "--session",
                "--session-id",
                "--resume",
                "--continue",
                "--fork",
                "--no-session",
                "--session-dir",
            }
            conflict = next(
                (value.split("=", 1)[0] for value in extra if value.split("=", 1)[0] in owned),
                None,
            )
            if conflict is not None:
                raise StartupCheckError(
                    f"Pi option {conflict} is managed by Baton and cannot be set in extra_args"
                )
        updates["args"] = [*entry.args, *extra]
    if "output_mode" in override:
        mode = str(override["output_mode"])
        if mode not in ("stream", "message"):
            raise StartupCheckError(f"output_mode must be stream or message, got: {mode}")
        updates["output_mode"] = mode
    return replace(entry, **updates) if updates else entry
