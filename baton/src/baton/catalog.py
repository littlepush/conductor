"""内置 provider catalog 与安装校验。

catalog 是准入闸门（决策 5 / 设计文档 §3.1）：启动参数指定的 provider 名必须命中
随代码发布的内置条目，再做本机安装校验（可执行文件可达）。
未命中或未安装即报错退出（退出码 2），不连 server。

catalog 条目字段：
    name          provider 名（启动参数 --provider 用）
    mode          接入方式：acp | exec
    command       agent 可执行文件名或绝对路径
    args          启动参数（含 full access flag，P3 实测后录入）
    compat_patch  兼容补丁：auto | 补丁名 | none
    missing       已知缺失项 → fidelity=partial 的静态判定依据
    output_mode   stream | message（聚合在 server，baton 的 message 模式为可选开关）
    metadata_collectors  采集通道声明（有序，首个为主通道；空 = 不支持 metadata 采集）
    default_mode  acp 模式专用：无 --agent 时建会话后默认切换的模式（如 yolo）
    auth_probe    安装探测通过后追加的登录态探测实现名（目前仅 "kimi"）
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field, replace

EXIT_CODE_STARTUP_CHECK_FAILED = 2


class StartupCheckError(Exception):
    """启动自检失败（catalog 未命中 / 未安装 / 配置非法）。对应退出码 2。"""

    exit_code = EXIT_CODE_STARTUP_CHECK_FAILED


@dataclass(frozen=True)
class ProviderEntry:
    """一个 catalog 条目：一种 agent 接入方式的静态描述。"""

    name: str
    mode: str
    command: str
    args: list[str] = field(default_factory=list)
    compat_patch: str = "auto"
    missing: tuple[str, ...] = ()
    output_mode: str = "stream"
    # ---- exec 模式专用字段（mode = "exec" 时生效，§3.5）----
    prompt_via: str = "stdin"  # prompt 下发方式：stdin（推荐）| argv（args 中 {prompt} 占位）
    parser: str = "plain"  # stdout 解析器：plain（整体 assistant 消息，按行流式）| jsonl
    timeout_seconds: float = 600.0  # 超时被杀 → cancelled（§2.12）
    # ---- metadata 能力探测专用字段（设计文档 §4.2）----
    # 采集通道声明，有序：首个是主通道（成败决定退出码），其余是补充通道
    # （失败降级为 warning）。空 = 该 provider 不支持 metadata 采集。
    metadata_collectors: tuple[str, ...] = ()
    # ---- 机制字段（设计 D2 / D3）：缺省 None 时行为与没有这两个字段完全一致 ----
    # acp 模式专用：无 --agent 时，建会话（new / resume / load）后默认切换到的模式。
    # 显式 --agent 永远优先，两者不叠加；new 失败即退出码 2，resume/load 失败降级上报。
    default_mode: str | None = None
    # 安装探测通过后追加的登录态探测实现名（唯一合法值由 providers 层维护）。
    auth_probe: str | None = None


# 内置 catalog：随代码发布，由我们维护。凭空新增 catalog 外 provider 是被禁止的
# （边界：server 被攻破也无法让 baton 执行 catalog 外命令）。
CATALOG: dict[str, ProviderEntry] = {
    # full access 实测结论（v2.0.18，见 baton/docs/providers.md）：opencode 的 ACP
    # 模式无专用 full access flag，默认放行、无授权往返，故 args 只需 ["acp"]。
    "opencode": ProviderEntry(
        name="opencode",
        mode="acp",
        command="opencode",
        args=["acp"],
        compat_patch="auto",
        missing=(),
        metadata_collectors=("acp", "opencode-server"),
    ),
    # zcode：桌面安装包内的 zcode.cjs（无 ACP 支持），mode=zcode 走私有 app-server
    # 方言；command/args 只是展示与异常时的退化形态，真实 argv 由
    # providers/zcode/resolve.py 按本机环境解析（node 解释器 + 安装包入口 +
    # 必需环境变量）。
    "zcode": ProviderEntry(
        name="zcode",
        mode="zcode",
        command="zcode",
        args=["app-server", "--stdio"],
        compat_patch="none",
        # 图片 prompt 不支持（zcode 的 attachments 机制暂未接）；其余能力对齐
        # opencode：流式 / 工具归一 / resume / --agent / --thought-level /
        # usage / metadata 采集。
        missing=("image_prompt",),
        # 主通道 zcode-rpc：session/create 应答的 settings（models / 档位 / mode）；
        # 补充通道 zcode-fs：磁盘发现 skills / commands + 配置文件补 models。
        metadata_collectors=("zcode-rpc", "zcode-fs"),
    ),
    # kimi code CLI：原生 ACP，复用 AcpProvider 主通道。default_mode=yolo：
    # 不实现授权往返的既定约定下，kimi 每个特权工具调用都需要免授权模式
    # （实测 default 模式 Bash 触发 request_permission 且被拒）；且 resume
    # 后行为虽持久、上报的 currentModeId 不可信，故每次建会话都幂等切换。
    # auth_probe=kimi：官方安装出厂即含 api_key 为空的 managed 条目，
    # 未登录机器不能以「可用」状态出现，安装探测后追加登录态探测。
    # compat_patch=auto：按 agentInfo.name="Kimi Code CLI" 匹配 KimiPatch
    # （丢流式片段帧 / content 解嵌套 / 按命令串判断工具行为）。
    # 二进制官方安装位置 ~/.kimi-code/bin/kimi 不一定在 PATH，未收录时用
    # 本地覆盖 command 指向绝对路径（既有机制）。
    "kimi": ProviderEntry(
        name="kimi",
        mode="acp",
        command="kimi",
        args=["acp"],
        compat_patch="auto",
        missing=(),
        metadata_collectors=("acp",),
        default_mode="yolo",
        auth_probe="kimi",
    ),
}


def resolve(name: str) -> ProviderEntry:
    """按名取 catalog 条目；未命中即抛启动自检错误（退出码 2）。"""
    entry = CATALOG.get(name)
    if entry is None:
        known = ", ".join(sorted(CATALOG)) or "（空）"
        raise StartupCheckError(f"provider 未收录于内置 catalog：{name}（可选：{known}）")
    return entry


def check_install(entry: ProviderEntry) -> str | None:
    """安装校验：返回可执行文件的绝对路径；不可达返回 None。"""
    if "/" in entry.command:
        return entry.command if os.path.isfile(entry.command) else None
    return shutil.which(entry.command)


def fidelity_of(entry: ProviderEntry) -> str:
    """保真度静态标定（§2.7 保证 7）：exec 恒为 degraded（无状态兜底）；
    acp 条目标注了缺失项即为 partial，否则 full。运行时不改判。"""
    from baton.events import FIDELITY_DEGRADED, FIDELITY_FULL, FIDELITY_PARTIAL

    if entry.mode == "exec":
        return FIDELITY_DEGRADED
    return FIDELITY_PARTIAL if entry.missing else FIDELITY_FULL


def apply_override(entry: ProviderEntry, override: dict) -> ProviderEntry:
    """把本地覆盖应用到条目上。

    本地覆盖（~/.config/baton/baton.toml 的 [providers.<name>]）仅允许：
    覆盖 command（路径）、追加 extra_args、设置 output_mode。
    不能凭空新增 catalog 外 provider，也不能改 mode / compat_patch。
    """
    unknown = set(override) - {"command", "extra_args", "output_mode"}
    if unknown:
        raise StartupCheckError(
            f"本地覆盖含不允许的字段：{', '.join(sorted(unknown))}（provider: {entry.name}）"
        )
    updates: dict = {}
    if "command" in override:
        updates["command"] = str(override["command"])
    if "extra_args" in override:
        extra = [str(a) for a in override["extra_args"]]
        updates["args"] = [*entry.args, *extra]
    if "output_mode" in override:
        mode = str(override["output_mode"])
        if mode not in ("stream", "message"):
            raise StartupCheckError(f"output_mode 只能是 stream 或 message，得到：{mode}")
        updates["output_mode"] = mode
    return replace(entry, **updates) if updates else entry
