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
    usage_telemetry  turn 结束后从 agent 本地遥测补齐计费 token 的实现名（目前仅 "kimi-wire"）
    title_read       resume 时从 agent 本地状态读回会话标题的实现名（目前仅 "kimi-state"）

可执行文件的解析顺序固定三层（设计决定 D-7）：本地覆盖（配置里的路径）>
环境变量 BATON_PROVIDER_BIN_<provider 名大写> > PATH 查找。三层全失败时报错
说明试过哪几层、怎么修——服务方式启动的进程不读 ~/.profile，PATH 往往不含
~/.kimi-code/bin 这类用户目录，必须显式配置。
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field, replace

from baton.config import CONFIG_FILE

EXIT_CODE_STARTUP_CHECK_FAILED = 2

# 环境变量名的前缀：BATON_PROVIDER_BIN_<provider 名大写>
ENV_PROVIDER_BIN_PREFIX = "BATON_PROVIDER_BIN_"

# 三层的名字（doctor 输出与报错里用）
SOURCE_OVERRIDE = "本地覆盖"
SOURCE_ENV = "环境变量"
SOURCE_PATH = "PATH 查找"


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
    # turn 结束后从 agent 本地遥测补齐计费 token（input_tokens / output_tokens /
    # cache_read_tokens / cache_write_tokens）的实现名（唯一合法值由 providers
    # 层维护）。缺省 None：
    # 不读任何本地遥测，usage 只来自 ACP 通道数据，行为与没有这个字段完全一致。
    # kimi 声明 "kimi-wire"：读取其本地 wire.jsonl（providers/kimi_telemetry.py）。
    usage_telemetry: str | None = None
    # resume 建连时从 agent 本地状态读回会话标题的实现名（唯一合法值由
    # providers 层维护）。缺省 None：不读任何本地状态。kimi 声明
    # "kimi-state"：读其本地 state.json 的 title / titleKind
    # （providers/kimi_title.py）——kimi 无头 ACP 模式没有标题生成触发点
    # （生成只在它的 TUI / 桌面端里发生），且会话锁独占使 baton 持有会话
    # 期间别的 kimi 实例改不了标题，生成标题只能靠下次 resume 读回；
    # 存活窗口内到达的 session_info_update 推送（建会话时的 replaceable
    # 占位）由 acp/normalizer 按同一实现复核后只放行 generated / custom。
    title_read: str | None = None
    # ACP 采集通道在建会话前发送 authenticate 的 methodId（缺省 None 不发）。
    # 必须按条目显式声明而不是「initialize 应答带 authMethods 就发」：kimi
    # 的应答也声明 authMethods（login / terminal 型），但它从不 authenticate
    # 也能工作，通用规则会扰动 kimi。cursor 声明 "cursor_login"（真机实测：
    # 不 authenticate 直接 session/new 报 -32000）。
    auth_method: str | None = None
    # ACP 采集通道（metadata_collectors 首项为 "acp" 时）spawn 用的 argv。
    # 缺省 None 用条目 args——opencode / kimi 的 args 本来就是 ["acp"]，天然
    # 成立；cursor 的 args 是 run 通道（print stream-json）的参数，采集通道
    # 必须显式声明 ("acp",)，否则会把 print 参数错发给 ACP 子命令（进程等
    # stdin 永远不应答，采集超时）。
    metadata_acp_args: tuple[str, ...] | None = None


# 内置 catalog：随代码发布，由我们维护。凭空新增 catalog 外 provider 是被禁止的
# （边界：server 被攻破也无法让 baton 执行 catalog 外命令）。
CATALOG: dict[str, ProviderEntry] = {
    # full access 实测结论（v2.0.18，见 baton/docs/providers.md）：opencode 的 ACP
    # 模式无专用 full access flag，默认放行、工具调用不产生人工请求，故 args
    # 只需 ["acp"]。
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
    # 免授权模式下每个特权工具调用才不产生人工请求（实测 default 模式 Bash
    # 触发 request_permission）；且 resume 后行为虽持久、上报的 currentModeId
    # 不可信，故每次建会话都幂等切换。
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
        # 主通道 acp：models / agents / thought_levels / commands（skills 无 ACP
        # 来源，结构性恒空）；补充通道 kimi-fs：磁盘发现 skills（用户级双目录
        # + 启用插件），补齐主通道产不出 skills 的缺口（Issue #64）。
        metadata_collectors=("acp", "kimi-fs"),
        default_mode="yolo",
        auth_probe="kimi",
        # kimi 不经 ACP 提供计费 token（应答只有 stopReason），turn 结束后从
        # 其本地遥测 wire.jsonl 补齐 input_tokens / output_tokens /
        # cache_read_tokens / cache_write_tokens（providers/kimi_telemetry.py）。
        usage_telemetry="kimi-wire",
        title_read="kimi-state",
    ),
    # cursor 官方 CLI（cursor-agent）：run 走 print stream-json 私有方言
    # （mode=cursor，providers/cursor/），每 turn 一进程、事件逐行翻译成
    # ACP 形态 update 后复用 normalizer，result 事件自带五分类 usage
    # （providers.md「cursor provider」实测记录）。args 是固定参数，
    # --resume/--mode/--model 由会话层按启动参数追加，prompt 经 stdin 下发。
    # metadata 走 ACP 采集器（authenticate 经 auth_method 声明注入）+
    # cursor-fs 磁盘技能通道。auth_probe=cursor：macOS Keychain
    # cursor-access-token 条目存在性（离线、不读凭据内容）。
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
        # 不走 ACP 补丁链（print 通道不经 rpc/handshake），形态由翻译层保证
        compat_patch="none",
        missing=(),
        metadata_collectors=("acp", "cursor-fs"),
        # ACP 采集通道 spawn 专用 argv（args 是 print 参数，采集必须走 acp 子命令）
        metadata_acp_args=("acp",),
        auth_probe="cursor",
        auth_method="cursor_login",
    ),
    # OpenAI Codex CLI：无原生 ACP，mode=codex 走 app-server 私有方言（行分隔
    # JSON-RPC 2.0，协议带官方 JSON Schema 生成命令）。可执行文件有独立发行版
    # （npm / brew 安装的 codex 天然在 PATH），走既有三层解析；ChatGPT.app
    # 内嵌版不在 PATH 时按三层机制的说明配环境变量或本地覆盖。通道选型与
    # 真机实测见 baton/docs/providers.md「codex provider」一节。
    "codex": ProviderEntry(
        name="codex",
        mode="codex",
        command="codex",
        args=["app-server"],
        compat_patch="none",
        missing=(),
        # 单通道即主通道：model/list + skills/list + thread/start 应答
        # （models / skills / 推理档位实例值同源）
        metadata_collectors=("codex-rpc",),
        # auth.json 存在性（离线探测，不读凭据内容）
        auth_probe="codex",
    ),
}


def resolve(name: str) -> ProviderEntry:
    """按名取 catalog 条目；未命中即抛启动自检错误（退出码 2）。"""
    entry = CATALOG.get(name)
    if entry is None:
        known = ", ".join(sorted(CATALOG)) or "（空）"
        raise StartupCheckError(f"provider 未收录于内置 catalog：{name}（可选：{known}）")
    return entry


@dataclass(frozen=True)
class BinaryResolution:
    """provider 可执行文件的解析结果。

    path 是解析出的绝对路径（没解析到时是空串）；source 是命中哪一层；
    attempts 逐条记下三层的尝试结果——报错时原样列出。
    """

    path: str = ""
    source: str = ""
    attempts: tuple[str, ...] = ()


def provider_bin_env_name(provider_name: str) -> str:
    """环境变量名：BATON_PROVIDER_BIN_<provider 名大写>（如 BATON_PROVIDER_BIN_KIMI）。"""
    return ENV_PROVIDER_BIN_PREFIX + provider_name.upper()


def resolve_provider_binary(entry: ProviderEntry) -> BinaryResolution:
    """按三层顺序解析 provider 的可执行文件。

    顺序固定（设计决定 D-7）：
    1. 本地覆盖——配置（~/.config/baton/baton.toml）里写的 command 是路径时用它，
       优先级最高；写了路径但文件不在就到此为止（不再往下找，既有行为）；
    2. 环境变量 BATON_PROVIDER_BIN_<provider 名大写>——值必须是绝对路径；
    3. PATH 查找（shutil.which）——缺省行为。

    一层都没命中时返回 path 为空的解析结果，附带三层的尝试记录。
    """
    attempts: list[str] = []

    # 第一层：本地覆盖（配置里的路径）
    if "/" in entry.command:
        if os.path.isfile(entry.command):
            return BinaryResolution(
                path=entry.command,
                source=SOURCE_OVERRIDE,
                attempts=tuple(attempts + [f"{SOURCE_OVERRIDE}：{entry.command}（文件存在）"]),
            )
        attempts.append(f"{SOURCE_OVERRIDE}：{entry.command}（文件不存在）")
        return BinaryResolution(attempts=tuple(attempts))
    attempts.append(f"{SOURCE_OVERRIDE}：未配置")

    # 第二层：环境变量
    env_name = provider_bin_env_name(entry.name)
    env_value = os.environ.get(env_name, "").strip()
    if not env_value:
        attempts.append(f"{SOURCE_ENV} {env_name}：未设置")
    elif not os.path.isabs(env_value):
        attempts.append(f"{SOURCE_ENV} {env_name}：必须是绝对路径，得到「{env_value}」（已跳过）")
    elif not os.path.isfile(env_value):
        attempts.append(f"{SOURCE_ENV} {env_name}：{env_value}（文件不存在，已跳过）")
    else:
        return BinaryResolution(
            path=env_value,
            source=SOURCE_ENV,
            attempts=tuple(attempts + [f"{SOURCE_ENV} {env_name}：{env_value}（文件存在）"]),
        )

    # 第三层：PATH 查找
    found = shutil.which(entry.command)
    if found:
        return BinaryResolution(
            path=found,
            source=SOURCE_PATH,
            attempts=tuple(attempts + [f"{SOURCE_PATH}：在 PATH 里找到 {found}"]),
        )
    attempts.append(f"{SOURCE_PATH}：PATH 里找不到 {entry.command}")
    return BinaryResolution(attempts=tuple(attempts))


def provider_binary_error(entry: ProviderEntry, resolution: BinaryResolution) -> str:
    """三层都失败时的报错：说清试过哪几层、怎么修。

    服务方式启动（launchctl / systemd）的进程不读 ~/.profile，PATH 里往往没有
    ~/.kimi-code/bin 这类用户目录——这一句必须写进报错，否则用户会一直找
    「明明装了为什么找不到」。
    """
    env_name = provider_bin_env_name(entry.name)
    lines = [
        f"provider {entry.name} 的可执行文件找不到（command：{entry.command}）",
        "已依次尝试三层：",
    ]
    lines.extend(f"  - {attempt}" for attempt in resolution.attempts)
    lines.append("修复办法（任选一种）：")
    lines.append(f"  1. 把 {entry.name} 的安装目录加进启动环境的 PATH")
    lines.append(f"  2. 设环境变量 {env_name}=<可执行文件的绝对路径>（必须是绝对路径）")
    lines.append(f"  3. 在 {CONFIG_FILE} 里写本地覆盖：")
    lines.append(f"     [providers.{entry.name}]")
    lines.append('     command = "<可执行文件的绝对路径>"')
    lines.append(
        "注意：launchctl、systemd 这类服务方式启动的进程不读 ~/.profile，"
        "PATH 往往不含用户自己的安装目录（例如 ~/.kimi-code/bin），必须显式配置。"
    )
    return "\n".join(lines)


def check_install(entry: ProviderEntry) -> str | None:
    """安装校验：返回可执行文件的绝对路径；不可达返回 None。"""
    return resolve_provider_binary(entry).path or None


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
