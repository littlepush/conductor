"""消息聚合器（协议 v1 §5.5 聚合规范的服务端实现，设计文档 D7 / §6.2）。

规范（与 baton/src/baton/output_mode.py 同一份，实现位置不同）：
- 聚合键 = `(message_id, role, subagent)`（turn 内 session 恒定，键退化为三元组）；
- 同 message 内按 `block_index` 分组、同块 text 顺序追加；
- 闭合判定：新 message_id / role 变化 / 显式 message_end / turn_finished /
  进程退出兜底冲刷；
- 单缓冲（行为与 baton MessageAggregator 对齐）：同一时刻只有一条消息在流，
  键变化即闭合旧消息、开新缓冲——「同 message_id 而 role 变化」因此产出两条
  消息行（messages 唯一索引含 role，二者共存互不覆盖）；
- `synthetic_message_id` 取首 chunk 的透传值（区分 baton 合成 ID 与 agent 自带 ID）；
- 非 text 块（resource_link 等）原样保留在 content；text = 全部 text 块拼接；
- started_at = 首 chunk 的 ts；ended_at = 闭合触发 chunk 的 ts；
  进程退出兜底冲刷时 ended_at = None（未闭合，§7.1）。

本模块是纯逻辑（不碰 SQL、不做 IO），可穷举单测。

用法示例：
    agg = TurnAggregator()
    closed = agg.feed_chunk(message_id="m1", role="assistant", subagent=None,
                            block_index=0, content={"type": "text", "text": "现在"},
                            ts="2026-10-16T08:30:12.345Z", synthetic=False)
    ...
    row = agg.flush(ts=None)  # 进程退出兜底：未闭合消息冲刷，ended_at=None
"""

from __future__ import annotations

from dataclasses import dataclass, field

# 工具调用的终态集合（ended_at 记账用）
TOOL_TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})


@dataclass
class AggregatedMessage:
    """一条闭合的消息（store.insert_message 的入参载体）。"""

    message_id: str
    role: str
    subagent: str | None
    synthetic: bool
    content: list[dict]
    text: str
    started_at: str
    ended_at: str | None

    def to_api(self, *, id: int, turn_id: str, session_id: str, origin: str) -> dict:
        """聚合行 → API/推送帧形态（同历史接口条目，§7.2）。"""
        return {
            "id": id,
            "turn_id": turn_id,
            "session_id": session_id,
            "message_id": self.message_id,
            "role": self.role,
            "subagent": self.subagent,
            "origin": origin,
            "content": self.content,
            "text": self.text,
            "synthetic_message_id": self.synthetic,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
        }


@dataclass
class _Buffer:
    """单缓冲：一条正在流式拼接的消息。"""

    message_id: str
    role: str
    subagent: str | None
    synthetic: bool
    started_at: str
    blocks: dict[int, dict] = field(default_factory=dict)

    @property
    def key(self) -> tuple[str, str, str | None]:
        return (self.message_id, self.role, self.subagent)


def _block_text(blocks: dict[int, dict]) -> tuple[list[dict], str]:
    """按 block_index 顺序产出 content 列表与 text 拼接。"""
    content: list[dict] = []
    for index in sorted(blocks):
        block = blocks[index]
        if block["type"] == "text":
            content.append({"type": "text", "text": "".join(block["parts"])})
        else:
            content.extend(block["entries"])
    text = "".join(
        item.get("text", "")
        for item in content
        if isinstance(item, dict) and item.get("type") == "text"
    )
    return content, text


class TurnAggregator:
    """单 turn 的聚合器：chunk 流进、闭合消息行出（store 落库由调用方做）。"""

    def __init__(self) -> None:
        self._buf: _Buffer | None = None

    # ---- 喂入 ----

    def feed_chunk(
        self,
        *,
        message_id: str,
        role: str,
        subagent: str | None,
        block_index: int,
        content: dict,
        ts: str,
        synthetic: bool,
    ) -> AggregatedMessage | None:
        """喂一条 message_chunk；键切换时返回被闭合的旧消息（否则 None）。"""
        key = (message_id, role, subagent)
        closed: AggregatedMessage | None = None
        if self._buf is not None and key != self._buf.key:
            closed = self._flush(ts)
        if self._buf is None:
            self._buf = _Buffer(
                message_id=message_id,
                role=role,
                subagent=subagent,
                synthetic=synthetic,
                started_at=ts,
            )
        # 共同路径：本 chunk 写入当前缓冲（切换后本 chunk 属于新消息）
        try:
            index = int(block_index)
        except (TypeError, ValueError):
            index = 0
        if not isinstance(content, dict):
            content = {"type": "unknown", "value": content}
        block = self._buf.blocks.get(index)
        if block is None:
            block = {
                "type": content.get("type") if isinstance(content.get("type"), str) else "unknown",
                "parts": [],
                "entries": [],
            }
            self._buf.blocks[index] = block
        if block["type"] == "text" and content.get("type") == "text":
            block["parts"].append(str(content.get("text", "")))
        else:
            block["entries"].append(content)
        return closed

    def feed_message(
        self,
        *,
        message_id: str,
        role: str,
        subagent: str | None,
        content: list[dict],
        ts: str,
        synthetic: bool,
    ) -> tuple[AggregatedMessage | None, AggregatedMessage]:
        """message 事件直通（自带闭合语义）：先冲刷当前缓冲，再产出完整消息行。"""
        closed = self._flush(ts)
        if not isinstance(content, list):
            content = []
        text = "".join(
            item.get("text", "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        )
        return closed, AggregatedMessage(
            message_id=message_id,
            role=role,
            subagent=subagent,
            synthetic=synthetic,
            content=content,
            text=text,
            started_at=ts,
            ended_at=ts,
        )

    def feed_message_end(self, ts: str) -> AggregatedMessage | None:
        """显式闭合（message_end）：产出当前缓冲（无缓冲返回 None）。"""
        return self._flush(ts)

    def flush(self, ts: str | None) -> AggregatedMessage | None:
        """turn_finished / 进程退出兜底冲刷：ts=None 表示未闭合（ended_at=None）。"""
        return self._flush(ts)

    # ---- 内部 ----

    def _flush(self, ts: str | None) -> AggregatedMessage | None:
        if self._buf is None:
            return None
        buf = self._buf
        self._buf = None
        content, text = _block_text(buf.blocks)
        return AggregatedMessage(
            message_id=buf.message_id,
            role=buf.role,
            subagent=buf.subagent,
            synthetic=buf.synthetic,
            content=content,
            text=text,
            started_at=buf.started_at,
            ended_at=ts,
        )


def tool_call_row_from_event(*, turn_id: str, session_id: str, data: dict, ts: str) -> dict | None:
    """tool_call 事件快照 → tool_calls 行（覆盖写；缺 tool_call_id 返回 None）。"""
    tool_call_id = data.get("tool_call_id") or data.get("toolCallId")
    if not isinstance(tool_call_id, str) or not tool_call_id:
        return None
    raw = data.get("raw")
    status = data.get("status")
    return {
        "turn_id": turn_id,
        "tool_call_id": tool_call_id,
        "session_id": session_id,
        "title": data.get("title"),
        "name": data.get("name"),
        "kind": data.get("kind"),
        "action": data.get("action"),
        "targets": data.get("targets") or [],
        "status": status if isinstance(status, str) else None,
        "background": bool(data.get("background")),
        "content": data.get("content"),
        "locations": data.get("locations"),
        "raw": raw if isinstance(raw, dict) else None,
        "ts": ts,
        "terminal": status in TOOL_TERMINAL_STATUSES,
    }
