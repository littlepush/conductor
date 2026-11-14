"""zcode CLI 启动链路解析：从环境事实算出「完整启动命令行 + 注入环境变量」。

zcode 没有独立安装的命令行入口：CLI 是桌面安装包内的一个 .cjs 文件，必须用
显式的 Node 解释器启动。本模块的规则照搬 zcode-acp 项目（src/backend/resolve.ts）
的实测结论，逐条对应：

1. 入口发现：ZCODE_BIN 环境变量 → PATH 上的 zcode → 桌面安装包内置位置；
2. Node 选择：入口是 JS 文件时必须显式给解释器（桌面环境没有 shell profile，
   脚本头声明的解释器依赖的 node 不在 PATH 上）。候选顺序：
   ZCODE_NODE → 常见安装路径 → PATH → Zed 内置 node → ZCode.app 内嵌的
   Electron 主二进制（配合 ELECTRON_RUN_AS_NODE=1 可当 node 用，作为机器上
   完全没有 node 时的最后候选）。每个候选都要实际验证能加载 node:sqlite
   （zcode 依赖它，Node < 22 会启动即崩）；
3. Node 运行参数：默认追加 DNS 相关兼容参数（Node 20.13 起的 Happy Eyeballs
   行为在无 IPv6 路由的网络上会让所有模型请求失败，关掉恢复顺序连接；
   ZCODE_KEEP_HAPPY_EYEBALLS=1 可保留默认行为）；
4. 子命令：app-server --stdio，并默认禁用 Cron* 四个工具（它们需要宿主实现
   automation/* 反向请求，baton 不实现，放着不管会让模型反复调用到死路；
   ZCODE_ENABLE_AUTOMATION_TOOLS=1 可交还给用户自担）；
5. 必需环境变量：ZCODE_BUILTIN_PROVIDER_CONFIG_FILE 与
   ZCODE_PERSONAL_PROVIDER_CONFIG_FILE 两个必须同时设（只设前者会让 CLI 走
   重同步路径改写 provider 表版本，之后所有账号模型全部报「Provider Registry
   中不存在 Model」；都不设则安装包内的 CLI 启动后一秒内退出）；
6. 数据目录：baton 不设 ZCODE_HOME；用户设了且目录名恰好是 .zcode 时，翻译成
   后端认识的 ZCODE_DATA_BASE_DIR（后端契约是「.zcode 的父目录」）。
"""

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

# Node 探测脚本：验证能加载 node:sqlite（zcode 的硬依赖，Node < 22 没有）。
_SQLITE_PROBE_CODE = "new (require('node:sqlite').DatabaseSync)(':memory:')"
_SQLITE_PROBE_TIMEOUT = 5.0

# app-server 模式总会注册的 Cron* 工具：需要宿主实现 automation/* 反向请求，
# baton 不实现，默认禁用（ZCODE_ENABLE_AUTOMATION_TOOLS=1 可交还用户自担）。
_AUTOMATION_TOOLS_DEFAULT = ("CronCreate", "CronList", "CronUpdate", "CronDelete")

# CLI 内置 provider 表文件名（桌面宿主注入给 CLI 的就是这个名字）。
_PROVIDER_CONFIG_NAME = "zcode-builtin.json"
BUILTIN_PROVIDER_ENV = "ZCODE_BUILTIN_PROVIDER_CONFIG_FILE"
PERSONAL_PROVIDER_ENV = "ZCODE_PERSONAL_PROVIDER_CONFIG_FILE"

# Electron 主二进制当 node 用所需的环境变量。
ELECTRON_RUN_AS_NODE_ENV = "ELECTRON_RUN_AS_NODE"

_JS_SUFFIXES = (".cjs", ".mjs", ".js")


@dataclass(frozen=True)
class NodeCandidate:
    """一个 Node 解释器候选：可执行文件路径 + 是否需要 Electron 当 node 环境变量。"""

    path: str
    is_electron: bool = False


@dataclass(frozen=True)
class ZcodeLaunch:
    """启动链路的解析结果：完整 argv + 注入环境变量 + 供排障展示的路径。

    cli_version 是 CLI 的版本号（入口位于桌面安装包内时从 Info.plist 读出，
    其余来源如实为 None）：运行偏好应答的版本防护用它判断该版本是否已验证
    支持关闭提问自动应答的开关字段（见 supports_auto_resolution_off）。
    """

    argv: list[str]
    env: dict[str, str]
    entry: str
    node: str | None
    node_is_electron: bool = False
    cli_version: str | None = None


# ---- 入口发现 ----


def bundled_entries(platform: str | None = None) -> list[str]:
    """桌面安装包内 zcode.cjs 的已知位置（按平台，命中顺序即优先级）。"""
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
    """发现 zcode CLI 入口：ZCODE_BIN → PATH 上的 zcode → 安装包内置位置。

    返回入口路径；全部落空返回 None（调用方报启动自检错误）。
    """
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
    """从安装包内的入口路径推出同包的 Electron 主二进制（当 node 用的最后候选）。

    macOS 布局：<App>.app/Contents/Resources/glm/zcode.cjs →
    <App>.app/Contents/MacOS/<App 名>；win/linux 布局：resources 目录的
    上一级里找平台主程序名。入口不在安装包布局里返回 None。
    """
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


# ---- CLI 版本（运行偏好应答的版本防护用）----


# 已验证支持运行偏好开关字段 askUserQuestionAutoResolutionEnabled 的 CLI 版本线
# （(major, minor) 集合）。该字段的应答 schema 是严格模式：向不认识这个键的
# 版本发送会让整个应答解析失败、会话建立直接报错，所以只在真机实测过的版本线
# 上发送。3.17 线实测支持（2026-11-07，3.17.2，开关字段缺省为 true 且取值生效）；
# 新版本线须真机复测后追加（结论记入 baton/docs/providers.md）。
AUTO_RESOLUTION_OFF_VERIFIED_LINES: frozenset[tuple[str, str]] = frozenset({("3", "17")})

# 进程内缓存：同一入口路径的 Info.plist 只读一次（resolve_launch 每 turn 都跑）。
_plist_version_cache: dict[str, str | None] = {}


def app_bundle_version(entry: str | None) -> str | None:
    """CLI 入口位于 .app 安装包内时的版本号（CFBundleShortVersionString）。

    入口路径反推 .app 根目录（同 companion_electron_binary 的目录布局规则，
    resolve 会解析符号链接，PATH 上的软链也能命中）；安装包外或其他布局的
    入口没有 Info.plist，如实返回 None。读取失败（文件缺失 / 格式损坏）同样
    返回 None——版本号是版本防护的附加依据，读不到就按「未验证版本」处理，
    不能影响启动。
    """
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
    """清空版本读取缓存（测试用）。"""
    _plist_version_cache.clear()


def supports_auto_resolution_off(version: str | None) -> bool:
    """该 CLI 版本是否已验证支持关闭提问自动应答的运行偏好字段。

    按 major.minor 版本线匹配已验证集合（AUTO_RESOLUTION_OFF_VERIFIED_LINES）；
    None（读不到版本）与未验证版本线一律返回 False——宁可维持默认行为，也不
    冒会话建立失败的风险。
    """
    if version is None:
        return False
    parts = version.split(".")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return False
    return (parts[0], parts[1]) in AUTO_RESOLUTION_OFF_VERIFIED_LINES


# ---- Node 候选 ----


def zed_bundled_nodes(base: str | None = None) -> list[str]:
    """Zed 编辑器下载的内置 node（新版本在前）；目录不存在返回空。"""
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
    """Node 候选列表（去重、按优先级）：环境变量 → 常见路径 → PATH → Zed → Electron。"""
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

    # 最后候选：ZCode.app 内嵌的 Electron 主二进制（ELECTRON_RUN_AS_NODE 当 node）。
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


# 探测结果缓存（进程内）：同一路径只 exec 一次，providers list / probe / run 共享。
_sqlite_probe_cache: dict[tuple[str, bool], bool] = {}


def node_supports_sqlite(candidate: NodeCandidate) -> bool:
    """验证候选解释器能加载 node:sqlite（zcode 硬依赖）。

    Electron 候选要带 ELECTRON_RUN_AS_NODE=1 才按 node 行为执行脚本。
    结果进程内缓存：探测要真实起一个子进程，重复探测浪费时间且拖慢启动。
    """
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
    """清空探测缓存（测试用）。"""
    _sqlite_probe_cache.clear()


# ---- 启动参数组装 ----


def happy_eyeballs_args(keep_env: str | None = None) -> list[str]:
    """Node 的 DNS 兼容参数（默认追加；ZCODE_KEEP_HAPPY_EYEBALLS=1 保留默认行为）。"""
    keep = keep_env if keep_env is not None else os.environ.get("ZCODE_KEEP_HAPPY_EYEBALLS")
    if keep == "1":
        return []
    return ["--no-network-family-autoselection", "--dns-result-order=ipv4first"]


def disallowed_tools_value(
    automation_enabled: str | None = None, user_disallowed: str | None = None
) -> str | None:
    """--disallowed-tools 的取值：默认 Cron* 清单，可与用户清单合并。

    ZCODE_ENABLE_AUTOMATION_TOOLS=1 表示宿主会实现 automation/* 反向请求，
    此时只用用户自己列的清单（ZCODE_DISALLOWED_TOOLS，空格或逗号分隔）。
    """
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
    """app-server 子命令与固定旗标。"""
    value = (
        disallowed
        if disallowed is not None
        else disallowed_tools_value(automation_enabled, user_disallowed)
    )
    args = ["app-server", "--stdio"]
    if value:
        args.extend(["--disallowed-tools", value])
    return args


# ---- 环境变量注入 ----


def personal_provider_path(zcode_home: str | None = None) -> str:
    """个人 provider 表路径（CLI 自己的默认位置，文件不存在也合法）。"""
    home = zcode_home if zcode_home is not None else os.environ.get("ZCODE_HOME")
    base = home if home else str(Path.home() / ".zcode")
    return str(Path(base) / "v2" / "provider_config.json")


def provider_env(entry: str, zcode_home: str | None = None) -> dict[str, str]:
    """入口旁的 provider 表环境变量（两个必须同时注入，缺一不可）。

    查找顺序：<入口目录>/provider/ → <入口目录>/../config/provider/（安装包
    布局）。附近没有任何 provider 表时返回 {}（老版本 CLI / PATH 安装不需要
    注入，凭空指一个不存在的路径反而会让 CLI 拒绝启动）。
    """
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
    """把 ZCODE_HOME（拼写为 …/.zcode）翻译成后端认识的 ZCODE_DATA_BASE_DIR。

    后端契约是「.zcode 的父目录」；目录名不是 .zcode 时无法投影，保持不设并
    记录告警，让不一致暴露出来而不是悄悄接错数据树。
    """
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


# ---- 总装 ----


def resolve_launch(
    zcode_bin_env: str | None = None,
    bundled: list[str] | None = None,
    zed_base: str | None = None,
    platform: str | None = None,
) -> ZcodeLaunch:
    """解析完整启动链路；入口或 Node 全部落空抛 StartupCheckError（退出码 2）。

    错误信息列出全部探测过的候选路径，供排障一眼看清缺了哪一环。
    """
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
        # 非 JS 入口（PATH 上的命令或包装脚本）：按它自己声明的解释器执行。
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
    """安装探测：返回 (可用, 人类可读详情)。providers list 与启动自检共用。

    两道闸门：① 启动链路（入口 / node / provider 表，决定进程能否起来）；
    ② 模型凭据可用性（决定 turn 能否跑通）——zcode 后端的账号模型需要宿主
    供给计划 API key，本机没有任何可供给凭据时 turn 必然失败，在这里如实报
    不可用（run / probe / metadata 的启动自检以退出码 2 失败），而不是跑到
    turn 中段才报错。
    """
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
