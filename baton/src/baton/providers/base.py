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
    """本会话是怎么建立的（session_started 的 resumed 字段）。"""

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
