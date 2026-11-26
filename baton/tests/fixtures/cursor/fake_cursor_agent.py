"""Fake cursor agent module."""

from __future__ import annotations

import json
import os
import sys

SESSION_ID = os.environ.get("FAKE_SESSION_ID", "fake-sid-0001")
USAGE_OK = {
    "inputTokens": 198,
    "outputTokens": 32,
    "cacheReadTokens": 14336,
    "cacheWriteTokens": 0,
    "reasoningTokens": 30,
}

TOOL_CALL_ID = (
    "call-9b896230-d802-4a97-908f-d9860ab77950-1\nfc_3267059d-abb1-9224-aa25-8c9784177e57_1"
)


def emit(event: dict) -> None:
    print(json.dumps(event, ensure_ascii=False), flush=True)


def main() -> None:
    argv_file = os.environ.get("FAKE_ARGV_FILE")
    if argv_file:
        with open(argv_file, "w", encoding="utf-8") as fh:
            json.dump(sys.argv[1:], fh)

    scenario = "ok"
    if "--scenario" in sys.argv:
        scenario = sys.argv[sys.argv.index("--scenario") + 1]

    sys.stdin.read()

    if scenario == "silent":
        import time

        while True:
            time.sleep(0.2)

    emit(
        {
            "type": "system",
            "subtype": "init",
            "apiKeySource": "login",
            "session_id": SESSION_ID,
            "model": "Auto",
            "permissionMode": "default",
        }
    )
    emit({"type": "user", "message": {"role": "user", "content": []}, "session_id": SESSION_ID})
    emit({"type": "thinking", "subtype": "delta", "text": "Thinking ", "session_id": SESSION_ID})
    emit({"type": "thinking", "subtype": "delta", "text": "about it", "session_id": SESSION_ID})
    emit({"type": "thinking", "subtype": "completed", "session_id": SESSION_ID})
    emit(
        {
            "type": "assistant",
            "message": {"role": "assistant", "content": [{"type": "text", "text": "I'll "}]},
            "session_id": SESSION_ID,
            "timestamp_ms": 1794375089697,
        }
    )
    emit(
        {
            "type": "assistant",
            "message": {"role": "assistant", "content": [{"type": "text", "text": "run tools."}]},
            "session_id": SESSION_ID,
            "timestamp_ms": 1794375089799,
        }
    )

    emit(
        {
            "type": "tool_call",
            "subtype": "started",
            "tool_call": {
                "shellToolCall": {"args": {"command": "ls -la", "workingDirectory": os.getcwd()}},
                "toolCallId": TOOL_CALL_ID,
                "startedAtMs": "1",
            },
            "session_id": SESSION_ID,
        }
    )
    emit(
        {
            "type": "tool_call",
            "subtype": "completed",
            "tool_call": {
                "shellToolCall": {
                    "args": {"command": "ls -la", "workingDirectory": os.getcwd()},
                    "result": {"exitCode": 0, "stdout": "total 0\n", "stderr": ""},
                },
                "toolCallId": TOOL_CALL_ID,
                "startedAtMs": "1",
                "completedAtMs": "2",
            },
            "session_id": SESSION_ID,
        }
    )

    emit(
        {
            "type": "tool_call",
            "subtype": "started",
            "tool_call": {
                "editToolCall": {"args": {"path": "/tmp/fake/hello.txt", "streamContent": "hi"}},
                "toolCallId": TOOL_CALL_ID + "-e",
                "startedAtMs": "3",
            },
            "session_id": SESSION_ID,
        }
    )
    emit(
        {
            "type": "tool_call",
            "subtype": "completed",
            "tool_call": {
                "editToolCall": {
                    "args": {"path": "/tmp/fake/hello.txt", "streamContent": "hi"},
                    "result": {
                        "success": {
                            "path": "/tmp/fake/hello.txt",
                            "diffString": "--- /dev/null\n+++ hello\n+hi",
                        }
                    },
                },
                "toolCallId": TOOL_CALL_ID + "-e",
                "startedAtMs": "3",
                "completedAtMs": "4",
            },
            "session_id": SESSION_ID,
        }
    )

    emit(
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [{"type": "text", "text": "I'll run tools.DONE"}],
            },
            "session_id": SESSION_ID,
            "model_call_id": "mc-1",
        }
    )

    if scenario == "crash":
        sys.stderr.write("fake crash\n")
        sys.exit(7)
    if scenario == "hang":
        import time

        while True:
            time.sleep(0.2)

    if scenario == "error":
        emit(
            {
                "type": "result",
                "subtype": "error_during_execution",
                "is_error": True,
                "result": "fake failure",
                "session_id": SESSION_ID,
                "usage": USAGE_OK,
            }
        )
        sys.exit(1)

    emit(
        {
            "type": "result",
            "subtype": "success",
            "duration_ms": 1234,
            "duration_api_ms": 1234,
            "is_error": False,
            "result": "I'll run tools.DONE",
            "session_id": SESSION_ID,
            "usage": USAGE_OK,
        }
    )
    sys.exit(0)


if __name__ == "__main__":
    main()
