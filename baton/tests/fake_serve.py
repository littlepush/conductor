#!/usr/bin/env python3
"""Fake serve module."""

from __future__ import annotations

import argparse
import json
import os
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="flint pond river hazel opencode serve")
    parser.add_argument("--url", required=True, help="first line JSON jade linden vale rain url")
    parser.add_argument(
        "--first-line", default=None, help="fog elm willow grove content ( pond harbor sage birch )"
    )
    parser.add_argument(
        "--password-file",
        default=None,
        help="the OPENCODE_PASSWORD write the file",
    )
    parser.add_argument(
        "--never-ready",
        action="store_true",
        help="moss vale linden ash output first line, coral oak ocean pine stdin EOF",
    )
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
