"""Events module."""

from __future__ import annotations

from dataclasses import dataclass, field

TURN_TIMEOUT_SECONDS = 3600.0


_MODE_VALUES = {"agent": None, "plan": "plan", "ask": "ask"}


_TOOL_KEYS: tuple[str, ...] = (
    "editToolCall",
    "shellToolCall",
    "readToolCall",
    "taskToolCall",
    "getMcpToolsToolCall",
)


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

    message_closed: bool = False


def _chunk(update_kind: str, text: str) -> dict:
    """Chunk."""
    return {
        "sessionUpdate": update_kind,
        "content": {"type": "text", "text": text},
    }


def _text_content(text: str) -> list[dict]:
    """Text content."""
    return [{"type": "content", "content": {"type": "text", "text": text}}]


def _tool_kind(type_key: str) -> str:
    """Tool kind."""
    if type_key in ("editToolCall",):
        return "edit"
    if type_key in ("shellToolCall",):
        return "execute"
    if type_key in ("readToolCall",):
        return "read"
    return "other"


def _tool_title(type_key: str, body: dict) -> str:
    """Tool title."""
    args = body.get("args") if isinstance(body.get("args"), dict) else {}
    if type_key == "taskToolCall":
        description = str(args.get("description") or "")
        return f"Task: {description}" if description else "Task"
    if type_key == "shellToolCall":
        command = str(args.get("command") or "")
        return f"`{command}`" if command else "shell"
    if type_key == "editToolCall":
        path = str(args.get("path") or "")
        return f"Edit `{path}`" if path else "Edit File"
    if type_key == "readToolCall":
        path = str(args.get("path") or "")
        return f"Read `{path}`" if path else "Read File"
    return type_key.removesuffix("ToolCall") or "tool"


def _tool_raw_input(type_key: str, body: dict) -> dict:
    """Tool raw input."""
    args = body.get("args") if isinstance(body.get("args"), dict) else {}
    raw_input: dict = dict(args)
    if type_key == "taskToolCall":
        return raw_input
    return raw_input if raw_input else {"_toolBody": body}


def _tool_content(type_key: str, body: dict) -> list[dict] | None:
    """Tool content."""
    result = body.get("result") if isinstance(body.get("result"), dict) else None
    if result is None:
        return None
    success = result.get("success") if isinstance(result.get("success"), dict) else None
    if type_key == "editToolCall":
        if success is not None and isinstance(success.get("diffString"), str):
            path = str((body.get("args") or {}).get("path") or "")
            return [
                {
                    "type": "diff",
                    "path": path,
                    "oldText": "",
                    "newText": success["diffString"],
                }
            ]
        return None
    if type_key == "taskToolCall" and success is not None:
        steps = success.get("conversationSteps")
        if isinstance(steps, list):
            texts = [
                str(step.get("assistantMessage", {}).get("text", ""))
                for step in steps
                if isinstance(step, dict) and isinstance(step.get("assistantMessage"), dict)
            ]
            joined = "\n".join(text for text in texts if text)
            if joined:
                return _text_content(joined)
    return None


class CursorEventTranslator:
    """Cursor Event Translator."""

    def __init__(self) -> None:

        self.last_outcome: TurnOutcome | None = None

    def handle(self, event: dict) -> TranslationOutcome:
        """Handle."""
        outcome = TranslationOutcome()
        etype = str(event.get("type") or "")

        if etype == "thinking" and event.get("subtype") == "delta":
            text = event.get("text")
            if isinstance(text, str) and text:
                outcome.updates.append(_chunk("agent_thought_chunk", text))
            return outcome

        if etype == "assistant":
            message = event.get("message") if isinstance(event.get("message"), dict) else {}
            contents = message.get("content") if isinstance(message.get("content"), list) else []
            text = "".join(
                str(item.get("text", ""))
                for item in contents
                if isinstance(item, dict) and item.get("type") == "text"
            )
            if not text:
                return outcome

            is_delta = "timestamp_ms" in event and "model_call_id" not in event
            if not is_delta:
                outcome.message_closed = True
                return outcome
            outcome.updates.append(_chunk("agent_message_chunk", text))
            return outcome

        if etype == "tool_call":
            self._handle_tool_call(event, outcome)
            return outcome

        if etype == "result":
            self._handle_result(event, outcome)
            return outcome

        return outcome

    def _handle_tool_call(self, event: dict, outcome: TranslationOutcome) -> None:
        tool_call = event.get("tool_call") if isinstance(event.get("tool_call"), dict) else {}
        call_id = tool_call.get("toolCallId")
        if not isinstance(call_id, str) or not call_id:
            return
        type_key = next((key for key in _TOOL_KEYS if isinstance(tool_call.get(key), dict)), "")
        base: dict = {"toolCallId": call_id}
        if not type_key:
            body = {k: v for k, v in tool_call.items() if k != "toolCallId"}
            update = {
                **base,
                "sessionUpdate": "tool_call",
                "title": "tool",
                "kind": "other",
                "status": "in_progress",
                "rawInput": {"_toolBody": body},
            }
            outcome.updates.append(update)
            if str(event.get("subtype")) == "completed":
                outcome.updates.append(
                    {**base, "sessionUpdate": "tool_call_update", "status": "completed"}
                )
            return

        body = tool_call[type_key]
        title = _tool_title(type_key, body)
        kind = _tool_kind(type_key)
        if str(event.get("subtype")) == "started":
            outcome.updates.append(
                {
                    **base,
                    "sessionUpdate": "tool_call",
                    "title": title,
                    "kind": kind,
                    "status": "in_progress",
                    "rawInput": _tool_raw_input(type_key, body),
                }
            )
            return

        completed: dict = {
            **base,
            "sessionUpdate": "tool_call_update",
            "status": "completed",
            "rawOutput": body.get("result"),
        }
        content = _tool_content(type_key, body)
        if content is not None:
            completed["content"] = content
        outcome.updates.append(completed)

    def _handle_result(self, event: dict, outcome: TranslationOutcome) -> None:
        subtype = str(event.get("subtype") or "")
        if subtype == "success":
            outcome.turn = TurnOutcome(
                done=True,
                stop_reason="end_turn",
                usage=event.get("usage") if isinstance(event.get("usage"), dict) else None,
            )
        else:
            outcome.turn = TurnOutcome(
                done=True,
                stop_reason="error",
                failed=True,
                error_message=str(
                    event.get("result")
                    or f"the cursor turn ended with {subtype or 'unknown status'}"
                ),
            )
        self.last_outcome = outcome.turn
