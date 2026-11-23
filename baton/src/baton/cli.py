"""baton 命令行入口：run / probe / providers / doctor / metadata / sync 六个命令。

- run：正式入口，由 server 按 turn spawn 的内部子进程（P2 已实现）；
- probe：不连 server 的本地调试模式（P1 已实现，见 baton.app.probe_main）；
- providers：查看内置 catalog 与本机可用状态（mode 感知探测；zcode 列出解析出的启动链路）；
- doctor：环境自检（P5 已实现）；
- metadata：能力探测——输出 provider 支持的 models / agents / skills /
  commands / thought_levels 五类清单（M4 已实现，支持 --workdir / --json）；
- sync：扩展配置同步——读 podium 生成的 manifest，按布局表写入各 provider
  的原生配置文件（不连 server，纯本地文件操作）。

用法示例：
    uv run baton --help
    uv run baton probe --provider opencode --session cs_t1 --workdir . --prompt "你好" --fresh
    uv run baton providers list
    uv run baton metadata opencode --workdir . --json
    uv run baton sync --manifest staging/manifest.json --dry-run
"""

from __future__ import annotations

import argparse
import math
import re

from baton import __version__
from baton.app import (
    doctor_entry,
    metadata_entry,
    probe_entry,
    providers_list_entry,
    run_entry,
    sync_entry,
)

# 对话槽位命名（设计 §4.7：编排 job 槽位 = step id，同一步骤名规则；main 为主槽）
CONVERSATION_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def _conversation_value(value: str) -> str:
    """--conversation 取值校验（不合法转 argparse 用法错误，退出码 2）。"""
    if not CONVERSATION_PATTERN.match(value):
        raise argparse.ArgumentTypeError(
            f"invalid conversation slot: {value!r} (must match "
            f"{CONVERSATION_PATTERN.pattern}, main means the main slot)"
        )
    return value


def _timeout_seconds_value(value: str) -> float:
    """--first-token-timeout / --event-gap-timeout 取值校验（正的秒数）。"""
    try:
        seconds = float(value)
    except ValueError:
        seconds = -1.0
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError(
            f"invalid timeout value: {value!r} (must be a positive number of seconds)"
        )
    return seconds


def _bool_value(value: str) -> bool:
    """布尔取值解析（--decline-mode-switch=true/false；其他取值转用法错误）。"""
    lowered = value.strip().lower()
    if lowered in ("true", "1", "yes"):
        return True
    if lowered in ("false", "0", "no"):
        return False
    raise argparse.ArgumentTypeError(
        f"invalid boolean value: {value!r} (only true / false are accepted)"
    )


class NoRepeatAction(argparse.Action):
    """禁止同一选项重复出现（重复传值视为用法错误，退出码 2）。"""

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: object,
        option_string: str | None = None,
    ) -> None:
        if getattr(namespace, self.dest, None) is not None:
            parser.error(f"{option_string} may only appear once")
        setattr(namespace, self.dest, values)


# 六个命令的一句话说明
COMMANDS: list[tuple[str, str]] = [
    ("run", "main entry: an internal process the server spawns per turn"),
    ("probe", "debug entry: run one turn locally without a server"),
    ("providers", "show the built-in catalog and local availability"),
    ("doctor", "self check: server reachability / install status / log directory writability"),
    (
        "metadata",
        "capability probe: list the provider's models / agents / skills / "
        "commands / thought_levels",
    ),
    (
        "sync",
        "extension config sync: read a manifest and write each provider's "
        "native config files per the layout table (no server)",
    ),
]

# 占位处理（按规划逐阶段交付）；六个命令均已实现（run P2 / probe P1 /
# providers P1 / doctor P5 / metadata M4 / sync E1），无占位命令
_NOT_IMPLEMENTED: set[str] = set()


def _cmd_not_implemented(args: argparse.Namespace) -> int:
    """未实现命令的占位处理：明确告知调用方。"""
    print(f"baton {args.command} is not implemented yet and will arrive in a later stage.")
    return 1


def build_parser() -> argparse.ArgumentParser:
    """构建命令行解析器，供命令行入口与测试复用。"""
    parser = argparse.ArgumentParser(
        prog="baton",
        description="agent wrapper: connects to various agents, normalizes "
        "their output, and reports it to the local server.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"baton {__version__}",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    for name, help_text in COMMANDS:
        if name == "run":
            sub = subparsers.add_parser(name, help=help_text)
            # 启动参数契约（决策 18 / §2.2）：argv 只传 id 类短字段，prompt 走 WS 命令下发
            sub.add_argument("--provider", required=True, help="built-in catalog entry name")
            sub.add_argument("--session", required=True, help="chat session id")
            sub.add_argument(
                "--workdir",
                required=True,
                help="working directory for the agent session (required)",
            )
            sub.add_argument(
                "--server-url",
                default=None,
                help="server address (can also come from BATON_SERVER_URL)",
            )
            sub.add_argument(
                "--agent",
                default=None,
                help="switch to this agent (the id of a mode entry in metadata, "
                "optional; omitted = the provider default; an unknown id fails "
                "the startup check with exit code 2)",
            )
            sub.add_argument(
                "--thought-level",
                default=None,
                help="set the reasoning effort level (a value from metadata "
                "thought_levels, optional; omitted = no change; if it cannot be "
                "applied a degraded error event is reported and the turn continues)",
            )
            sub.add_argument(
                "--model",
                default=None,
                help="pick a model (the id of a metadata models entry, in "
                "provider_id/model_id form, optional; omitted = the provider's "
                "default behavior; if it cannot be applied a degraded error "
                "event is reported and the turn continues)",
            )
            sub.add_argument(
                "--conversation",
                default=None,
                action=NoRepeatAction,
                type=_conversation_value,
                help="conversation slot (optional; omitted = the main slot, behavior "
                "stays exactly as before; in orchestration each step gets its own "
                "slot and the same slot reuses the agent session across turns)",
            )
            sub.add_argument(
                "--decline-mode-switch",
                type=_bool_value,
                default=True,
                help="auto-decline mode switch approval requests (the "
                "ExitPlanMode reverse request; on by default; pass "
                "--decline-mode-switch=false to restore manual approval; "
                "affects zcode and acp providers such as kimi, other "
                "providers ignore it)",
            )
            sub.add_argument(
                "--new-session",
                type=_bool_value,
                default=False,
                help="start a fresh native agent session instead of resuming "
                "the stored binding; the new session id replaces the stored "
                "binding through the normal write-back path (intended for the "
                "one fallback attempt after a startup failure; Issue #289; "
                "off by default, so normal runs still resume the stored "
                "session)",
            )
            sub.add_argument(
                "--first-token-timeout",
                type=_timeout_seconds_value,
                default=None,
                action=NoRepeatAction,
                help="abort the turn when no provider activity arrives within "
                "this many seconds of dispatch (first token timeout; Issue #278; "
                "optional; omitted = no limit)",
            )
            sub.add_argument(
                "--event-gap-timeout",
                type=_timeout_seconds_value,
                default=None,
                action=NoRepeatAction,
                help="abort the turn when no provider activity arrives for this "
                "many seconds after the first event (event gap timeout; Issue "
                "#278; optional; omitted = no limit)",
            )
            sub.set_defaults(func=run_entry)
        elif name == "probe":
            sub = subparsers.add_parser(name, help=help_text)
            sub.add_argument("--provider", required=True, help="built-in catalog entry name")
            # --session 必传，与 run 同名同义（对齐正式契约，多 turn 复用的验证入口）
            sub.add_argument("--session", required=True, help="chat session id")
            sub.add_argument(
                "--workdir",
                required=True,
                help="working directory for the agent session (required)",
            )
            # --prompt 是「argv 不传内容」规则的唯一调试例外（决策 22）
            sub.add_argument("--prompt", required=True, help="the prompt text for this turn")
            sub.add_argument(
                "--fresh",
                action="store_true",
                help="ignore and clear this session's debug cache and start fresh",
            )
            # --agent 属补缺（设计 D9：当初决策 11 只给 run 实现，probe 遗漏）
            sub.add_argument(
                "--agent",
                default=None,
                help="switch to this agent (same meaning and same errors as run; an "
                "unknown id fails the startup check with exit code 2)",
            )
            sub.add_argument(
                "--thought-level",
                default=None,
                help="set the reasoning effort level (same meaning as run; if it cannot "
                "be applied a degraded error line is printed, the turn continues)",
            )
            sub.add_argument(
                "--model",
                default=None,
                help="pick a model (same meaning as run; if it cannot be applied a "
                "degraded error line is printed, the turn continues)",
            )
            sub.add_argument(
                "--decline-mode-switch",
                type=_bool_value,
                default=True,
                help="auto-decline mode switch approval requests (same meaning and default as run)",
            )
            sub.set_defaults(func=probe_entry)
        elif name == "providers":
            sub = subparsers.add_parser(name, help=help_text)
            sub.add_argument(
                "action",
                nargs="?",
                default="list",
                choices=["list"],
                help="only list is supported for now",
            )
            sub.add_argument(
                "--json",
                action="store_true",
                help="machine-readable snapshot (providers[]; used by podium's periodic "
                "probe, Issue #178)",
            )
            sub.set_defaults(func=_cmd_providers_list)
        elif name == "metadata":
            sub = subparsers.add_parser(name, help=help_text)
            # 位置参数缺省 = 全量形态（遍历全部 catalog 条目，退出码恒 0）
            sub.add_argument(
                "provider",
                nargs="?",
                default=None,
                help="collect only this provider (default walks all catalog entries)",
            )
            sub.add_argument(
                "--workdir",
                default=None,
                help="collect the capability view under this directory (default is a "
                "neutral directory, global capabilities only)",
            )
            sub.add_argument(
                "--json",
                action="store_true",
                help="machine-readable structured output (default is human-readable)",
            )
            sub.set_defaults(func=metadata_entry)
        elif name == "sync":
            sub = subparsers.add_parser(name, help=help_text)
            sub.add_argument(
                "--manifest",
                required=True,
                help="path to the manifest.json sync material (skills / agents packages "
                "resolve relative to its directory)",
            )
            sub.add_argument(
                "--provider",
                action="append",
                default=None,
                help="limit the sync scope this round (repeatable; default processes "
                "every provider in the manifest)",
            )
            sub.add_argument(
                "--dry-run",
                action="store_true",
                help="compute all actions but write nothing (result action becomes planned)",
            )
            sub.add_argument(
                "--json",
                action="store_true",
                help="machine-readable result (default is human-readable: one line per "
                "provider per target)",
            )
            sub.add_argument(
                "--home",
                default=None,
                help="base directory for expanding ~ in layout table paths (default is "
                "the real $HOME; for tests and isolation)",
            )
            sub.set_defaults(func=sync_entry)
        else:  # doctor
            sub = subparsers.add_parser(name, help=help_text)
            sub.add_argument(
                "--server-url",
                default=None,
                help="server address (can also come from BATON_SERVER_URL; the check is "
                "skipped when not configured)",
            )
            sub.set_defaults(func=doctor_entry)
    return parser


def _cmd_providers_list(args: argparse.Namespace) -> int:
    """providers list：内置 catalog 与本机可用状态。"""
    return providers_list_entry(as_json=bool(getattr(args, "json", False)))


def main(argv: list[str] | None = None) -> int:
    """命令行入口，返回进程退出码。"""
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
