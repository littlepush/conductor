"""Translate native Pi session events to Baton updates."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Any

from baton.events import EVENT_MESSAGE_CHUNK, BatonEvent, make_event
from baton.providers.acp.normalizer import Normalizer
from baton.providers.base import TurnContext
from baton.usage import (
    TOKEN_KEYS,
    USAGE_ERROR_INCONSISTENT,
    USAGE_ERROR_MISSING,
    USAGE_STATUS_COMPLETE,
    USAGE_STATUS_PARTIAL,
    USAGE_STATUS_UNAVAILABLE,
    build_usage_v2,
)


def _count(value: object) -> int | None:
    return value if not isinstance(value, bool) and isinstance(value, int) and value >= 0 else None


@dataclass
class PiUsageAccumulator:
    """Aggregate finalized Pi response usage without double counting snapshots."""

    samples: list[dict[str, int]] = field(default_factory=list)
    costs: list[float] = field(default_factory=list)
    error: str | None = None

    def add(self, usage: object, *, failed: bool = False) -> None:
        """Add one finalized assistant or compaction usage object."""
        if not isinstance(usage, dict):
            self.error = self.error or USAGE_ERROR_MISSING
            return
        native_input = _count(usage.get("input"))
        cache_read = _count(usage.get("cacheRead"))
        cache_write = _count(usage.get("cacheWrite"))
        native_output = _count(usage.get("output"))
        reasoning = _count(usage.get("reasoning"))
        total = _count(usage.get("totalTokens"))
        if failed and all(
            value in (None, 0)
            for value in (native_input, cache_read, cache_write, native_output, reasoning, total)
        ):
            self.error = self.error or USAGE_ERROR_MISSING
            return
        if None in (native_input, cache_read, cache_write) or native_output is None:
            self.error = self.error or USAGE_ERROR_INCONSISTENT
            return
        expected = native_input + cache_read + cache_write + native_output
        if total is not None and total != expected:
            self.error = USAGE_ERROR_INCONSISTENT
            return
        sample = {
            "input_tokens": native_input,
            "cache_read_tokens": cache_read,
            "cache_write_tokens": cache_write,
        }
        if reasoning is None:
            self.error = self.error or USAGE_ERROR_MISSING
        elif reasoning > native_output:
            self.error = USAGE_ERROR_INCONSISTENT
            return
        else:
            sample["output_tokens"] = native_output - reasoning
            sample["reasoning_output_tokens"] = reasoning
        self.samples.append(sample)
        cost = usage.get("cost")
        amount = cost.get("total") if isinstance(cost, dict) else None
        if not isinstance(amount, bool) and isinstance(amount, (int, float)) and amount >= 0:
            self.costs.append(float(amount))

    def build(self) -> dict[str, Any]:
        """Build the canonical usage v2 object."""
        if not self.samples:
            return build_usage_v2(
                None,
                status=USAGE_STATUS_UNAVAILABLE,
                error=self.error or USAGE_ERROR_MISSING,
            )
        tokens: dict[str, int] = {}
        for key in TOKEN_KEYS:
            if all(key in sample for sample in self.samples):
                tokens[key] = sum(sample[key] for sample in self.samples)
        complete = len(tokens) == len(TOKEN_KEYS) and self.error is None
        metadata = None
        if len(self.costs) == len(self.samples):
            metadata = {"cost": {"amount": sum(self.costs), "currency": "USD"}}
        return build_usage_v2(
            tokens,
            status=USAGE_STATUS_COMPLETE if complete else USAGE_STATUS_PARTIAL,
            error=None if complete else self.error or USAGE_ERROR_MISSING,
            metadata=metadata,
        )


class PiEventTranslator:
    """Convert Pi messages and tools while retaining message block identity."""

    def __init__(
        self,
        *,
        provider: str,
        baton_instance: str,
        agent_session_id: str,
    ) -> None:
        self._provider = provider
        self._baton_instance = baton_instance
        self._agent_session_id = agent_session_id
        self._message_seq = itertools.count(1)
        self._active_message = 0
        self._buffers: dict[tuple[int, str, int], str] = {}
        self._usage_counted: set[int] = set()
        self._compaction_seq = 0
        self._compactions_counted: set[int] = set()
        self.usage = PiUsageAccumulator()
        self.last_error: str | None = None
        self.normalization_error: str | None = None
        self.retry_pending = False

    @property
    def terminal_error(self) -> str | None:
        """Return an output error that must fail the external turn."""
        return self.normalization_error or self.last_error

    def handle(
        self,
        record: dict,
        turn: TurnContext,
        normalizer: Normalizer,
    ) -> list[BatonEvent]:
        """Translate one native session event."""
        kind = record.get("type")
        if kind == "message_start":
            message = record.get("message")
            if isinstance(message, dict) and message.get("role") == "assistant":
                self._active_message = next(self._message_seq)
            return []
        if kind == "message_update":
            return self._message_update(record, turn, normalizer)
        if kind == "message_end":
            return self._message_end(record, turn)
        if kind in ("tool_execution_start", "tool_execution_update", "tool_execution_end"):
            update = _tool_update(record)
            return normalizer.handle_update(update, turn) if update is not None else []
        if kind == "session_info_changed":
            name = record.get("name")
            if isinstance(name, str) and name:
                return normalizer.handle_update(
                    {
                        "sessionUpdate": "session_info_update",
                        "title": name,
                        "titleSource": "custom",
                    },
                    turn,
                )
            return []
        if kind == "extension_error":
            return normalizer.handle_update(
                {
                    "sessionUpdate": "notice",
                    "severity": "warning",
                    "title": "Pi extension error",
                    "description": str(record.get("error") or "an extension handler failed"),
                },
                turn,
            )
        if kind in (
            "auto_retry_start",
            "summarization_retry_scheduled",
            "summarization_retry_attempt_start",
        ):
            self.retry_pending = True
            return _notice(normalizer, turn, "info", "Pi retry", _retry_description(record))
        if kind in ("auto_retry_end", "summarization_retry_finished"):
            if kind == "auto_retry_end" and record.get("success") is False:
                self.last_error = str(record.get("finalError") or "Pi retry failed")
            else:
                self.retry_pending = False
            return _notice(normalizer, turn, "info", "Pi retry", _retry_description(record))
        if kind == "compaction_start":
            self._compaction_seq += 1
            return _notice(normalizer, turn, "info", "Pi compaction", "session compaction started")
        if kind == "compaction_end":
            result = record.get("result")
            if isinstance(result, dict) and self._compaction_seq not in self._compactions_counted:
                self._compactions_counted.add(self._compaction_seq)
                self.usage.add(result.get("usage"), failed=False)
            return _notice(normalizer, turn, "info", "Pi compaction", "session compaction finished")
        return []

    def _message_update(
        self, record: dict, turn: TurnContext, normalizer: Normalizer
    ) -> list[BatonEvent]:
        update = record.get("assistantMessageEvent")
        if not isinstance(update, dict):
            return []
        subtype = update.get("type")
        if subtype in ("toolcall_start", "toolcall_end"):
            tool_call = update.get("toolCall") if subtype == "toolcall_end" else update
            if not isinstance(tool_call, dict):
                return []
            call_id = tool_call.get("id")
            name = tool_call.get("name") or tool_call.get("toolName")
            if not isinstance(call_id, str) or not call_id:
                return []
            normalizer_update = {
                "sessionUpdate": "tool_call_update",
                "toolCallId": call_id,
                "title": name,
                "name": name,
                "status": "pending",
            }
            if subtype == "toolcall_end":
                normalizer_update["rawInput"] = tool_call.get("arguments")
            return normalizer.handle_update(normalizer_update, turn)
        role = (
            "assistant" if isinstance(subtype, str) and subtype.startswith("text_") else "reasoning"
        )
        if subtype not in ("text_delta", "text_end", "thinking_delta", "thinking_end"):
            return []
        index = update.get("contentIndex")
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            return []
        key = (self._active_message, role, index)
        current = self._buffers.get(key, "")
        if subtype.endswith("_delta"):
            text = update.get("delta")
            if not isinstance(text, str) or not text:
                return []
            self._buffers[key] = current + text
            return [self._chunk(turn, role, index, text)]
        content = update.get("content")
        if not isinstance(content, str) or content == current:
            return []
        if not content.startswith(current):
            self.normalization_error = (
                "Pi final message content does not extend its streamed content"
            )
            return []
        suffix = content[len(current) :]
        self._buffers[key] = content
        return [self._chunk(turn, role, index, suffix)] if suffix else []

    def _message_end(self, record: dict, turn: TurnContext) -> list[BatonEvent]:
        message = record.get("message")
        if not isinstance(message, dict) or message.get("role") != "assistant":
            return []
        stop_reason = str(message.get("stopReason") or "")
        failed = stop_reason in ("error", "aborted")
        if self._active_message not in self._usage_counted:
            self._usage_counted.add(self._active_message)
            self.usage.add(message.get("usage"), failed=failed)
        if stop_reason == "error":
            self.last_error = str(
                message.get("errorMessage") or message.get("error") or "Pi model request failed"
            )
        elif stop_reason not in ("aborted", "pending"):
            self.last_error = None
            self.retry_pending = False
        events: list[BatonEvent] = []
        content = message.get("content")
        if not isinstance(content, list):
            return events
        for index, block in enumerate(content):
            if not isinstance(block, dict):
                continue
            block_type = block.get("type")
            role = "reasoning" if block_type == "thinking" else "assistant"
            if block_type not in ("text", "thinking"):
                if (
                    block_type == "image"
                    and isinstance(block.get("data"), str)
                    and isinstance(block.get("mimeType"), str)
                ):
                    events.append(
                        self._content_chunk(
                            turn,
                            role="assistant",
                            index=index,
                            content={
                                "type": "image",
                                "data": block["data"],
                                "mimeType": block["mimeType"],
                            },
                        )
                    )
                continue
            text = block.get("text") if block_type == "text" else block.get("thinking")
            if not isinstance(text, str):
                continue
            key = (self._active_message, role, index)
            current = self._buffers.get(key, "")
            if text == current:
                continue
            if not text.startswith(current):
                self.normalization_error = (
                    "Pi final message content does not extend its streamed content"
                )
                continue
            suffix = text[len(current) :]
            self._buffers[key] = text
            if suffix:
                events.append(self._chunk(turn, role, index, suffix))
        return events

    def _chunk(self, turn: TurnContext, role: str, index: int, text: str) -> BatonEvent:
        return self._content_chunk(
            turn, role=role, index=index, content={"type": "text", "text": text}
        )

    def _content_chunk(
        self, turn: TurnContext, *, role: str, index: int, content: dict
    ) -> BatonEvent:
        return make_event(
            EVENT_MESSAGE_CHUNK,
            {
                "message_id": f"pi_{self._active_message:06d}_{role}",
                "role": role,
                "block_index": index,
                "content": content,
                "synthetic_message_id": True,
            },
            ctx_session_id=turn.session_id,
            provider=self._provider,
            baton_instance=self._baton_instance,
            agent_session_id=self._agent_session_id,
        )


def _tool_update(record: dict) -> dict | None:
    call_id = record.get("toolCallId")
    name = record.get("toolName")
    if not isinstance(call_id, str) or not call_id:
        return None
    kind = record.get("type")
    update: dict[str, Any] = {
        "sessionUpdate": "tool_call_update",
        "toolCallId": call_id,
        "title": name,
        "name": name,
        "rawInput": record.get("args"),
        "background": False,
    }
    if kind == "tool_execution_start":
        update["status"] = "in_progress"
    elif kind == "tool_execution_update":
        result = record.get("partialResult")
        update["status"] = "in_progress"
        update["rawOutput"] = result
        if isinstance(result, dict):
            update["content"] = result.get("content")
    else:
        result = record.get("result")
        update["status"] = "failed" if record.get("isError") is True else "completed"
        update["rawOutput"] = result
        if isinstance(result, dict):
            update["content"] = result.get("content")
            details = result.get("details")
            if isinstance(details, dict) and isinstance(details.get("locations"), list):
                update["locations"] = details["locations"]
    return update


def _notice(
    normalizer: Normalizer,
    turn: TurnContext,
    severity: str,
    title: str,
    description: str,
) -> list[BatonEvent]:
    return normalizer.handle_update(
        {
            "sessionUpdate": "notice",
            "severity": severity,
            "title": title,
            "description": description,
        },
        turn,
    )


def _retry_description(record: dict) -> str:
    kind = str(record.get("type") or "retry")
    attempt = record.get("attempt")
    return f"{kind} (attempt {attempt})" if isinstance(attempt, int) else kind
