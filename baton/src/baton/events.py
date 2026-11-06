"""上报协议 v1 的事件模型（唯一权威定义）。

全部事件类型、envelope 字段以这里为准，server 侧与 baton 侧共享同一份定义。
协议版本恒为 1（决策 7）：v1 阶段完全不考虑兼容性，字段随需增删。

envelope 结构（设计文档 §2.5）：
    frame          恒为 "event"
    protocol       恒为 1
    event          事件类型（EVENT_* 常量之一）
    event_id       全局唯一 ID（标准 ULID，26 字符 Crockford Base32），去重依据
    ts             baton 生成事件的时刻（ISO 8601，UTC）
    baton_instance 进程随机标识（attach 时上报，重连复用）
    session_id     chat session id（来自启动参数，恒有值；无 turn_id——决策 6）
    agent_session_id  provider 侧 sessionId，排查用，可能为 None
    provider       provider 名
    subagent       可选；子 agent 标识，缺省 None = 主 agent（决策 17）
    cmd_id         可选；事件由某命令引发时回填其 cmd_id
    data           payload（各事件类型的具体内容）
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

PROTOCOL_VERSION = 1

# ---- 事件类型（设计文档 §2.6 的唯一清单）----

EVENT_SESSION_STARTED = "session_started"
EVENT_TURN_STARTED = "turn_started"
EVENT_MESSAGE_CHUNK = "message_chunk"
EVENT_MESSAGE = "message"
EVENT_MESSAGE_END = "message_end"
EVENT_TOOL_CALL = "tool_call"
EVENT_PLAN = "plan"
EVENT_USAGE = "usage"
EVENT_NOTICE = "notice"
EVENT_HUMAN_REQUEST = "human_request"  # agent 发起的人工请求（授权与提问合一）
# agent 在收到决定前自行结束了某条人工请求（如旧版 zcode 对 AskUserQuestion
# 的内置计时器到点自动作答并继续执行；协议文档 §5.2 / §7.1.5）
EVENT_HUMAN_REQUEST_CLOSED = "human_request_closed"
EVENT_SESSION_TITLE = "session_title"  # provider 侧会话标题更新（非 turn 级）
EVENT_TURN_FINISHED = "turn_finished"
EVENT_SESSION_CLOSED = "session_closed"
EVENT_ERROR = "error"

# ---- tool_call 的 action 枚举（行为归一化，设计文档 §2.6.1，稳定集合只加不改）----

ACTION_READ_FILE = "read_file"
ACTION_WRITE_FILE = "write_file"
ACTION_EDIT_FILE = "edit_file"
ACTION_DELETE_FILE = "delete_file"
ACTION_MOVE_FILE = "move_file"
ACTION_SEARCH = "search"
ACTION_EXECUTE = "execute"
ACTION_THINK = "think"
ACTION_FETCH = "fetch"
ACTION_SWITCH_MODE = "switch_mode"
ACTION_SPAWN_SUBAGENT = "spawn_subagent"
ACTION_OTHER = "other"

ACTIONS: frozenset[str] = frozenset(
    {
        ACTION_READ_FILE,
        ACTION_WRITE_FILE,
        ACTION_EDIT_FILE,
        ACTION_DELETE_FILE,
        ACTION_MOVE_FILE,
        ACTION_SEARCH,
        ACTION_EXECUTE,
        ACTION_THINK,
        ACTION_FETCH,
        ACTION_SWITCH_MODE,
        ACTION_SPAWN_SUBAGENT,
        ACTION_OTHER,
    }
)

# ---- tool_call 状态五态机（设计文档 §2.7 保证 4）----

TOOL_STATUS_PENDING = "pending"
TOOL_STATUS_IN_PROGRESS = "in_progress"
TOOL_STATUS_COMPLETED = "completed"
TOOL_STATUS_FAILED = "failed"
TOOL_STATUS_CANCELLED = "cancelled"

# ---- 保真度（静态标定，运行时不改判）----

FIDELITY_FULL = "full"
FIDELITY_PARTIAL = "partial"
FIDELITY_DEGRADED = "degraded"

# ---- ULID 生成（event_id 用）----
# 标准 ULID：48 位毫秒时间戳 + 80 位随机数，Crockford Base32 编码 26 字符。
# 进程内同一生成器保证唯一：同一毫秒内对随机部分做单调递增。

_CROCKFORD_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_LOCK = threading.Lock()
_ULID_LAST_TIME = 0
_ULID_LAST_RAND = 0


def new_event_id() -> str:
    """生成一个全局唯一的 ULID（26 字符），进程内单调递增。"""
    global _ULID_LAST_TIME, _ULID_LAST_RAND
    with _ULID_LOCK:
        ts = int(time.time() * 1000)
        if ts == _ULID_LAST_TIME:
            _ULID_LAST_RAND = (_ULID_LAST_RAND + 1) & ((1 << 80) - 1)
        else:
            _ULID_LAST_TIME = ts
            _ULID_LAST_RAND = int.from_bytes(os.urandom(10), "big")
        value = (_ULID_LAST_TIME << 80) | _ULID_LAST_RAND
    chars = []
    for shift in range(125, -1, -5):  # 128 位 → 26 组 5 位（最高组只占 3 位）
        chars.append(_CROCKFORD_ALPHABET[(value >> shift) & 0x1F])
    return "".join(chars)


def now_ts() -> str:
    """当前时刻，ISO 8601 UTC，毫秒精度（envelope 的 ts 字段）。"""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass
class BatonEvent:
    """一条归一化事件：envelope + payload。"""

    event: str
    data: dict
    baton_instance: str
    session_id: str
    provider: str
    agent_session_id: str | None = None
    subagent: str | None = None
    cmd_id: str | None = None
    event_id: str = field(default_factory=new_event_id)
    ts: str = field(default_factory=now_ts)

    def to_dict(self) -> dict:
        """序列化为上报帧（snake_case 为 baton 自有字段，data 内透传结构保持原生）。"""
        return {
            "frame": "event",
            "protocol": PROTOCOL_VERSION,
            "event": self.event,
            "event_id": self.event_id,
            "ts": self.ts,
            "baton_instance": self.baton_instance,
            "session_id": self.session_id,
            "agent_session_id": self.agent_session_id,
            "provider": self.provider,
            "subagent": self.subagent,
            "cmd_id": self.cmd_id,
            "data": self.data,
        }


def make_event(
    event: str,
    data: dict,
    ctx_session_id: str,
    provider: str,
    baton_instance: str,
    agent_session_id: str | None = None,
    subagent: str | None = None,
    cmd_id: str | None = None,
) -> BatonEvent:
    """便捷构造：填齐 envelope 字段。"""
    return BatonEvent(
        event=event,
        data=data,
        baton_instance=baton_instance,
        session_id=ctx_session_id,
        provider=provider,
        agent_session_id=agent_session_id,
        subagent=subagent,
        cmd_id=cmd_id,
    )
