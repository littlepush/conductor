"""Provider / AgentSession 接口定义（设计文档 §3.2）。

provider = 一种 agent 接入方式的完整封装。baton 每个进程只服务一个 provider、
一个 turn；接口围绕这个模型设计，不做常驻生命周期管理。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Protocol

if TYPE_CHECKING:
    from baton.events import BatonEvent

# 恢复方式：new（全新）/ resume（不 replay，首选）/ load（replay 流吞掉，退化）
ResumeKind = Literal["new", "resume", "load"]


@dataclass(frozen=True)
class Binding:
    """binding 查询结果：provider_session_id；None = 查无（等价 server 404）。"""

    agent_session_id: str | None


@dataclass(frozen=True)
class TurnContext:
    """单 turn 的上下文：携带启动参数中的 session_id / provider，保证 envelope 回填。

    无 turn_id（决策 6）：turn 与 baton 进程一一对应，turn id 由 server 自持。
    conversation 是对话槽位（设计 §4.7，C2 增补）：缺省 main 等价既有行为；
    编排场景每个步骤一个槽位，供 agent 会话寻址链路按槽位续接。
    """

    session_id: str
    provider: str
    conversation: str = "main"


class Provider(Protocol):
    """一种 agent 接入方式的完整封装。"""

    name: str
    mode: str

    async def start(self) -> None:
        """启动自检：catalog 命中、配置合法、安装校验。不 spawn 进程。"""
        ...

    async def open_session(
        self,
        workdir: str,
        binding: Binding | None,
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        *,
        human_request_wait: bool = True,
    ) -> AgentSession:
        """spawn → initialize（含补丁匹配）→ resume / load（吞 replay）/ new。

        workdir 作为 ACP session 的 cwd（决策 18：--workdir 必传）；
        binding 为 None 时 new，成功后由调用方负责写回 binding；
        agent 非空时在会话建立后、session_started 上报前切换 mode
        （评审决策 11；未知 agent → StartupCheckError，退出码 2）；
        thought_level 非空时同位设置推理力度档位（设计 D3/D4）：
        无法生效时降级不抛异常，原因记录在 session.thought_level_apply_error；
        model 非空时同位指定模型（metadata models 条目的 id，Issue #21）：
        无法生效时降级不抛异常，原因记录在 session.model_apply_error；
        human_request_wait 为 False 时表示没有 server 可询问（probe 调试模式）：
        人工请求照样上报，但不挂起等待，直接以终止语义应答 agent。
        """
        ...

    async def stop(self) -> None:
        """回收 provider 持有的资源（一般无）。"""
        ...


class AgentSession(Protocol):
    """一次 provider 会话：执行 turn、产出归一化事件流。"""

    agent_session_id: str
    resumed: ResumeKind
    """How this session was established (the resumed field of session_started)."""

    def prompt(self, turn: TurnContext, blocks: list[dict]) -> AsyncIterator[BatonEvent]:
        """执行一个 turn，产出归一化事件流（含合成的 turn_finished）。

        事件顺序承诺：turn_started → 内容/工具/计划事件 → turn_finished。
        """
        ...

    async def cancel(self) -> None:
        """取消在途 turn（ACP：session/cancel 通知）。"""
        ...

    def resolve_human_request(
        self,
        request_id: object,
        action: object,
        choice: object,
        text: object,
    ) -> bool:
        """执行 server 下发的人工请求决定（human_request_resolve 命令）。

        返回 True 表示找到了对应的挂起请求并已唤醒等待方；False 表示找不到
        （迟到的决定，幂等回绝）。没有人工请求能力的 provider 恒返回 False。
        """
        ...

    async def close(self) -> None:
        """结束会话并终止 agent 子进程。"""
        ...


def kill_child_sync(session: Any) -> None:
    """同步立即终止会话的 agent 子进程（父死路径专用，设计红线：不留孤儿）。

    场景：server（父）死亡 → 没有事件循环可跑 async 清理（close/cancel 都是
    async）——必须走同步 kill。两个实现（AcpSession / ExecSession）都提供
    同名的同步 kill_child()；本函数按鸭子类型调用，缺失则静默跳过。
    """
    kill = getattr(session, "kill_child", None)
    if callable(kill):
        kill()


def build_turn_usage(tokens_usage: dict | None, last_usage_update: dict | None) -> dict | None:
    """组装 turn_finished.usage 的协议载荷（报告协议 v1 §5.2）。

    键形 `{"input_tokens"?, "output_tokens"?, "cache_read_tokens"?,
    "cache_write_tokens"?, "reasoning_output_tokens"?, "used"?, "size"?,
    "cost"?}`：只写有数据的键，全无数据时整体为 None（消费方按可空对象
    处理）。只加键不删键，旧消费方不受影响。

    五类 token 互斥（与 kimi-builders/usage 的本地快照 v1 同口径）：
    总量 = input + output + cache_read + cache_write + reasoning_output；
    input_tokens 不含缓存读也不含缓存写，output_tokens 不含推理输出。

    - tokens_usage：turn 终态携带的计费级用量（ACP 取 session/prompt 应答的
      usage；zcode 取 turn.completed 的 usage），真机字段名 inputTokens /
      outputTokens（opencode v2.1.2 / zcode 3.15.3 实测一致），映射为协议键；
      agent 不提供（如 kimi 2.1.1 应答只有 stopReason）时不出键。
      input_tokens 的统一含义是「不含缓存读取、也不含缓存写入的输入」：
      opencode 的 inputTokens 原生不含 cachedReadTokens；zcode 的 inputTokens
      含 cacheReadTokens、outputTokens 含 reasoningTokens，由 zcode 会话层
      先减掉再交到这里（2026-11-06 统一口径）。cachedReadTokens 映射为
      cache_read_tokens（kimi 由本地遥测直接补协议键，不经本函数）；
      cacheWriteTokens（zcode）映射为 cache_write_tokens；reasoningTokens
      （zcode）与 thoughtTokens（opencode）都映射为 reasoning_output_tokens
      ——opencode 的 thoughtTokens 与 outputTokens 不相交（v2.1.2 实测样本：
      input+output+thought+cachedRead = totalTokens），不需先减；
      cursor（print 模式 result 事件，2026.11.05-86047df 真机）的键形是
      inputTokens / outputTokens / cacheReadTokens（无 d）/ cacheWriteTokens /
      reasoningTokens，且 inputTokens 不含 cacheReadTokens（实测样本 76 <
      12288，数学上不可能包含）——全部直接映射、不需做减法；
    - last_usage_update：turn 期间最后一条 usage_update（会话级累计值的汇总），
      提供 used / size / cost；cost 为 null 时不出键（zcode 无费用数据）。
    """
    usage: dict = {}
    if isinstance(tokens_usage, dict):
        for src_key, dst_key in (
            ("inputTokens", "input_tokens"),
            ("outputTokens", "output_tokens"),
            ("cachedReadTokens", "cache_read_tokens"),
            # cursor（print 模式 result 事件）与 zcode 同名但无 d，两个真机名
            # 都认；先到先得的写法只是防御（同一家不会两个键都带）
            ("cacheReadTokens", "cache_read_tokens"),
            # codex（app-server tokenUsage.last 累计，0.167.x 实测）：键形
            # cachedInputTokens / cacheWriteInputTokens / reasoningOutputTokens，
            # inputTokens 原生不含缓存读取（总量等式可证），全部直接映射
            ("cachedInputTokens", "cache_read_tokens"),
            ("cacheWriteTokens", "cache_write_tokens"),
            ("cacheWriteInputTokens", "cache_write_tokens"),
            # reasoning 的四个真机名（zcode / opencode / cursor / codex）映射
            # 同一协议键；同一家不会同时出现，先到先得的写法只是防御
            ("reasoningTokens", "reasoning_output_tokens"),
            ("thoughtTokens", "reasoning_output_tokens"),
            ("reasoningOutputTokens", "reasoning_output_tokens"),
        ):
            value = tokens_usage.get(src_key)
            if isinstance(value, (int, float)) and dst_key not in usage:
                usage[dst_key] = int(value)
    if isinstance(last_usage_update, dict):
        for key in ("used", "size", "cost"):
            value = last_usage_update.get(key)
            if value is not None:
                usage[key] = value
    return usage or None
