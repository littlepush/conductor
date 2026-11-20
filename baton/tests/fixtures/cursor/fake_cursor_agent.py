"""测试用 cursor-agent 假体：读 stdin 后按场景输出 stream-json 事件流。

用法（被 CursorSession 以真实子进程方式拉起）：
    python3 fake_cursor_agent.py --scenario ok <prompt-on-stdin

行为对齐真机（2026.11.05-86047df 实测形态）：
- 阻塞读 stdin 到 EOF 才开始输出（真实 CLI 等 prompt 输入完成）；
- 每个事件一行 JSON；session_id 用环境变量 FAKE_SESSION_ID（缺省固定值），
  system/init 首条事件之后每条都带同一 session_id；
- 场景：
    ok        完整 happy path（thinking / assistant 增量+完整 / 两类工具 /
              result success + usage 五分类）
    error     result 的 error subtype 收尾
    crash     非零退出且无 result 事件（stdout 提前 EOF）
    hang      输出完中间事件后挂死（超时路径用；收到 SIGTERM 默认被杀）
    silent    一个事件都不发直接挂死（首 token 无响应路径用，Issue #278）
- --resume / --mode / --model 及其余 argv 原样写入 FAKE_ARGV_FILE 指定的
  文件（一行 JSON 数组），供测试断言 spawn 参数。
"""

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

    # 对齐真实 CLI：等 stdin 输入完成（prompt 经 stdin 下发）
    sys.stdin.read()

    if scenario == "silent":
        # 一个事件都不发、挂死直到被杀（首 token 无响应路径用，Issue #278）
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
    # shell 工具（真机 shellToolCall 形态节选）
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
    # edit 工具（真机 editToolCall 形态节选）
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
    # assistant 完整帧（带 model_call_id：消息闭合边界）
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
        # 挂死直到被杀（超时 / 取消路径用）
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
