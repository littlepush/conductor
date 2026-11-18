"""JSON helpers that do not depend on Python call recursion.

Template snapshots can contain deeply nested embedded sub-templates. The
standard JSON decoder and ``copy.deepcopy`` both recurse through that shape,
so valid snapshots can exceed Python's call-stack depth. These helpers use
explicit work stacks for snapshot parsing, encoding, and copying.
"""

from __future__ import annotations

import json
import re
from typing import Any

_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")
_MISSING = object()


def dumps_deep(value: Any) -> str:
    """Encode a JSON value without recursing through containers."""
    output: list[str] = []
    pending: list[tuple[str, Any]] = [("value", value)]
    while pending:
        kind, item = pending.pop()
        if kind == "text":
            output.append(item)
        elif isinstance(item, dict):
            output.append("{")
            entries = list(item.items())
            pending.append(("text", "}"))
            for index, (key, child) in enumerate(reversed(entries)):
                if index:
                    pending.append(("text", ","))
                pending.append(("value", child))
                pending.append(("text", ":"))
                pending.append(("text", json.dumps(str(key), ensure_ascii=False)))
        elif isinstance(item, list):
            output.append("[")
            pending.append(("text", "]"))
            for index, child in enumerate(reversed(item)):
                if index:
                    pending.append(("text", ","))
                pending.append(("value", child))
        else:
            output.append(json.dumps(item, ensure_ascii=False, allow_nan=False))
    return "".join(output)


def clone_deep(value: Any) -> Any:
    """Copy a JSON value without recursing through containers."""
    if not isinstance(value, (dict, list)):
        return value
    root: Any = {} if isinstance(value, dict) else []
    pending: list[tuple[Any, Any]] = [(value, root)]
    while pending:
        source, target = pending.pop()
        entries = source.items() if isinstance(source, dict) else enumerate(source)
        for key, child in entries:
            if isinstance(child, dict):
                copied: Any = {}
                if isinstance(target, list):
                    target.append(copied)
                else:
                    target[key] = copied
                pending.append((child, copied))
            elif isinstance(child, list):
                copied = []
                if isinstance(target, list):
                    target.append(copied)
                else:
                    target[key] = copied
                pending.append((child, copied))
            else:
                if isinstance(target, list):
                    target.append(child)
                else:
                    target[key] = child
    return root


def loads_deep(text: str) -> Any:
    """Decode JSON text with an explicit container stack."""
    index = 0
    length = len(text)
    root: Any = _MISSING
    # Each frame is [container, kind, state, pending key].
    stack: list[list[Any]] = []

    def fail(message: str) -> None:
        raise json.JSONDecodeError(message, text, index)

    def accept(value: Any) -> None:
        nonlocal root
        if not stack:
            if root is not _MISSING:
                fail("extra data")
            root = value
            return
        container, kind, state, key = stack[-1]
        if kind == "list":
            if state not in {"value", "value_or_end"}:
                fail("expected a comma")
            container.append(value)
            stack[-1][2] = "comma_or_end"
            return
        if state != "value":
            fail("expected an object key")
        container[key] = value
        stack[-1][2] = "comma_or_end"
        stack[-1][3] = None

    while True:
        while index < length and text[index] in " \t\r\n":
            index += 1
        if index >= length:
            break
        char = text[index]
        if char == "{":
            value: dict[str, Any] = {}
            accept(value)
            stack.append([value, "object", "key_or_end", None])
            index += 1
        elif char == "[":
            value = []
            accept(value)
            stack.append([value, "list", "value_or_end", None])
            index += 1
        elif char == "}":
            if (
                not stack
                or stack[-1][1] != "object"
                or stack[-1][2]
                not in {
                    "key_or_end",
                    "comma_or_end",
                }
            ):
                fail("unexpected '}'")
            stack.pop()
            index += 1
        elif char == "]":
            if (
                not stack
                or stack[-1][1] != "list"
                or stack[-1][2]
                not in {
                    "value_or_end",
                    "comma_or_end",
                }
            ):
                fail("unexpected ']'")
            stack.pop()
            index += 1
        elif char == ":":
            if not stack or stack[-1][1] != "object" or stack[-1][2] != "colon":
                fail("unexpected ':'")
            stack[-1][2] = "value"
            index += 1
        elif char == ",":
            if not stack or stack[-1][2] != "comma_or_end":
                fail("unexpected ','")
            stack[-1][2] = "key" if stack[-1][1] == "object" else "value"
            index += 1
        elif char == '"':
            value, index = json.decoder.scanstring(text, index + 1, True)
            if (
                stack
                and stack[-1][1] == "object"
                and stack[-1][2]
                in {
                    "key",
                    "key_or_end",
                }
            ):
                stack[-1][2] = "colon"
                stack[-1][3] = value
            else:
                accept(value)
        elif text.startswith("true", index):
            accept(True)
            index += 4
        elif text.startswith("false", index):
            accept(False)
            index += 5
        elif text.startswith("null", index):
            accept(None)
            index += 4
        else:
            match = _NUMBER.match(text, index)
            if match is None:
                fail("expected a JSON value")
            token = match.group(0)
            accept(float(token) if any(mark in token for mark in ".eE") else int(token))
            index = match.end()

    if stack:
        fail("unterminated JSON container")
    if root is _MISSING:
        fail("expected a JSON value")
    return root
