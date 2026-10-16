#!/usr/bin/env python3
"""假 opencode serve（metadata 补充通道测试用）。

行为对齐真实 serve 的可见协议：stdout 输出首行 JSON {"url": ...}，
然后挂住等 stdin EOF（serve 的生命周期租约），EOF 后退出。

测试侧信道：
    --password-file   把收到的 OPENCODE_PASSWORD 环境变量写入该文件，供测试
                      验证「密码经环境变量注入」链路并做密码泄露断言。
    --first-line      覆盖首行内容（坏首行 / 缺 url 字段演练用），输出后立即退出。
    --never-ready     不输出首行、挂住等 stdin EOF（就绪超时演练用）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="假 opencode serve")
    parser.add_argument("--url", required=True, help="首行 JSON 里的 url")
    parser.add_argument("--first-line", default=None, help="覆盖首行内容（演练坏首行）")
    parser.add_argument("--password-file", default=None, help="把 OPENCODE_PASSWORD 写入该文件")
    parser.add_argument("--never-ready", action="store_true", help="不输出首行，挂住等 stdin EOF")
    args = parser.parse_args()

    if args.password_file:
        with open(args.password_file, "w", encoding="utf-8") as f:
            f.write(os.environ.get("OPENCODE_PASSWORD", ""))

    if args.never_ready:
        for _ in sys.stdin:
            pass
        return 0

    line = args.first_line if args.first_line is not None else json.dumps({"url": args.url})
    sys.stdout.write(line + "\n")
    sys.stdout.flush()
    if args.first_line is not None:
        return 0
    for _ in sys.stdin:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
