"""Resolve module."""

from __future__ import annotations

import logging
import os
import plistlib
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from baton.catalog import StartupCheckError

logger = logging.getLogger("baton.zcode.resolve")


_SQLITE_PROBE_CODE = "new (require('node:sqlite').DatabaseSync)(':memory:')"
_SQLITE_PROBE_TIMEOUT = 5.0


_AUTOMATION_TOOLS_DEFAULT = ("CronCreate", "CronList", "CronUpdate", "CronDelete")


_PROVIDER_CONFIG_NAME = "zcode-builtin.json"
BUILTIN_PROVIDER_ENV = "ZCODE_BUILTIN_PROVIDER_CONFIG_FILE"
PERSONAL_PROVIDER_ENV = "ZCODE_PERSONAL_PROVIDER_CONFIG_FILE"


ELECTRON_RUN_AS_NODE_ENV = "ELECTRON_RUN_AS_NODE"

_JS_SUFFIXES = (".cjs", ".mjs", ".js")


@dataclass(frozen=True)
class NodeCandidate:
    """Node Candidate."""

    path: str
    is_electron: bool = False


@dataclass(frozen=True)
class ZcodeLaunch:
    """Zcode Launch."""

    argv: list[str]
    env: dict[str, str]
    entry: str
    node: str | None
    node_is_electron: bool = False
    cli_version: str | None = None


def bundled_entries(platform: str | None = None) -> list[str]:
    """Bundled entries."""
    if platform is None:
        platform = sys.platform
    home = Path.home()
    if platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA", str(home / "AppData" / "Local"))
        return [
            str(Path(local_app_data) / "Programs" / "ZCode" / "resources" / "glm" / "zcode.cjs")
        ]
    if platform == "darwin":
        return [
            "/Applications/ZCode.app/Contents/Resources/glm/zcode.cjs",
            str(home / "Applications/ZCode.app/Contents/Resources/glm/zcode.cjs"),
        ]
    return [
        "/opt/ZCode/resources/glm/zcode.cjs",
        "/usr/share/zcode/resources/glm/zcode.cjs",
    ]


def discover_entry(
    zcode_bin_env: str | None = None, bundled: list[str] | None = None
) -> str | None:
    """Discover entry."""
    entry = zcode_bin_env if zcode_bin_env is not None else os.environ.get("ZCODE_BIN")
    if entry:
        return entry
    on_path = shutil.which("zcode")
    if on_path:
        return on_path
    for candidate in bundled if bundled is not None else bundled_entries():
        if Path(candidate).is_file():
            return candidate
    return None


def companion_electron_binary(entry: str, platform: str | None = None) -> str | None:
    """Companion electron binary."""
    if platform is None:
        platform = sys.platform
    path = Path(entry).resolve()
    parts = path.parts
    if platform == "darwin":
        if "Contents" not in parts or "Resources" not in parts:
            return None
        app_root = Path(*parts[: parts.index("Contents")])
        if app_root.suffix != ".app":
            return None
        return str(app_root / "Contents" / "MacOS" / app_root.stem)
    if "resources" not in parts:
        return None
    app_root = Path(*parts[: parts.index("resources")])
    exe_name = "ZCode.exe" if platform == "win32" else "zcode"
    candidate = app_root / exe_name
    return str(candidate) if candidate.is_file() else None


AUTO_RESOLUTION_OFF_VERIFIED_LINES: frozenset[tuple[str, str]] = frozenset({("3", "17")})


_plist_version_cache: dict[str, str | None] = {}


def app_bundle_version(entry: str | None) -> str | None:
    """App bundle version."""
    if entry is None:
        return None
    if entry in _plist_version_cache:
        return _plist_version_cache[entry]
    version: str | None = None
    parts = Path(entry).resolve().parts
    if "Contents" in parts:
        app_root = Path(*parts[: parts.index("Contents")])
        plist = app_root / "Contents" / "Info.plist"
        if plist.is_file():
            try:
                with open(plist, "rb") as handle:
                    data = plistlib.load(handle)
                if isinstance(data, dict):
                    value = data.get("CFBundleShortVersionString")
                    if isinstance(value, str) and value.strip():
                        version = value.strip()
            except (OSError, ValueError, AttributeError):
                version = None
    _plist_version_cache[entry] = version
    return version


def clear_plist_version_cache() -> None:
    """Clear plist version cache."""
    _plist_version_cache.clear()


def supports_auto_resolution_off(version: str | None) -> bool:
    """Supports auto resolution off."""
    if version is None:
        return False
    parts = version.split(".")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return False
    return (parts[0], parts[1]) in AUTO_RESOLUTION_OFF_VERIFIED_LINES


def zed_bundled_nodes(base: str | None = None) -> list[str]:
    """Zed bundled nodes."""
    node_base = (
        base
        if base is not None
        else str(Path.home() / "Library" / "Application Support" / "Zed" / "node")
    )
    base_path = Path(node_base)
    if not base_path.is_dir():
        return []
    versions = sorted(
        (item for item in base_path.iterdir() if item.name.startswith("node-v")),
        key=lambda item: item.name,
        reverse=True,
    )
    return [str(item / "bin" / "node") for item in versions]


def candidate_nodes(
    zed_base: str | None = None, platform: str | None = None
) -> list[NodeCandidate]:
    """Candidate nodes."""
    found: list[NodeCandidate] = []
    env_node = os.environ.get("ZCODE_NODE")
    if env_node:
        found.append(NodeCandidate(path=env_node))
    for common in ("/opt/homebrew/bin/node", "/usr/local/bin/node"):
        found.append(NodeCandidate(path=common))
    which_node = shutil.which("node")
    if which_node:
        found.append(NodeCandidate(path=which_node))
    found.extend(NodeCandidate(path=node) for node in zed_bundled_nodes(zed_base))

    entry = discover_entry()
    if entry and Path(entry).suffix in _JS_SUFFIXES:
        electron = companion_electron_binary(entry, platform)
        if electron and Path(electron).is_file():
            found.append(NodeCandidate(path=electron, is_electron=True))

    unique: list[NodeCandidate] = []
    seen: set[str] = set()
    for candidate in found:
        if candidate.path and candidate.path not in seen:
            seen.add(candidate.path)
            unique.append(candidate)
    return unique


_sqlite_probe_cache: dict[tuple[str, bool], bool] = {}


def node_supports_sqlite(candidate: NodeCandidate) -> bool:
    """Node supports sqlite."""
    key = (candidate.path, candidate.is_electron)
    if key in _sqlite_probe_cache:
        return _sqlite_probe_cache[key]
    env = {**os.environ}
    if candidate.is_electron:
        env[ELECTRON_RUN_AS_NODE_ENV] = "1"
    try:
        result = subprocess.run(
            [candidate.path, "-e", _SQLITE_PROBE_CODE],
            capture_output=True,
            timeout=_SQLITE_PROBE_TIMEOUT,
            env=env,
            check=False,
        )
        ok = result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    _sqlite_probe_cache[key] = ok
    return ok


def clear_sqlite_probe_cache() -> None:
    """Clear sqlite probe cache."""
    _sqlite_probe_cache.clear()


def happy_eyeballs_args(keep_env: str | None = None) -> list[str]:
    """Happy eyeballs args."""
    keep = keep_env if keep_env is not None else os.environ.get("ZCODE_KEEP_HAPPY_EYEBALLS")
    if keep == "1":
        return []
    return ["--no-network-family-autoselection", "--dns-result-order=ipv4first"]


def disallowed_tools_value(
    automation_enabled: str | None = None, user_disallowed: str | None = None
) -> str | None:
    """Disallowed tools value."""
    enabled = (
        automation_enabled
        if automation_enabled is not None
        else os.environ.get("ZCODE_ENABLE_AUTOMATION_TOOLS")
    )
    user = (
        user_disallowed if user_disallowed is not None else os.environ.get("ZCODE_DISALLOWED_TOOLS")
    )
    user_items = [item for item in (user or "").replace(",", " ").split() if item]
    if enabled == "1":
        return " ".join(user_items) or None
    return " ".join([*_AUTOMATION_TOOLS_DEFAULT, *user_items])


def backend_args(
    disallowed: str | None = None,
    automation_enabled: str | None = None,
    user_disallowed: str | None = None,
) -> list[str]:
    """Backend args."""
    value = (
        disallowed
        if disallowed is not None
        else disallowed_tools_value(automation_enabled, user_disallowed)
    )
    args = ["app-server", "--stdio"]
    if value:
        args.extend(["--disallowed-tools", value])
    return args


def personal_provider_path(zcode_home: str | None = None) -> str:
    """Personal provider path."""
    home = zcode_home if zcode_home is not None else os.environ.get("ZCODE_HOME")
    base = home if home else str(Path.home() / ".zcode")
    return str(Path(base) / "v2" / "provider_config.json")


def provider_env(entry: str, zcode_home: str | None = None) -> dict[str, str]:
    """Provider env."""
    if Path(entry).suffix not in _JS_SUFFIXES:
        return {}
    entry_dir = Path(entry).resolve().parent
    for candidate in (
        entry_dir / "provider" / _PROVIDER_CONFIG_NAME,
        entry_dir.parent / "config" / "provider" / _PROVIDER_CONFIG_NAME,
    ):
        if candidate.is_file():
            return {
                BUILTIN_PROVIDER_ENV: str(candidate),
                PERSONAL_PROVIDER_ENV: personal_provider_path(zcode_home),
            }
    return {}


def data_base_dir_env(zcode_home: str | None = None) -> dict[str, str]:
    """Data base dir env."""
    home = zcode_home if zcode_home is not None else os.environ.get("ZCODE_HOME")
    if not home or not home.strip():
        return {}
    resolved = str(Path(home.strip()).resolve())
    if Path(resolved).name != ".zcode":
        logger.warning(
            "ZCODE_HOME=%s does not end in a .zcode directory name, so it cannot be "
            "translated into ZCODE_DATA_BASE_DIR; leaving it unset",
            resolved,
        )
        return {}
    return {"ZCODE_DATA_BASE_DIR": str(Path(resolved).parent)}


def resolve_launch(
    zcode_bin_env: str | None = None,
    bundled: list[str] | None = None,
    zed_base: str | None = None,
    platform: str | None = None,
) -> ZcodeLaunch:
    """Resolve launch."""
    if platform is None:
        platform = sys.platform
    entry = discover_entry(zcode_bin_env, bundled)
    if entry is None:
        searched = bundled if bundled is not None else bundled_entries(platform)
        raise StartupCheckError(
            "provider zcode is not installed or not usable: no zcode CLI entry found "
            f"(searched: the ZCODE_BIN environment variable, zcode on PATH, "
            f"{', '.join(searched)})"
        )

    env = {**provider_env(entry), **data_base_dir_env()}

    if Path(entry).suffix not in _JS_SUFFIXES:
        return ZcodeLaunch(
            argv=[entry, *backend_args()],
            env=env,
            entry=entry,
            node=None,
            cli_version=app_bundle_version(entry),
        )

    for candidate in candidate_nodes(zed_base, platform):
        if not Path(candidate.path).is_file():
            continue
        if not node_supports_sqlite(candidate):
            continue
        argv = [candidate.path, *happy_eyeballs_args(), entry, *backend_args()]
        if candidate.is_electron:
            env = {ELECTRON_RUN_AS_NODE_ENV: "1", **env}
        logger.info("zcode launch: node=%s entry=%s", candidate.path, entry)
        return ZcodeLaunch(
            argv=argv,
            env=env,
            entry=entry,
            node=candidate.path,
            node_is_electron=candidate.is_electron,
            cli_version=app_bundle_version(entry),
        )

    raise StartupCheckError(
        "provider zcode is not usable: a CLI entry was found, but no Node interpreter "
        f"can load node:sqlite (entry: {entry}; candidate probe order: ZCODE_NODE, "
        "/opt/homebrew/bin/node, /usr/local/bin/node, node on PATH, the Zed built-in "
        "node, the Electron embedded in ZCode.app)"
    )


def probe_install() -> tuple[bool, str]:
    """Probe install."""
    try:
        launch = resolve_launch()
    except StartupCheckError as exc:
        return False, str(exc)

    from baton.providers.zcode.account import probe_credential_availability
    from baton.providers.zcode.disk_models import _default_home

    cred_ok, cred_detail = probe_credential_availability(
        launch.env.get(BUILTIN_PROVIDER_ENV), Path(_default_home())
    )
    if not cred_ok:
        return False, cred_detail
    node_part = launch.node or "the entry ships its own interpreter"
    provider_part = launch.env.get(BUILTIN_PROVIDER_ENV) or "no provider table (loaded when needed)"
    return (
        True,
        f"node={node_part} entry={launch.entry} provider table={provider_part} "
        f"credentials={cred_detail}",
    )
