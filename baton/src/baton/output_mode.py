"""stream / message 模式（设计文档 §2.10 / 聚合规范 §2.8）。

stream（默认）：message_chunk 增量上行，聚合在 server 端执行（正式路径）；
message：baton 按 §2.8 同一份聚合规范在本地合成完整 message 事件后上行
（弱网 / 批处理 / 过渡期可选，经 catalog 条目或本地覆盖 output_mode 配置）。

两模式共享同一 envelope 与同一份聚合规范——规范只有一份，实现位置可切换。
聚合键 = (message_id, subagent)；同 block_index 同块（text 顺序追加）；
闭合判定：出现新 message_id / role 变化 / 显式 message_end / turn_finished。
message 事件自带闭合语义，无需 message_end；data 携带首 chunk 的
synthetic_message_id（server 侧区分 baton 合成 ID 与 agent 自带 ID）。
"""

from __future__ import annotations

from collections.abc import AsyncIterator

from baton.events import (
    EVENT_MESSAGE,
    EVENT_MESSAGE_CHUNK,
    EVENT_MESSAGE_END,
    EVENT_TURN_FINISHED,
    BatonEvent,
    make_event,
)


class MessageAggregator:
    """把 message_chunk 流聚合为完整 message 事件（其余事件原样放行）。"""

    def __init__(self) -> None:
        self._buf: dict | None = None

    def feed(self, event: BatonEvent) -> list[BatonEvent]:
        """喂入一条事件，返回 0..n 条输出事件。"""
        if event.event == EVENT_MESSAGE_CHUNK:
            return self._feed_chunk(event)
        if event.event == EVENT_TURN_FINISHED:
            flushed = self._flush(event)
            return [flushed, event] if flushed is not None else [event]
        if event.event == EVENT_MESSAGE_END:
            # 显式闭合：产出 message 后丢弃 message_end（自带闭合语义，无需重复）
            flushed = self._flush(event)
            return [flushed] if flushed is not None else []
        if event.event == EVENT_MESSAGE:
            # 完整消息直通（exec plain 场景），先冲刷当前缓冲避免乱序
            flushed = self._flush(event)
            return [flushed, event] if flushed is not None else [event]
        return [event]

    # ---- 内部 ----

    def _feed_chunk(self, event: BatonEvent) -> list[BatonEvent]:
        data = event.data
        key = (data.get("message_id"), data.get("role"), event.subagent)
        rest: list[BatonEvent] = []
        if self._buf is not None and key != self._buf["key"]:
            flushed = self._flush(event)
            rest = [flushed] if flushed is not None else []
        if self._buf is None:
            self._start(event, key)
        # 共同路径：把本 chunk 写入当前缓冲（切换后本 chunk 属于新消息）
        block_index = int(data.get("block_index", 0))
        content = data.get("content")
        block = self._buf["blocks"].get(block_index)
        if block is None:
            block = {"type": _block_type(content), "parts": [], "entries": []}
            self._buf["blocks"][block_index] = block
        if block["type"] == "text" and isinstance(content, dict) and content.get("type") == "text":
            block["parts"].append(str(content.get("text", "")))
        else:
            block["entries"].append(content)
        return rest

    def _start(self, event: BatonEvent, key: tuple) -> None:
        self._buf = {
            "key": key,
            "message_id": event.data.get("message_id"),
            "role": event.data.get("role"),
            "subagent": event.subagent,
            # 首 chunk 的合成标记：message 事件透传，server 才能区分合成 ID 与 agent 自带 ID
            "synthetic": bool(event.data.get("synthetic_message_id")),
            "blocks": {},
        }

    def _flush(self, template: BatonEvent) -> BatonEvent | None:
        """闭合当前缓冲：产出完整 message 事件（无缓冲返回 None）。"""
        if self._buf is None:
            return None
        buf = self._buf
        self._buf = None
        content: list = []
        for block_index in sorted(buf["blocks"]):
            block = buf["blocks"][block_index]
            if block["type"] == "text":
                content.append({"type": "text", "text": "".join(block["parts"])})
            else:
                content.extend(block["entries"])
        return make_event(
            EVENT_MESSAGE,
            {
                "message_id": buf["message_id"],
                "role": buf["role"],
                "content": content,
                "synthetic_message_id": buf["synthetic"],
            },
            ctx_session_id=template.session_id,
            provider=template.provider,
            baton_instance=template.baton_instance,
            agent_session_id=template.agent_session_id,
            subagent=buf["subagent"],
        )


async def apply_output_mode(events: AsyncIterator[BatonEvent]) -> AsyncIterator[BatonEvent]:
    """按 message 模式变换事件流（stream 模式的调用方无需进入本模块）。"""
    aggregator = MessageAggregator()
    async for event in events:
        for out in aggregator.feed(event):
            yield out


def _block_type(content: object) -> str:
    if isinstance(content, dict) and isinstance(content.get("type"), str):
        return content["type"]
    return "unknown"
