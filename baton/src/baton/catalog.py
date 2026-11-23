"""内置 provider catalog 与安装校验。

catalog 是准入闸门（决策 5 / 设计文档 §3.1）：启动参数指定的 provider 名必须命中
随代码发布的内置条目，再做本机安装校验（可执行文件可达）。
未命中或未安装即报错退出（退出码 2），不连 server。

catalog 条目字段：
    name          provider 名（启动参数 --provider 用）
    mode          接入方式：acp | traex | exec | zcode | cursor | codex
    command       agent 可执行文件名或绝对路径
    args          启动参数（含 full access flag，P3 实测后录入）
    compat_patch  兼容补丁：auto | 补丁名 | none
    missing       已知缺失项 → fidelity=partial 的静态判定依据
    output_mode   stream | message（聚合在 server，baton 的 message 模式为可选开关）
    metadata_collectors  采集通道声明（有序，首个为主通道；空 = 不支持 metadata 采集）
    default_mode  acp 模式专用：无 --agent 时建会话后默认切换的模式（如 yolo）
    auth_probe    安装探测通过后追加的登录态探测实现名
    usage_telemetry  turn 结束后从 agent 本地遥测补齐计费 token 的实现名（目前仅 "kimi-wire"）
    title_read       resume 时从 agent 本地状态读回会话标题的实现名（目前仅 "kimi-state"）

可执行文件的解析顺序固定四层（设计决定 D-7 三层 + Issue #174 内置候选）：
本地覆盖（配置里的路径）> 环境变量 BATON_PROVIDER_BIN_<provider 名大写> >
PATH 查找 > 内置候选（条目声明的官方安装位置，零配置兜底）。四层全失败时报错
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

# 各层的名字（doctor 输出与报错里用）
SOURCE_OVERRIDE = "local override"
SOURCE_ENV = "environment variable"
SOURCE_PATH = "PATH lookup"
SOURCE_BUILTIN = "builtin candidate"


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
    # 内置候选位置（第四层解析，Issue #174）：该 provider 官方安装方式的已知
    # 可执行文件位置，按优先级排列，支持 ~ 展开。产品要求是零配置——DMG 安装
    # 后用户不做任何配置，baton 必须自己发现已安装的 provider；官方安装不进
    # PATH 的（kimi 的 ~/.kimi-code/bin、cursor 的 ~/.local/bin）与装在应用包
    # 内的（codex 的 ChatGPT.app 内嵌版）靠这一层命中。缺省空 = 不做内置候选
    # 解析（该 provider 官方安装方式天然进 PATH，或像 zcode 一样走自己的链）。
    builtin_candidates: tuple[str, ...] = ()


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
        # 官方安装脚本装 ~/.opencode/bin（不进 PATH）；brew / npm 全局装的两个
        # 标准位置（一般已在 PATH，候选只是兜底）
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
    # 二进制官方安装位置 ~/.kimi-code/bin/kimi 不在 PATH（providers.md 实测：
    # 官方安装不会把它加入 shell 配置的 PATH），由内置候选层直接命中——零配置
    # 原则（Issue #174）：用户不应为此配环境变量或本地覆盖。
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
        # KIMI_CODE_HOME 自定义安装目录属高级配置（用户显式设置环境变量时
        # 顺带配 BATON_PROVIDER_BIN_KIMI 即可），内置候选只兜官方缺省位置。
        builtin_candidates=("~/.kimi-code/bin/kimi",),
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
        # 官方安装脚本（curl https://cursor.com/install | bash）把二进制装在
        # ~/.local/share/cursor-agent/versions/<版本>/ 并在 ~/.local/bin 建两个
        # 等价软链——软链目录不保证在 PATH 上，候选兜底
        builtin_candidates=(
            "~/.local/bin/cursor-agent",
            "~/.local/bin/agent",
        ),
    ),
    # OpenAI Codex CLI：无原生 ACP，mode=codex 走 app-server 私有方言（行分隔
    # JSON-RPC 2.0，协议带官方 JSON Schema 生成命令）。通道选型与真机实测见
    # baton/docs/providers.md「codex provider」一节。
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
        # ChatGPT.app 内嵌版不在 PATH（本机形态，0.167.0-alpha.4.1 实测：
        # /Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/
        # Contents/MacOS/codex），独立安装版（brew / npm 全局）天然在 PATH。
        # 候选顺序与 zcode 的解析链一致：系统级 /Applications 优先于用户级
        # ~/Applications；~/.codex/bin 是官方安装脚本的候选位（存在性检查，
        # 不存在即跳过）
        builtin_candidates=(
            "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex",
            "~/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex",
            "~/.codex/bin/codex",
        ),
    ),
}


def resolve(name: str) -> ProviderEntry:
    """按名取 catalog 条目；未命中即抛启动自检错误（退出码 2）。"""
    entry = CATALOG.get(name)
    if entry is None:
        known = ", ".join(sorted(CATALOG)) or "(empty)"
        raise StartupCheckError(
            f"provider not in the built-in catalog: {name} (available: {known})"
        )
    return entry


@dataclass(frozen=True)
class BinaryResolution:
    """provider 可执行文件的解析结果。

    path 是解析出的绝对路径（没解析到时是空串）；source 是命中哪一层；
    attempts 逐条记下各层的尝试结果——报错时原样列出。
    """

    path: str = ""
    source: str = ""
    attempts: tuple[str, ...] = ()


def provider_bin_env_name(provider_name: str) -> str:
    """环境变量名：BATON_PROVIDER_BIN_<provider 名大写>（如 BATON_PROVIDER_BIN_KIMI）。"""
    return ENV_PROVIDER_BIN_PREFIX + provider_name.upper()


def resolve_provider_binary(entry: ProviderEntry) -> BinaryResolution:
    """按四层顺序解析 provider 的可执行文件。

    顺序固定（设计决定 D-7 三层 + Issue #174 的第四层内置候选）：
    1. 本地覆盖——配置（~/.config/baton/baton.toml）里写的 command 是路径时用它，
       优先级最高；写了路径但文件不在就到此为止（不再往下找，既有行为）；
    2. 环境变量 BATON_PROVIDER_BIN_<provider 名大写>——值必须是绝对路径；
    3. PATH 查找（shutil.which）——缺省行为；
    4. 内置候选——条目 builtin_candidates 声明的官方安装位置逐个做存在性检查
       （支持 ~ 展开，先声明先命中）。零配置原则：官方安装不进 PATH 的
       （kimi / cursor）与装在应用包内的（codex 的 ChatGPT.app 内嵌版）靠这层
       直接可用，用户不做任何配置。

    一层都没命中时返回 path 为空的解析结果，附带各层的尝试记录。
    """
    attempts: list[str] = []

    # 第一层：本地覆盖（配置里的路径）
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

    # 第二层：环境变量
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

    # 第三层：PATH 查找
    found = shutil.which(entry.command)
    if found:
        return BinaryResolution(
            path=found,
            source=SOURCE_PATH,
            attempts=tuple(attempts + [f"{SOURCE_PATH}: found {found} in PATH"]),
        )
    attempts.append(f"{SOURCE_PATH}: {entry.command} not found in PATH")

    # 第四层：内置候选（官方安装位置，零配置兜底）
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
    """四层都失败时的报错：说清试过哪几层、怎么修。

    内置候选层未命中说明该 provider 的官方安装位置上也没有可执行文件——大概率
    根本没装或装在非标准位置，报错按这个语义引导。
    """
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
            f"local override has fields that are not allowed: {', '.join(sorted(unknown))} "
            f"(provider: {entry.name})"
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
            raise StartupCheckError(f"output_mode must be stream or message, got: {mode}")
        updates["output_mode"] = mode
    return replace(entry, **updates) if updates else entry
