#!/usr/bin/env python3
"""测试样例 CLI（echo 型 exec agent）：P4 验证用，行为由参数驱动。

用法：sample_cli.py [--jsonl] [--tool] [--exit-code N] [--sleep S]
从 stdin 读 prompt，按行回显（echo: <行>）；--jsonl 切结构化输出；
--tool 追加一条工具行（Bash + sed -n 命令，验证 toolmap 同源归一化）；
--exit-code 控制退出码；--sleep 在输出前等待（超时 / 取消用例）。
"""

from __future__ import annotations

import argparse
import json
import sys
import time


def main() -> int:
    parser = argparse.ArgumentParser(description="echo 型 exec 样例 CLI")
    parser.add_argument("--jsonl", action="store_true", help="输出 jsonl 结构化行")
    parser.add_argument("--tool", action="store_true", help="追加一条工具行（jsonl 模式）")
    parser.add_argument("--exit-code", type=int, default=0)
    parser.add_argument("--sleep", type=float, default=0.0)
    args = parser.parse_args()

    prompt = sys.stdin.read()
    time.sleep(args.sleep)
    lines = [line for line in prompt.splitlines() if line.strip()]
    if args.jsonl:
        for line in lines:
            print(
                json.dumps({"type": "text", "text": f"echo: {line}"}, ensure_ascii=False),
                flush=True,
            )
        if args.tool:
            print(
                json.dumps(
                    {
                        "type": "tool",
                        "name": "Bash",
                        "rawInput": {"command": "sed -n '1p' note.txt"},
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
    else:
        for line in lines:
            print(f"echo: {line}", flush=True)
    return args.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
