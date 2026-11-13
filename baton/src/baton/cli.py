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
            f"对话槽位不合法：{value!r}（须匹配 {CONVERSATION_PATTERN.pattern}，main 表示主槽）"
        )
    return value


def _bool_value(value: str) -> bool:
    """布尔取值解析（--decline-mode-switch=true/false；其他取值转用法错误）。"""
    lowered = value.strip().lower()
    if lowered in ("true", "1", "yes"):
        return True
    if lowered in ("false", "0", "no"):
        return False
    raise argparse.ArgumentTypeError(f"布尔取值不合法：{value!r}（只接受 true / false）")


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
            parser.error(f"{option_string} 只能出现一次")
        setattr(namespace, self.dest, values)


# 六个命令的一句话说明
COMMANDS: list[tuple[str, str]] = [
    ("run", "正式入口：由 server 按 turn spawn 的内部子进程"),
    ("probe", "调试入口：不连 server，本地直接跑一个 turn"),
    ("providers", "查看内置 catalog 与本机可用状态"),
    ("doctor", "自检：server 可达性 / 安装状态 / 日志目录可写性"),
    (
        "metadata",
        "能力探测：输出 provider 的 models / agents / skills / commands / thought_levels 清单",
    ),
    (
        "sync",
        "扩展配置同步：读 manifest 按布局表写入各 provider 的原生配置文件（不连 server）",
    ),
]

# 占位处理（按规划逐阶段交付）；六个命令均已实现（run P2 / probe P1 /
# providers P1 / doctor P5 / metadata M4 / sync E1），无占位命令
_NOT_IMPLEMENTED: set[str] = set()


def _cmd_not_implemented(args: argparse.Namespace) -> int:
    """未实现命令的占位处理：明确告知调用方。"""
    print(f"baton {args.command} 尚未实现，将在后续阶段交付。")
    return 1


def build_parser() -> argparse.ArgumentParser:
    """构建命令行解析器，供命令行入口与测试复用。"""
    parser = argparse.ArgumentParser(
        prog="baton",
        description="agent wrapper：对接各种 agent，把输出归一化后上报给本地 server。",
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
            sub.add_argument("--provider", required=True, help="内置 catalog 条目名")
            sub.add_argument("--session", required=True, help="chat session id")
            sub.add_argument("--workdir", required=True, help="agent 会话的工作目录（必传）")
            sub.add_argument(
                "--server-url",
                default=None,
                help="server 地址（也可经 BATON_SERVER_URL 注入）",
            )
            sub.add_argument(
                "--agent",
                default=None,
                help="切换到该 agent（metadata 中 mode 型条目的 id，可选；"
                "省略 = provider 默认；未知 id 启动自检失败退出码 2）",
            )
            sub.add_argument(
                "--thought-level",
                default=None,
                help="设置推理力度档位（metadata thought_levels 值域中的值，可选；"
                "省略 = 不调整；无法生效降级 error 事件，不阻断 turn）",
            )
            sub.add_argument(
                "--model",
                default=None,
                help="指定模型（metadata models 条目的 id，provider_id/model_id 形态，可选；"
                "省略 = provider 自身缺省行为；无法生效降级 error 事件，不阻断 turn）",
            )
            sub.add_argument(
                "--conversation",
                default=None,
                action=NoRepeatAction,
                type=_conversation_value,
                help="对话槽位（可选；缺省不传 = 主槽 main，行为与此前完全一致；"
                "编排场景每个步骤一个槽位，同槽位跨 turn 续接 agent 会话）",
            )
            sub.add_argument(
                "--decline-mode-switch",
                type=_bool_value,
                default=True,
                help="自动拒绝 zcode 的模式切换审批请求（ExitPlanMode 反向请求，"
                "默认开启；传 --decline-mode-switch=false 恢复人工审批。"
                "仅 zcode 生效，其他 provider 忽略）",
            )
            sub.set_defaults(func=run_entry)
        elif name == "probe":
            sub = subparsers.add_parser(name, help=help_text)
            sub.add_argument("--provider", required=True, help="内置 catalog 条目名")
            # --session 必传，与 run 同名同义（对齐正式契约，多 turn 复用的验证入口）
            sub.add_argument("--session", required=True, help="chat session id")
            sub.add_argument("--workdir", required=True, help="agent 会话的工作目录（必传）")
            # --prompt 是「argv 不传内容」规则的唯一调试例外（决策 22）
            sub.add_argument("--prompt", required=True, help="本 turn 的 prompt 文本")
            sub.add_argument(
                "--fresh",
                action="store_true",
                help="忽略并清除该 session 的 debug 缓存后全新开始",
            )
            # --agent 属补缺（设计 D9：当初决策 11 只给 run 实现，probe 遗漏）
            sub.add_argument(
                "--agent",
                default=None,
                help="切换到该 agent（与 run 同义同错；未知 id 启动自检失败退出码 2）",
            )
            sub.add_argument(
                "--thought-level",
                default=None,
                help="设置推理力度档位（与 run 同义；无法生效时打降级 error 行，不阻断）",
            )
            sub.add_argument(
                "--model",
                default=None,
                help="指定模型（与 run 同义；无法生效时打降级 error 行，不阻断）",
            )
            sub.add_argument(
                "--decline-mode-switch",
                type=_bool_value,
                default=True,
                help="自动拒绝 zcode 的模式切换审批请求（与 run 同义同缺省）",
            )
            sub.set_defaults(func=probe_entry)
        elif name == "providers":
            sub = subparsers.add_parser(name, help=help_text)
            sub.add_argument(
                "action",
                nargs="?",
                default="list",
                choices=["list"],
                help="目前只支持 list",
            )
            sub.add_argument(
                "--json",
                action="store_true",
                help="机器可读快照（providers[]；podium 定期探测用，Issue #178）",
            )
            sub.set_defaults(func=_cmd_providers_list)
        elif name == "metadata":
            sub = subparsers.add_parser(name, help=help_text)
            # 位置参数缺省 = 全量形态（遍历全部 catalog 条目，退出码恒 0）
            sub.add_argument(
                "provider",
                nargs="?",
                default=None,
                help="只采集该 provider（缺省遍历全部 catalog 条目）",
            )
            sub.add_argument(
                "--workdir",
                default=None,
                help="采集该目录下的能力视图（缺省为中立目录，仅全局能力）",
            )
            sub.add_argument(
                "--json",
                action="store_true",
                help="机器可读的结构化输出（默认为人类可读格式）",
            )
            sub.set_defaults(func=metadata_entry)
        elif name == "sync":
            sub = subparsers.add_parser(name, help=help_text)
            sub.add_argument(
                "--manifest",
                required=True,
                help="同步材料 manifest.json 的路径（skills / agents 包以所在目录为基准）",
            )
            sub.add_argument(
                "--provider",
                action="append",
                default=None,
                help="限定本轮同步范围（可多次；缺省处理 manifest 里的全部 provider）",
            )
            sub.add_argument(
                "--dry-run",
                action="store_true",
                help="计算全部动作但不写盘（结果 action 取 planned）",
            )
            sub.add_argument(
                "--json",
                action="store_true",
                help="机器可读结果（默认为人类可读：逐 provider 逐目标一行）",
            )
            sub.add_argument(
                "--home",
                default=None,
                help="布局表路径中 ~ 的展开基准（缺省真实 $HOME；测试与隔离用）",
            )
            sub.set_defaults(func=sync_entry)
        else:  # doctor
            sub = subparsers.add_parser(name, help=help_text)
            sub.add_argument(
                "--server-url",
                default=None,
                help="server 地址（也可经 BATON_SERVER_URL 注入；未配置则跳过该检查）",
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
