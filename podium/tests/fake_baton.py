#!/usr/bin/env python3
"""受控 baton 替身：按环境变量决定退出码 / stderr / 停留时长，忽略全部 argv。

podium 的对账矩阵测试用它扮演 baton 子进程（真实 baton 的 e2e 另有脚本）。
观测文件（FAKE_OBSERVE_FILE）会把收到的 argv 与注入的鉴权环境变量写成 JSON，
供测试断言「spawn argv / 令牌注入 / server-url 注入」。

环境变量：
    FAKE_EXIT_CODE   退出码（缺省 0）
    FAKE_SLEEP       先睡眠的秒数（模拟在途 turn，缺省 0）
    FAKE_STDERR      退出前写到 stderr 的文本（exit 2 的 error_message 断言用）
    FAKE_OBSERVE_FILE 观测文件路径（写 {"argv": [...], "env": {...}}）
"""

from __future__ import annotations

import json
import os
import sys
import time


def main() -> int:
    observe = os.environ.get("FAKE_OBSERVE_FILE")
    if observe:
        with open(observe, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "argv": sys.argv,
                    "env": {
                        "BATON_AUTH_TOKEN": os.environ.get("BATON_AUTH_TOKEN"),
                        "BATON_SERVER_URL": os.environ.get("BATON_SERVER_URL"),
                    },
                },
                f,
                ensure_ascii=False,
            )
    sleep_seconds = float(os.environ.get("FAKE_SLEEP", "0"))
    if sleep_seconds > 0:
        time.sleep(sleep_seconds)
    stderr_text = os.environ.get("FAKE_STDERR", "")
    if stderr_text:
        sys.stderr.write(stderr_text)
        sys.stderr.flush()
    return int(os.environ.get("FAKE_EXIT_CODE", "0"))


if __name__ == "__main__":
    raise SystemExit(main())
