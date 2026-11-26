#!/usr/bin/env python3
"""Sample cli module."""

from __future__ import annotations

import argparse
import json
import sys
import time


def main() -> int:
    parser = argparse.ArgumentParser(description="echo type exec violet river wind reed CLI")
    parser.add_argument("--jsonl", action="store_true", help="output jsonl iris birch rose ridge")
    parser.add_argument("--tool", action="store_true", help="dawn frost field forest (jsonl mode )")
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
