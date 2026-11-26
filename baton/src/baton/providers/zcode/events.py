"""Events module."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from baton.events import TOOL_STATUS_CANCELLED
from baton.providers.zcode.patch import ZCODE_CHILD_AGENT_META

_TOOL_KIND_MAP: dict[str, str] = {
    "Read": "read",
    "Glob": "search",
    "Grep": "search",
    "Write": "edit",
    "Edit": "edit",
    "NotebookEdit": "edit",
    "Bash": "execute",
    "BashOutput": "execute",
    "KillShell": "execute",
    "WebFetch": "fetch",
    "WebSearch": "fetch",
    "Task": "other",
    "Agent": "other",
    "TodoWrite": "other",
}


@dataclass
class TurnOutcome:
    """Turn Outcome."""

    done: bool = False
    stop_reason: str | None = None
    failed: bool = False
    error_message: str | None = None
    usage: dict | None = None


@dataclass
class TranslationOutcome:
    """Translation Outcome."""

    updates: list[dict] = field(default_factory=list)
    turn: TurnOutcome | None = None


def _text_content(text: str) -> list[dict]:
    """Text content."""
    return [{"type": "content", "content": {"type": "text", "text": text}}]


def _render_payload_text(raw: Any) -> str:
    """Render payload text."""
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    try:
        return json.dumps(raw, ensure_ascii=False)
    except TypeError:
        return str(raw)


class BackgroundTaskTracker:
    """Background Task Tracker."""

    def __init__(self, seen_background_calls: set[str]) -> None:

        self._background_calls = seen_background_calls
        self._known_calls: set[str] = set()
        self._cards: dict[str, str] = {}
        self._seq = 0

    def note_seen_call(self, call_id: str) -> None:
        """Note seen call."""
        self._known_calls.add(call_id)

    def handle(self, payload: dict) -> list[dict]:
        """Handle."""
        task_id = str(payload.get("taskId", ""))
        status = str(payload.get("status", ""))
        if not task_id or status not in ("running", "completed", "failed"):
            return []

        output_tail = payload.get("outputTail")
        call_id = self._resolve_call_id(task_id, payload)
        updates: list[dict] = []
        base: dict = {"toolCallId": call_id, "title": payload.get("description") or task_id}
        if status == "running":
            base.update({"sessionUpdate": "tool_call", "kind": "other", "status": "in_progress"})
            updates.append(base)
        else:
            terminal_status = "completed" if status == "completed" else "failed"
            base.update(
                {
                    "sessionUpdate": "tool_call_update",
                    "status": terminal_status,
                    "rawOutput": output_tail,
                }
            )
            if output_tail:
                base["content"] = _text_content(str(output_tail))
            updates.append(base)
        return updates

    def _resolve_call_id(self, task_id: str, payload: dict) -> str:
        """Resolve call id."""
        tool_call_id = payload.get("toolCallId")
        if (
            isinstance(tool_call_id, str)
            and tool_call_id in self._known_calls
            and tool_call_id in self._background_calls
        ):
            self._cards.setdefault(task_id, tool_call_id)
            return tool_call_id
        call_id = self._cards.get(task_id)
        if call_id is None:
            self._seq += 1
            call_id = f"bg_{task_id}_{self._seq:03d}"
            self._cards[task_id] = call_id
        return call_id


class ZcodeEventTranslator:
    """Zcode Event Translator."""

    def __init__(self) -> None:
        self._skipping_background_turn = False
        self._skipping_foreign_turn = False
        self._active_turn_id: str | None = None
        self._turn_started = False
        self._seen_tool_calls: set[str] = set()
        self._final_tool_calls: set[str] = set()
        self._tool_names: dict[str, str] = {}
        self._tool_inputs: dict[str, Any] = {}
        self._background_calls: set[str] = set()

        self._agent_labels: dict[str, str] = {}

        self._agent_calls: dict[str, dict[str, None]] = {}
        self.background = BackgroundTaskTracker(self._background_calls)

    def handle(self, event: dict) -> TranslationOutcome:
        """Handle."""
        etype = str(event.get("type", ""))
        payload = event.get("payload")
        if not isinstance(payload, dict):
            payload = {}
        envelope_turn_id = event.get("turnId")
        if not isinstance(envelope_turn_id, str):
            envelope_turn_id = (
                payload.get("turnId") if isinstance(payload.get("turnId"), str) else None
            )

        if etype == "turn.started":
            return self._handle_turn_started(payload, envelope_turn_id)
        if etype == "session.titleUpdated":
            return self._handle_title_updated(payload)
        if self._skipping_background_turn:
            is_own_terminal = (
                etype in ("turn.completed", "turn.failed")
                and envelope_turn_id is not None
                and envelope_turn_id == self._active_turn_id
            )
            if not is_own_terminal:
                return TranslationOutcome()
        if etype in ("turn.completed", "turn.failed"):
            return self._handle_turn_terminal(etype, payload, envelope_turn_id)
        if self._skipping_foreign_turn:
            return TranslationOutcome()
        if etype == "model.streaming":
            return TranslationOutcome(updates=self._handle_streaming(payload))
        if etype == "tool.updated":
            return TranslationOutcome(updates=self._handle_tool_updated(payload))
        if etype == "session.updated":
            settle_meta = self._stopped_agent_meta(payload)
            self._remember_subagent(payload)
            settle_updates = self._settle_stopped_agent_calls(payload, settle_meta)
            if settle_updates:
                return TranslationOutcome(updates=settle_updates)
            if "taskId" in payload:
                return TranslationOutcome(updates=self.background.handle(payload))
            usage = payload.get("usage")
            context_window = payload.get("contextWindow")
            if isinstance(usage, dict) and isinstance(usage.get("inputTokens"), (int, float)):
                used = int(usage["inputTokens"])
                size = int(context_window) if isinstance(context_window, (int, float)) else 0
                update: dict = {"sessionUpdate": "usage_update", "used": used, "size": size}
                return TranslationOutcome(updates=[update])

        return TranslationOutcome()

    def _handle_title_updated(self, payload: dict) -> TranslationOutcome:
        """Handle title updated."""
        title = str(payload.get("title") or "")
        if not title:
            return TranslationOutcome()
        update: dict = {"sessionUpdate": "session_info_update", "title": title}
        source = payload.get("source")
        if isinstance(source, str) and source:
            update["titleSource"] = source
        previous = payload.get("previousTitle")
        if isinstance(previous, str):
            update["previousTitle"] = previous
        return TranslationOutcome(updates=[update])

    def _handle_turn_started(self, payload: dict, turn_id: str | None) -> TranslationOutcome:
        if payload.get("inputSource") == "background_task":
            self._skipping_background_turn = True
            return TranslationOutcome()
        self._skipping_background_turn = False
        if not self._turn_started:
            self._active_turn_id = turn_id
            self._skipping_foreign_turn = False
        elif turn_id and self._active_turn_id and turn_id != self._active_turn_id:
            self._skipping_foreign_turn = True
            return TranslationOutcome()
        self._turn_started = True
        return TranslationOutcome()

    def _handle_turn_terminal(
        self, etype: str, payload: dict, turn_id: str | None
    ) -> TranslationOutcome:
        if self._skipping_foreign_turn:
            self._skipping_foreign_turn = False
            if not (turn_id and self._active_turn_id and turn_id == self._active_turn_id):
                return TranslationOutcome()
        if turn_id and self._active_turn_id and turn_id != self._active_turn_id:
            return TranslationOutcome()

        outcome = TurnOutcome(done=True)
        if etype == "turn.completed":
            result_type = str(payload.get("resultType", "success"))
            outcome.stop_reason = "end_turn" if result_type == "success" else result_type
            usage = payload.get("usage")
            outcome.usage = usage if isinstance(usage, dict) else None
        else:
            outcome.failed = True
            outcome.stop_reason = "error"
            error = payload.get("error")
            if isinstance(error, dict):
                outcome.error_message = str(error.get("message", error.get("code", "unknown")))
            elif error is not None:
                outcome.error_message = str(error)
            else:
                outcome.error_message = "turn failed (zcode gave no reason)"
        return TranslationOutcome(turn=outcome)

    def _handle_streaming(self, payload: dict) -> list[dict]:
        kind = str(payload.get("kind", ""))
        delta = payload.get("delta")
        message_id = payload.get("assistantMessageId")
        if kind == "text_delta":
            if not isinstance(delta, str) or not delta:
                return []
            update: dict = {
                "sessionUpdate": "agent_message_chunk",
                "content": {"type": "text", "text": delta},
            }
            if isinstance(message_id, str) and message_id:
                update["messageId"] = message_id
            return [update]
        if kind == "reasoning_delta":
            if not isinstance(delta, str) or not delta:
                return []
            update = {
                "sessionUpdate": "agent_thought_chunk",
                "content": {"type": "text", "text": delta},
            }
            if isinstance(message_id, str) and message_id:
                update["messageId"] = message_id
            return [update]
        if kind == "tool_call":
            call_id = payload.get("toolCallId")
            if isinstance(call_id, str) and call_id:
                if payload.get("toolName"):
                    self._tool_names[call_id] = str(payload["toolName"])
                if "input" in payload:
                    self._tool_inputs[call_id] = payload["input"]
        return []

    def _handle_tool_updated(self, payload: dict) -> list[dict]:
        """Handle tool updated."""
        updates = self._tool_updates(payload)
        meta = self._subagent_meta(payload)
        if meta is not None:
            agent_id = meta[ZCODE_CHILD_AGENT_META].get("agentId")
            if isinstance(agent_id, str) and agent_id:
                bucket = self._agent_calls.setdefault(agent_id, {})
                for update in updates:
                    call_id = update.get("toolCallId")
                    if isinstance(call_id, str) and call_id:
                        bucket.setdefault(call_id, None)
            for update in updates:
                update["_meta"] = meta
        return updates

    def _tool_updates(self, payload: dict) -> list[dict]:
        tkind = str(payload.get("kind", ""))
        call_id = payload.get("toolCallId")
        if not isinstance(call_id, str) or not call_id:
            return []
        tool_name = str(payload.get("toolName", "")) or self._tool_names.get(call_id, "")

        if tkind == "scheduled":
            update = self._new_tool_call(call_id, tool_name, payload.get("input"), "pending")
            return [update] if update else []
        if tkind == "started":
            update = self._new_tool_call(call_id, tool_name, payload.get("input"), "in_progress")
            if update:
                return [update]
            return [
                {
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": call_id,
                    "status": "in_progress",
                }
            ]
        if tkind == "progress":
            updates: list[dict] = []
            update = self._new_tool_call(call_id, tool_name, payload.get("input"), "in_progress")
            if update:
                updates.append(update)
            output = payload.get("stdoutTail") or payload.get("stderrTail") or ""
            if output:
                updates.append(
                    {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": call_id,
                        "status": "in_progress",
                        "content": _text_content(str(output)),
                        "rawOutput": str(output),
                    }
                )
            return updates
        if tkind == "result":
            updates = []
            update = self._new_tool_call(call_id, tool_name, payload.get("input"), "in_progress")
            if update:
                updates.append(update)
            result_text = _render_payload_text(payload.get("result"))
            updates.append(
                {
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": call_id,
                    "status": "completed",
                    "content": _text_content(result_text) if result_text else None,
                    "rawOutput": result_text or None,
                }
            )
            self._final_tool_calls.add(call_id)
            return [item for item in updates if item is not None]
        if tkind == "error":
            updates = []
            update = self._new_tool_call(call_id, tool_name, payload.get("input"), "in_progress")
            if update:
                updates.append(update)
            error_text = _render_payload_text(payload.get("error"))
            updates.append(
                {
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": call_id,
                    "status": "failed",
                    "content": _text_content(error_text) if error_text else None,
                    "rawOutput": error_text or None,
                }
            )
            self._final_tool_calls.add(call_id)
            return [item for item in updates if item is not None]
        if tkind == "batch":
            batch_ids = payload.get("toolCallIds")
            error_count = payload.get("errorCount", 0)
            status = (
                "failed"
                if isinstance(error_count, (int, float)) and error_count > 0
                else "completed"
            )
            updates = []
            if isinstance(batch_ids, list):
                for batch_id in batch_ids:
                    if (
                        isinstance(batch_id, str)
                        and batch_id in self._seen_tool_calls
                        and batch_id not in self._final_tool_calls
                    ):
                        updates.append(
                            {
                                "sessionUpdate": "tool_call_update",
                                "toolCallId": batch_id,
                                "status": status,
                            }
                        )
                        self._final_tool_calls.add(batch_id)
            return updates
        return []

    def _new_tool_call(
        self, call_id: str, tool_name: str, event_input: Any, status: str
    ) -> dict | None:
        """New tool call."""
        if call_id in self._seen_tool_calls:
            return None
        self._seen_tool_calls.add(call_id)

        resolved_name = tool_name or self._tool_names.get(call_id) or "unknown"
        self._tool_names[call_id] = resolved_name
        tool_input = event_input if event_input is not None else self._tool_inputs.get(call_id)
        if isinstance(tool_input, dict) and tool_input.get("run_in_background") is True:
            self._background_calls.add(call_id)
        self.background.note_seen_call(call_id)

        update: dict = {
            "sessionUpdate": "tool_call",
            "toolCallId": call_id,
            "title": resolved_name,
            "kind": _TOOL_KIND_MAP.get(resolved_name),
            "status": status,
        }
        if tool_input is not None:
            update["rawInput"] = tool_input
        return update

    def _stopped_agent_meta(self, payload: dict) -> dict | None:
        """Stopped agent meta."""
        if not self._is_agent_stopped(payload):
            return None
        agent_id = str(payload.get("agentId"))
        label = self._agent_labels.get(agent_id) or _subagent_label(
            agent_id,
            str(payload.get("agentType") or ""),
            str(payload.get("description") or ""),
        )
        return {
            ZCODE_CHILD_AGENT_META: {
                "agentId": agent_id,
                "label": label,
                "childSessionId": str(payload.get("childSessionId") or ""),
                "parentToolCallId": str(payload.get("parentToolCallId") or ""),
            }
        }

    def _is_agent_stopped(self, payload: dict) -> bool:
        """Is agent stopped."""
        if "taskId" in payload:
            return False
        agent_id = payload.get("agentId")
        child_session_id = payload.get("childSessionId")
        if not (isinstance(agent_id, str) and agent_id):
            return False
        if not (isinstance(child_session_id, str) and child_session_id):
            return False
        if payload.get("phase") == "stopped":
            return True
        return payload.get("status") in ("completed", "failed")

    def _settle_stopped_agent_calls(self, payload: dict, meta: dict | None) -> list[dict]:
        """Settle stopped agent calls."""
        if meta is None:
            return []
        agent_id = meta[ZCODE_CHILD_AGENT_META]["agentId"]
        updates: list[dict] = []
        for call_id in self._agent_calls.get(agent_id, {}):
            if call_id in self._final_tool_calls or call_id not in self._seen_tool_calls:
                continue
            updates.append(
                {
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": call_id,
                    "status": TOOL_STATUS_CANCELLED,
                    "_meta": meta,
                }
            )
            self._final_tool_calls.add(call_id)
        return updates

    def _remember_subagent(self, payload: dict) -> None:
        """Remember subagent."""
        agent_id = payload.get("agentId")
        child_session_id = payload.get("childSessionId")
        if not (isinstance(agent_id, str) and agent_id):
            return
        if not (isinstance(child_session_id, str) and child_session_id):
            return
        label = _subagent_label(
            agent_id,
            str(payload.get("agentType") or ""),
            str(payload.get("description") or ""),
        )

        self._agent_labels[agent_id] = label

    def _subagent_meta(self, payload: dict) -> dict | None:
        """Subagent meta."""
        if payload.get("source") != "subagent":
            return None
        agent_id = payload.get("agentId")
        if not (isinstance(agent_id, str) and agent_id):
            return None
        label = self._agent_labels.get(agent_id) or _subagent_label(
            agent_id,
            str(payload.get("agentType") or ""),
            str(payload.get("description") or ""),
        )
        return {
            ZCODE_CHILD_AGENT_META: {
                "agentId": agent_id,
                "label": label,
                "childSessionId": str(payload.get("childSessionId") or ""),
                "parentToolCallId": str(payload.get("parentToolCallId") or ""),
            }
        }


def _subagent_label(agent_id: str, agent_type: str, description: str) -> str:
    """Subagent label."""
    if description:
        return description
    if agent_type:
        return agent_type
    return agent_id[:12]
