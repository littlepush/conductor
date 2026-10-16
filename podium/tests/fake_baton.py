#!/usr/bin/env python3
"""受控 baton 替身：按环境变量决定退出码 / 输出 / 停留时长，忽略大部分 argv。

podium 的对账矩阵与 metadata 采集测试用它扮演 baton 子进程（真实 baton 的
e2e 另有脚本）。观测文件（FAKE_OBSERVE_FILE）会把收到的 argv、解析出的
--thought-level 值与注入的鉴权环境变量写成 JSON；FAKE_APPEND_OBSERVE_FILE
则每次执行追加一行（spawn 计数）。

环境变量：
    FAKE_EXIT_CODE   退出码（缺省 0）
    FAKE_SLEEP       先睡眠的秒数（模拟在途 turn，缺省 0）
    FAKE_STDERR      退出前写到 stderr 的文本（exit 2 的 error_message 断言用）
    FAKE_STDOUT      退出前写到 stdout 的文本（metadata 信封注入用）
    FAKE_OBSERVE_FILE 观测文件路径（覆盖写 {"argv": [...], "thought_level": ..., "env": {...}}）
    FAKE_APPEND_OBSERVE_FILE 追加式观测文件（每执行一次追加一行 JSONL，spawn 计数用）
"""

from __future__ import annotations

import json
import os
import sys
import time


def parse_thought_level(argv: list[str]) -> str | None:
    """从 argv 解析 --thought-level=<value>（等号形式；缺省 None）。

    等号形式下 argparse 把 = 后整体视为值，即使值以 - 开头也不会被解析成
    旗标——本替身按同一语义取值，供 podium 侧注入防护测试断言。
    """
    for arg in argv:
        if arg.startswith("--thought-level="):
            return arg[len("--thought-level=") :]
    return None


def main() -> int:
    observe = os.environ.get("FAKE_OBSERVE_FILE")
    if observe:
        with open(observe, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "argv": sys.argv,
                    "thought_level": parse_thought_level(sys.argv),
                    "env": {
                        "BATON_AUTH_TOKEN": os.environ.get("BATON_AUTH_TOKEN"),
                        "BATON_SERVER_URL": os.environ.get("BATON_SERVER_URL"),
                    },
                },
                f,
                ensure_ascii=False,
            )
    append_observe = os.environ.get("FAKE_APPEND_OBSERVE_FILE")
    if append_observe:
        with open(append_observe, "a", encoding="utf-8") as f:
            f.write(json.dumps({"argv": sys.argv}, ensure_ascii=False) + "\n")
    sleep_seconds = float(os.environ.get("FAKE_SLEEP", "0"))
    if sleep_seconds > 0:
        time.sleep(sleep_seconds)
    stdout_text = os.environ.get("FAKE_STDOUT", "")
    if stdout_text:
        sys.stdout.write(stdout_text)
        sys.stdout.flush()
    stderr_text = os.environ.get("FAKE_STDERR", "")
    if stderr_text:
        sys.stderr.write(stderr_text)
        sys.stderr.flush()
    return int(os.environ.get("FAKE_EXIT_CODE", "0"))


if __name__ == "__main__":
    raise SystemExit(main())
