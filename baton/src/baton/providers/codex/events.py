"""Events module."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from baton.providers.codex.patch import CODEX_CHILD_AGENT_META
from baton.usage import (
    USAGE_ERROR_COUNTER_RESET,
    USAGE_ERROR_INCONSISTENT,
    USAGE_ERROR_MISSING,
    USAGE_ERROR_MISSING_BASELINE,
    USAGE_STATUS_COMPLETE,
    USAGE_STATUS_PARTIAL,
    USAGE_STATUS_UNAVAILABLE,
    build_usage_v2,
)

_ITEM_STATUS_MAP: dict[str, str] = {
    "inProgress": "in_progress",
    "completed": "completed",
    "failed": "failed",
    "declined": "declined",
}


_TURN_STATUS_MAP: dict[str, str] = {
    "completed": "end_turn",
    "interrupted": "cancelled",
    "failed": "error",
}

# Native cumulative TokenUsageBreakdown keys.
_NATIVE_USAGE_KEYS = (
    "inputTokens",
    "outputTokens",
    "cachedInputTokens",
    "cacheWriteInputTokens",
    "reasoningOutputTokens",
    "totalTokens",
)

_OPTIONAL_NATIVE_USAGE_KEYS = frozenset({"cacheWriteInputTokens"})


def _zero_snapshot() -> dict[str, int]:
    return {key: 0 for key in _NATIVE_USAGE_KEYS}


def _is_token_count(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value >= 0


def _native_snapshot(value: object) -> dict[str, int] | None:
    """Read a complete native cumulative snapshot without changing its meaning."""

    if not isinstance(value, dict):
        return None
    snapshot: dict[str, int] = {}
    for key in _NATIVE_USAGE_KEYS:
        count = value.get(key, 0 if key in _OPTIONAL_NATIVE_USAGE_KEYS else None)
        if not _is_token_count(count):
            return None
        snapshot[key] = count
    return snapshot


def _subtract_snapshot(current: dict[str, int], baseline: dict[str, int]) -> dict[str, int] | None:
    delta: dict[str, int] = {}
    for key in _NATIVE_USAGE_KEYS:
        value = current[key] - baseline[key]
        if value < 0:
            return None
        delta[key] = value
    return delta


def _canonical_codex_tokens(snapshot: dict[str, int]) -> dict[str, int] | None:
    """Convert one native Codex usage delta to five exclusive categories."""

    native_input = snapshot["inputTokens"]
    native_output = snapshot["outputTokens"]
    cache_read = snapshot["cachedInputTokens"]
    cache_write = snapshot["cacheWriteInputTokens"]
    reasoning = snapshot["reasoningOutputTokens"]
    if snapshot["totalTokens"] != native_input + native_output:
        return None
    if cache_read + cache_write > native_input or reasoning > native_output:
        return None
    return {
        "input_tokens": native_input - cache_read - cache_write,
        "output_tokens": native_output - reasoning,
        "cache_read_tokens": cache_read,
        "cache_write_tokens": cache_write,
        "reasoning_output_tokens": reasoning,
    }


@dataclass
class TurnOutcome:
    """Turn Outcome."""

    done: bool = False
    stop_reason: str | None = None
    failed: bool = False
    error_message: str | None = None
    error_data: object = None
    usage: dict[str, Any] | None = None


@dataclass
class TranslationOutcome:
    """Translation Outcome."""

    updates: list[dict] = field(default_factory=list)
    turn: TurnOutcome | None = None
    completed_item_ids: list[str] = field(default_factory=list)

    async_questions: list[dict] = field(default_factory=list)


def _text_content(text: str) -> list[dict]:
    """Text content."""
    return [{"type": "content", "content": {"type": "text", "text": text}}]


def _is_async_question_item(item: dict) -> bool:
    """Is async question item."""
    return (
        str(item.get("delivery")) == "async"
        and isinstance(item.get("questions"), list)
        and bool(item["questions"])
    )


def _async_question_payload(item: dict) -> dict:
    """Async question payload."""
    item_id = item.get("id")
    return {
        "item_id": item_id if isinstance(item_id, str) and item_id else "",
        "questions": item["questions"],
        "text": item.get("text"),
    }


def _subagent_label(agent_path: str, agent_thread_id: str) -> str:
    """Subagent label."""
    tail = agent_path.rsplit("/", 1)[-1] if agent_path else ""
    return tail or agent_thread_id


class CodexEventTranslator:
    """Codex Event Translator."""

    def __init__(self, *, thread_id: str | None = None, resumed: bool = False) -> None:
        self._active_turn_id: str | None = None
        self._thread_id = thread_id

        self._streamed_len: dict[str, int] = {}
        self._latest_snapshot: dict[str, int] | None = None if resumed else _zero_snapshot()
        self._turn_baseline: dict[str, int] | None = None
        self._turn_usage: dict[str, Any] | None = None
        self._turn_usage_error: str | None = None
        self._turn_started_without_baseline = resumed
        self._resume_baseline_open = resumed
        self._resume_usage_error: str | None = None

        self._agent_labels: dict[str, str] = {}

    def handle(self, method: str, params: dict) -> TranslationOutcome:
        """Handle."""
        if method == "turn/started":
            return self._handle_turn_started(params)
        if method == "turn/completed":
            return self._handle_turn_completed(params)
        if method == "item/agentMessage/delta":
            return self._handle_agent_delta(params)
        if method in ("item/reasoning/summaryTextDelta", "item/reasoning/textDelta"):
            return self._handle_reasoning_delta(params)
        if method == "item/started":
            return self._handle_item_started(params)
        if method == "item/completed":
            return self._handle_item_completed(params)
        if method == "thread/tokenUsage/updated":
            return self._handle_token_usage(params)
        if method == "thread/name/updated":
            return self._handle_name_updated(params)
        if method == "error":
            return self._handle_error_notification(params)

        return TranslationOutcome()

    def _handle_turn_started(self, params: dict) -> TranslationOutcome:
        """Handle turn started."""
        turn = params.get("turn")
        turn_id = turn.get("id") if isinstance(turn, dict) else None
        if isinstance(turn_id, str) and turn_id:
            self._active_turn_id = turn_id
        self._resume_baseline_open = False
        self._turn_baseline = (
            dict(self._latest_snapshot) if self._latest_snapshot is not None else None
        )
        self._turn_usage = None
        self._turn_usage_error = self._resume_usage_error
        self._resume_usage_error = None
        self._turn_started_without_baseline = self._turn_baseline is None
        return TranslationOutcome()

    def _handle_turn_completed(self, params: dict) -> TranslationOutcome:
        turn = params.get("turn")
        if not isinstance(turn, dict):
            return TranslationOutcome()
        turn_id = turn.get("id")
        if (
            self._active_turn_id
            and isinstance(turn_id, str)
            and turn_id
            and turn_id != self._active_turn_id
        ):
            return TranslationOutcome()
        status = str(turn.get("status", ""))
        outcome = TurnOutcome(done=True, stop_reason=_TURN_STATUS_MAP.get(status, status or None))
        if status == "failed":
            outcome.failed = True
            error = turn.get("error")
            outcome.error_data = error
            if isinstance(error, dict):
                outcome.error_message = str(error.get("message") or error.get("code") or "unknown")
            elif error is not None:
                outcome.error_message = str(error)
            else:
                outcome.error_message = "turn failed (codex gave no reason)"
        if self._turn_usage_error is not None:
            outcome.usage = build_usage_v2(
                None,
                status=USAGE_STATUS_UNAVAILABLE,
                error=self._turn_usage_error,
            )
        elif self._turn_usage is not None:
            outcome.usage = dict(self._turn_usage)
        else:
            error = (
                USAGE_ERROR_MISSING_BASELINE
                if self._turn_started_without_baseline
                else USAGE_ERROR_MISSING
            )
            outcome.usage = build_usage_v2(
                None,
                status=USAGE_STATUS_UNAVAILABLE,
                error=error,
            )
        self._active_turn_id = None
        self._turn_baseline = None
        self._turn_usage = None
        self._turn_usage_error = None
        return TranslationOutcome(turn=outcome)

    def _turn_of(self, params: dict) -> str | None:
        """Turn of."""
        value = params.get("turnId")
        return value if isinstance(value, str) and value else None

    def _own_turn(self, params: dict) -> bool:
        """Own turn."""
        turn_id = self._turn_of(params)
        if self._active_turn_id is None or turn_id is None:
            return True
        return turn_id == self._active_turn_id

    def _handle_agent_delta(self, params: dict) -> TranslationOutcome:
        if not self._own_turn(params):
            return TranslationOutcome()
        delta = params.get("delta")
        item_id = params.get("itemId")
        if not isinstance(delta, str) or not delta:
            return TranslationOutcome()
        if isinstance(item_id, str) and item_id:
            self._streamed_len[item_id] = self._streamed_len.get(item_id, 0) + len(delta)
        update: dict = {
            "sessionUpdate": "agent_message_chunk",
            "content": {"type": "text", "text": delta},
        }
        if isinstance(item_id, str) and item_id:
            update["messageId"] = item_id
        return TranslationOutcome(updates=[update])

    def _handle_reasoning_delta(self, params: dict) -> TranslationOutcome:
        if not self._own_turn(params):
            return TranslationOutcome()
        delta = params.get("delta") or params.get("text")
        item_id = params.get("itemId")
        if not isinstance(delta, str) or not delta:
            return TranslationOutcome()
        update: dict = {
            "sessionUpdate": "agent_thought_chunk",
            "content": {"type": "text", "text": delta},
        }
        if isinstance(item_id, str) and item_id:
            update["messageId"] = item_id
        return TranslationOutcome(updates=[update])

    def _handle_item_started(self, params: dict) -> TranslationOutcome:
        if not self._own_turn(params):
            return TranslationOutcome()
        item = params.get("item")
        if not isinstance(item, dict):
            return TranslationOutcome()
        itype = str(item.get("type", ""))
        item_id = item.get("id")
        call_id = item_id if isinstance(item_id, str) and item_id else ""

        if itype == "commandExecution":
            update = self._new_tool_call(
                call_id,
                "Bash",
                "execute",
                {"command": str(item.get("command") or ""), "cwd": item.get("cwd")},
                _ITEM_STATUS_MAP.get(str(item.get("status")), "pending"),
            )
            return TranslationOutcome(updates=[update] if update else [])
        if itype == "fileChange":
            update = self._new_tool_call(
                call_id,
                "Edit",
                "edit",
                _file_change_input(item),
                _ITEM_STATUS_MAP.get(str(item.get("status")), "pending"),
            )
            return TranslationOutcome(updates=[update] if update else [])
        if itype == "mcpToolCall":
            tool = str(item.get("tool") or "") or "mcp"
            update = self._new_tool_call(
                call_id,
                tool,
                "other",
                _mcp_input(item),
                _ITEM_STATUS_MAP.get(str(item.get("status")), "pending"),
            )
            return TranslationOutcome(updates=[update] if update else [])
        if itype == "webSearch":
            update = self._new_tool_call(
                call_id,
                "WebSearch",
                "fetch",
                {"query": item.get("query")},
                "in_progress",
            )
            return TranslationOutcome(updates=[update] if update else [])
        if itype in ("subAgentActivity", "collabAgentToolCall"):
            agent_path = str(item.get("agentPath") or "")
            agent_thread_id = str(item.get("agentThreadId") or "")
            if agent_thread_id:
                self._agent_labels[agent_thread_id] = _subagent_label(agent_path, agent_thread_id)
            if itype == "collabAgentToolCall":
                label = self._agent_labels.get(agent_thread_id) or agent_thread_id or call_id
                update = self._new_tool_call(
                    call_id,
                    "Agent",
                    "other",
                    _public_fields(item),
                    "in_progress",
                )
                if update is not None:
                    update["_meta"] = {
                        CODEX_CHILD_AGENT_META: {
                            "agentId": agent_thread_id or call_id,
                            "label": label,
                            "childSessionId": agent_thread_id,
                            "parentToolCallId": "",
                        }
                    }
                return TranslationOutcome(updates=[update] if update else [])
            return TranslationOutcome()
        if itype == "agentMessage" and _is_async_question_item(item):
            return TranslationOutcome(async_questions=[_async_question_payload(item)])
        if itype in ("userMessage", "agentMessage", "reasoning", "plan", "hookPrompt"):
            return TranslationOutcome()

        update = self._new_tool_call(call_id, itype or "unknown", "other", item, "in_progress")
        return TranslationOutcome(updates=[update] if update else [])

    def _handle_item_completed(self, params: dict) -> TranslationOutcome:
        if not self._own_turn(params):
            return TranslationOutcome()
        item = params.get("item")
        if not isinstance(item, dict):
            return TranslationOutcome()
        itype = str(item.get("type", ""))
        item_id = item.get("id")
        call_id = item_id if isinstance(item_id, str) and item_id else ""
        outcome = TranslationOutcome(completed_item_ids=[call_id] if call_id else [])

        if itype == "agentMessage":
            if _is_async_question_item(item):
                outcome.completed_item_ids = []
                return outcome
            outcome.updates = self._agent_message_close(item)
            return outcome
        if itype == "reasoning":
            return outcome
        if itype in ("plan", "userMessage", "hookPrompt"):
            outcome.completed_item_ids = []
            return outcome

        status = _ITEM_STATUS_MAP.get(str(item.get("status")), "completed")
        if status == "in_progress":
            outcome.completed_item_ids = []
            return outcome

        update: dict = {"sessionUpdate": "tool_call_update", "toolCallId": call_id}
        if status == "completed":
            update["status"] = "completed"
            output = _item_output(item)
            if output:
                update["content"] = _text_content(output)
                update["rawOutput"] = output
        elif status == "failed":
            update["status"] = "failed"
            output = _item_output(item)
            if output:
                update["content"] = _text_content(output)
                update["rawOutput"] = output
        else:
            update["status"] = "cancelled"
        outcome.updates = [update]
        return outcome

    def _agent_message_close(self, item: dict) -> list[dict]:
        """Agent message close."""
        item_id = item.get("id")
        text = item.get("text")
        if not isinstance(text, str) or not text:
            return []
        streamed = self._streamed_len.get(str(item_id), 0) if isinstance(item_id, str) else 0
        if len(text) <= streamed:
            return []
        tail = text[streamed:]
        update: dict = {
            "sessionUpdate": "agent_message_chunk",
            "content": {"type": "text", "text": tail},
        }
        if isinstance(item_id, str) and item_id:
            update["messageId"] = item_id
        return [update]

    def _handle_token_usage(self, params: dict) -> TranslationOutcome:
        if self._thread_id is not None:
            frame_thread_id = params.get("threadId")
            if isinstance(frame_thread_id, str) and frame_thread_id != self._thread_id:
                return TranslationOutcome()
        if self._active_turn_id is None:
            return self._capture_resume_baseline(params)
        if not self._own_turn(params):
            return TranslationOutcome()
        token_usage = params.get("tokenUsage")
        if not isinstance(token_usage, dict):
            return TranslationOutcome()
        total = token_usage.get("total")
        total_tokens = total.get("totalTokens") if isinstance(total, dict) else None
        context_window = params.get("modelContextWindow")
        if not isinstance(context_window, (int, float)):
            context_window = token_usage.get("modelContextWindow")
        update: dict = {
            "sessionUpdate": "usage_update",
            "used": total_tokens if _is_token_count(total_tokens) else 0,
            "size": context_window if _is_token_count(context_window) else 0,
        }

        snapshot = _native_snapshot(total)
        last_snapshot = _native_snapshot(token_usage.get("last"))
        if snapshot is None:
            if total is None and last_snapshot is not None and self._turn_usage is None:
                partial = _canonical_codex_tokens(last_snapshot)
                if partial is not None:
                    self._turn_usage = build_usage_v2(
                        partial,
                        status=USAGE_STATUS_PARTIAL,
                        error=USAGE_ERROR_MISSING_BASELINE,
                    )
                    return TranslationOutcome(updates=[update])
            self._turn_usage_error = USAGE_ERROR_INCONSISTENT
            return TranslationOutcome(updates=[update])

        if self._turn_baseline is None:
            if self._turn_of(params) != self._active_turn_id or last_snapshot is None:
                self._turn_usage_error = USAGE_ERROR_MISSING_BASELINE
                return TranslationOutcome(updates=[update])
            baseline = _subtract_snapshot(snapshot, last_snapshot)
            if baseline is None or _canonical_codex_tokens(baseline) is None:
                self._turn_usage_error = USAGE_ERROR_INCONSISTENT
                return TranslationOutcome(updates=[update])
            self._turn_baseline = baseline
            self._latest_snapshot = baseline

        if (
            self._latest_snapshot is not None
            and _subtract_snapshot(snapshot, self._latest_snapshot) is None
        ):
            self._turn_usage_error = USAGE_ERROR_COUNTER_RESET
            return TranslationOutcome(updates=[update])

        delta = _subtract_snapshot(snapshot, self._turn_baseline)
        canonical = _canonical_codex_tokens(delta) if delta is not None else None
        if canonical is None:
            self._turn_usage_error = USAGE_ERROR_INCONSISTENT
            return TranslationOutcome(updates=[update])
        self._turn_usage = build_usage_v2(
            canonical,
            status=USAGE_STATUS_COMPLETE,
            error=None,
        )
        self._latest_snapshot = snapshot
        return TranslationOutcome(updates=[update])

    def _capture_resume_baseline(self, params: dict) -> TranslationOutcome:
        """Capture a matching pre-turn cumulative snapshot after thread/resume."""

        if not self._resume_baseline_open or self._thread_id is None:
            return TranslationOutcome()
        if params.get("threadId") != self._thread_id:
            return TranslationOutcome()
        token_usage = params.get("tokenUsage")
        total = token_usage.get("total") if isinstance(token_usage, dict) else None
        snapshot = _native_snapshot(total)
        if snapshot is not None and _canonical_codex_tokens(snapshot) is not None:
            if (
                self._latest_snapshot is not None
                and _subtract_snapshot(snapshot, self._latest_snapshot) is None
            ):
                self._resume_usage_error = USAGE_ERROR_COUNTER_RESET
            self._latest_snapshot = snapshot
        return TranslationOutcome()

    def _handle_name_updated(self, params: dict) -> TranslationOutcome:
        """Handle name updated."""
        title = params.get("title")
        thread = params.get("thread")
        if (not isinstance(title, str) or not title) and isinstance(thread, dict):
            title = thread.get("title")
        if not isinstance(title, str) or not title:
            return TranslationOutcome()
        update: dict = {"sessionUpdate": "session_info_update", "title": title}
        source = params.get("titleSource") or params.get("source")
        if isinstance(source, str) and source:
            update["titleSource"] = source
        return TranslationOutcome(updates=[update])

    def _handle_error_notification(self, params: dict) -> TranslationOutcome:
        """Handle error notification."""
        update: dict = {
            "sessionUpdate": "notice",
            "severity": "error",
            "title": "codex",
            "description": _render_json(params),
        }
        return TranslationOutcome(updates=[update])

    def _new_tool_call(
        self, call_id: str, name: str, kind: str | None, raw_input: Any, status: str
    ) -> dict | None:
        """New tool call."""
        if not call_id:
            return None
        update: dict = {
            "sessionUpdate": "tool_call",
            "toolCallId": call_id,
            "title": name,
            "kind": kind,
            "status": status,
        }
        if raw_input is not None:
            update["rawInput"] = raw_input
        return update


def _file_change_input(item: dict) -> dict:
    """File change input."""
    changes = item.get("changes")
    paths: dict[str, list[str]] = {}
    if isinstance(changes, list):
        for change in changes:
            if not isinstance(change, dict):
                continue
            path = change.get("path")
            if not isinstance(path, str) or not path:
                continue
            paths.setdefault(path, []).append(str(change.get("diff") or ""))
    return {"paths": dict(paths)}


def _mcp_input(item: dict) -> dict:
    """Mcp input."""
    payload: dict[str, Any] = {"server": item.get("server"), "tool": item.get("tool")}
    arguments = item.get("arguments")
    if arguments is not None:
        payload["arguments"] = arguments
    return payload


def _public_fields(item: dict) -> dict:
    """Public fields."""
    skipped = {"threadId", "turnId", "startedAtMs", "completedAtMs"}
    return {key: value for key, value in item.items() if key not in skipped}


def _item_output(item: dict) -> str:
    """Item output."""
    itype = str(item.get("type", ""))
    if itype == "commandExecution":
        output = item.get("aggregatedOutput")
        return output if isinstance(output, str) else ""
    if itype == "fileChange":
        changes = item.get("changes")
        parts: list[str] = []
        if isinstance(changes, list):
            for change in changes:
                if isinstance(change, dict) and isinstance(change.get("diff"), str):
                    parts.append(change["diff"])
        return "\n\n".join(part for part in parts if part)
    if itype == "webSearch":
        return str(item.get("query") or "")
    for key in ("result", "output", "text"):
        value = item.get(key)
        if isinstance(value, str) and value:
            return value
    error = item.get("error")
    if error is not None:
        return _render_json(error)
    return ""


def _render_json(raw: Any) -> str:
    """Render json."""
    if isinstance(raw, str):
        return raw
    try:
        return json.dumps(raw, ensure_ascii=False)
    except TypeError:
        return str(raw)
