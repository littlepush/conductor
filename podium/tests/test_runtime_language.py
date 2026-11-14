"""Runtime-text language guard (Issue #206): system-generated text stays English.

The project rule: anything that is neither user input nor agent output — error
messages, log lines, CLI output, built-in prompt templates — must be English.
musical and stand were English-ized earlier (Issue #154); this guard extends the
old CLI-surface guard (test_cli_language.py) to every string literal of the
runtime sources, so Chinese text cannot flow back into what we show users.

The scan is AST-based: comments are ignored and docstrings are exempt (the guard
pins runtime text, not prose), every other string literal containing a CJK
character (including full-width punctuation) fails with file:line and a sample.
"""

from __future__ import annotations

import ast
from pathlib import Path

import baton
import conductor
import podium

_CJK_RANGES = (
    ("\u4e00", "\u9fff"),  # CJK unified ideographs
    ("\u3400", "\u4dbf"),  # extension A
    ("\u3000", "\u303f"),  # CJK punctuation
    ("\uff00", "\uffef"),  # full-width forms
)

# Registered CJK data literals (AGENTS.md §5: register with a reason). These are
# runtime substring-match keywords against real backend data, not display text:
# - baton providers/zcode/project_token.py: "默认机构" / "默认项目" match Chinese
#   organization / project names returned by the BigModel API; translating them
#   would change runtime behavior.
_CJK_LITERAL_ALLOWLIST = {
    Path(baton.__file__).parent / "providers" / "zcode" / "project_token.py",
}


def _has_cjk(text: str) -> bool:
    return any(any(lo <= ch <= hi for lo, hi in _CJK_RANGES) for ch in text)


def _docstring_nodes(tree: ast.AST) -> set[int]:
    """Line numbers of docstring constants (module / class / function first statement)."""
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None)
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                value = body[0].value.value
                if isinstance(value, str):
                    lines.add(body[0].value.lineno)
    return lines


def _cjk_literals(path: Path) -> list[str]:
    """The CJK-containing string literals of one source file, as file:line + sample entries."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = _docstring_nodes(tree)
    hits: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.lineno not in docstrings
            and _has_cjk(node.value)
        ):
            hits.append(f"{path.name}:{node.lineno} {node.value.strip()[:40]!r}")
    return hits


def test_runtime_sources_have_no_chinese_literals() -> None:
    """No string literal under podium / baton / conductor runtime sources may carry CJK text."""
    offenders: list[str] = []
    for package in (podium, baton, conductor):
        for path in (Path(package.__file__).parent).rglob("*.py"):
            if "__pycache__" in path.parts or path in _CJK_LITERAL_ALLOWLIST:
                continue
            offenders.extend(f"{package.__name__}/{hit}" for hit in _cjk_literals(path))
    assert not offenders, (
        "runtime text must be English (neither user input nor agent output); "
        f"found {len(offenders)} CJK literals:\n" + "\n".join(offenders[:20])
    )
