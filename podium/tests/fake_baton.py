#!/usr/bin/env python3
"""A controlled baton stand-in: decides its exit code / output / dwell time via environment variables, ignoring most argv.

podium's reconciliation-matrix and metadata-collection tests use it to play the baton subprocess (real-baton
e2e has its own scripts). The observation file (FAKE_OBSERVE_FILE) records the received argv, the parsed
--thought-level / --model values, and the injected auth environment variables as JSON; FAKE_APPEND_OBSERVE_FILE
appends one line per execution (spawn counting).

Environment variables:
    FAKE_EXIT_CODE   exit code (default 0)
    FAKE_SLEEP       seconds to sleep first (simulates an in-flight turn, default 0)
    FAKE_STDERR      text written to stderr before exiting (used by the exit-2 error_message assertion)
    FAKE_STDOUT      text written to stdout before exiting (used by the metadata-envelope injection)
    FAKE_STDOUT_BY_PROVIDER  JSON {provider: stdout} picked by the `metadata <provider>`
                      argument (Issue #184: the refresher collects providers in
                      parallel subprocesses, each needing its own envelope);
                      falls back to FAKE_STDOUT when the name is absent
    FAKE_OBSERVE_FILE observation file path (overwrites {"argv": [...], "thought_level": ..., "env": {...}})
    FAKE_APPEND_OBSERVE_FILE append-style observation file (appends one JSONL line per execution, spawn counting)
"""

from __future__ import annotations

import json
import os
import sys
import time


def provider_stdout(argv: list[str]) -> str | None:
    """The `metadata <provider> --json` form picks FAKE_STDOUT_BY_PROVIDER[provider].

    Returns None for every other shape (or an unset / unknown name) so the
    existing FAKE_STDOUT behavior is untouched.
    """
    if len(argv) < 3 or argv[1] != "metadata":
        return None
    by_provider = os.environ.get("FAKE_STDOUT_BY_PROVIDER")
    if not by_provider:
        return None
    try:
        table = json.loads(by_provider)
    except json.JSONDecodeError:
        return None
    if not isinstance(table, dict):
        return None
    stdout = table.get(argv[2])
    if isinstance(stdout, dict):
        return json.dumps(stdout)  # 容忍 dict 值：注入侧少一层 json.dumps 更自然
    return stdout if isinstance(stdout, str) else None


def parse_thought_level(argv: list[str]) -> str | None:
    """Parse --thought-level=<value> from argv (equals-sign form only; None by default).

    With the equals-sign form argparse treats everything after = as the value, even when it starts
    with -, so it is not parsed as a flag — this stand-in reads the value with the same semantics,
    for the injection-protection assertions on the podium side.
    """
    for arg in argv:
        if arg.startswith("--thought-level="):
            return arg[len("--thought-level=") :]
    return None


def parse_model(argv: list[str]) -> str | None:
    """Parse --model=<value> from argv (equals-sign form only; None by default; the same reading as parse_thought_level)."""
    for arg in argv:
        if arg.startswith("--model="):
            return arg[len("--model=") :]
    return None


def main() -> int:
    observe = os.environ.get("FAKE_OBSERVE_FILE")
    if observe:
        with open(observe, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "argv": sys.argv,
                    "thought_level": parse_thought_level(sys.argv),
                    "model": parse_model(sys.argv),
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
    stdout_text = provider_stdout(sys.argv) or os.environ.get("FAKE_STDOUT", "")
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
