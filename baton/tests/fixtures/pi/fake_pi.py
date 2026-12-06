#!/usr/bin/env python3
"""Deterministic Pi RPC process used by Baton tests."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def emit(record: dict) -> None:
    """Write one JSONL protocol record."""
    print(json.dumps(record, ensure_ascii=False), flush=True)


def response(command: dict, data: dict | None = None, *, success: bool = True) -> None:
    """Write a correlated command response."""
    record = {
        "id": command.get("id"),
        "type": "response",
        "command": command.get("type"),
        "success": success,
    }
    if data is not None:
        record["data"] = data
    emit(record)


if "--version" in sys.argv:
    print("1.8.0-test")
    raise SystemExit(0)

workdir = os.getcwd()
session_file = str(Path(workdir, ".fake-pi-session.jsonl").resolve())
if "--session" in sys.argv:
    session_file = str(Path(sys.argv[sys.argv.index("--session") + 1]).resolve())
elif "--no-session" not in sys.argv:
    Path(session_file).write_text(
        json.dumps(
            {
                "type": "session",
                "version": 3,
                "id": "fake-session",
                "cwd": workdir,
            }
        )
        + "\n",
        encoding="utf-8",
    )

model = {"provider": "test", "id": "model/one", "name": "Test Model"}
thinking_level = "low"


def state() -> dict:
    return {
        "sessionId": "fake-session",
        "sessionFile": session_file,
        "model": model,
        "thinkingLevel": thinking_level,
        "isStreaming": False,
        "isCompacting": False,
        "pendingMessageCount": 0,
        "sessionName": "Fake session",
    }


def finish_prompt(text: str = "hello from pi") -> None:
    usage = {
        "input": 10,
        "output": 12,
        "cacheRead": 20,
        "cacheWrite": 3,
        "reasoning": 4,
        "totalTokens": 45,
        "cost": {"total": 0.25},
    }
    emit({"type": "agent_start"})
    emit({"type": "message_start", "message": {"role": "assistant", "content": []}})
    emit(
        {
            "type": "message_update",
            "usage": usage,
            "assistantMessageEvent": {
                "type": "thinking_delta",
                "contentIndex": 0,
                "delta": "think",
            },
        }
    )
    emit(
        {
            "type": "message_update",
            "usage": usage,
            "assistantMessageEvent": {
                "type": "text_delta",
                "contentIndex": 1,
                "delta": text[:5],
            },
        }
    )
    emit(
        {
            "type": "message_end",
            "message": {
                "role": "assistant",
                "content": [
                    {"type": "thinking", "thinking": "think"},
                    {"type": "text", "text": text},
                ],
                "usage": usage,
                "stopReason": "stop",
            },
        }
    )
    emit({"type": "agent_end", "messages": [], "willRetry": False})
    emit({"type": "agent_settled", "aborted": False})


def emit_confirm(
    request_id: str | None,
    *,
    title: str = "Continue?",
    message: str = "Choose explicitly",
    timeout: int | None = None,
) -> None:
    """Emit one native confirmation request."""
    record = {
        "type": "extension_ui_request",
        "method": "confirm",
        "title": title,
        "message": message,
    }
    if request_id is not None:
        record["id"] = request_id
    if timeout is not None:
        record["timeout"] = timeout
    emit(record)


for line in sys.stdin:
    command = json.loads(line)
    command_type = command.get("type")
    if command_type == "get_state":
        response(command, state())
    elif command_type == "get_commands":
        response(command, {"commands": []})
    elif command_type == "get_available_models":
        response(command, {"models": [model]})
    elif command_type == "get_available_thinking_levels":
        response(command, {"levels": ["low", "high"]})
    elif command_type == "set_model":
        model = {
            "provider": command.get("provider"),
            "id": command.get("modelId"),
            "name": "Selected",
        }
        response(command, model)
    elif command_type == "set_thinking_level":
        thinking_level = str(command.get("level"))
        response(command)
    elif command_type == "prompt":
        message = str(command.get("message") or "")
        if message == "event-first":
            emit({"type": "agent_start"})
            response(command, {"disposition": "started"})
            finish_prompt()
        elif message == "handled-work":
            response(command, {"disposition": "handled"})
            finish_prompt("handled output")
        elif message == "missing-dialog-id":
            emit_confirm(None)
            response(command, {"disposition": "started"})
        elif message == "continuation-start":
            emit_confirm("continuation-initial")
            response(command, {"disposition": "started"})
        elif message == "Yes\nadditional instructions":
            emit_confirm("continuation-repeat-1")
            emit_confirm(
                "continuation-new-question",
                title="Choose target?",
                message="Select the new target",
            )
            emit_confirm("continuation-repeat-2")
            emit_confirm("continuation-repeat-3")
            response(command, {"disposition": "started"})
        elif message == "ask":
            emit_confirm("native-question")
            response(command, {"disposition": "started"})
        else:
            response(command, {"disposition": "started"})
            finish_prompt()
    elif command_type == "extension_ui_response":
        request_id = command.get("id")
        if request_id in ("native-question", "continuation-repeat-3"):
            finish_prompt("answer accepted")
    elif command_type == "clear_queue":
        response(command, {"steering": [], "followUp": []})
    elif command_type == "abort":
        emit({"type": "agent_settled", "aborted": True})
        response(command)
    else:
        response(command, success=False)
