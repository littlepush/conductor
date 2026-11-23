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
import subprocess
from pathlib import Path

import pytest

import baton
import conductor
import conductor_service
import podium

_CJK_RANGES = (
    ("\u4e00", "\u9fff"),  # CJK unified ideographs
    ("\u3400", "\u4dbf"),  # extension A
    ("\u3000", "\u303f"),  # CJK punctuation
    ("\uff00", "\uffef"),  # full-width forms and half-width kana
    ("\u3040", "\u30ff"),  # hiragana and katakana
    ("\u31f0", "\u31ff"),  # katakana phonetic extensions
    ("\u1100", "\u11ff"),  # Hangul jamo
    ("\u3130", "\u318f"),  # Hangul compatibility jamo
    ("\ua960", "\ua97f"),  # Hangul jamo extended A
    ("\uac00", "\ud7ff"),  # Hangul syllables and extended B
    ("\uf900", "\ufaff"),  # CJK compatibility ideographs
    ("\U0001aff0", "\U0001b16f"),  # kana supplements and extended forms
    ("\U00020000", "\U0003ffff"),  # supplementary CJK ideographs
)

# These exact external names are matched against backend organization/project data.
# Other literals in this module are checked like every other runtime module.
_CJK_LITERAL_ALLOWLIST = {
    Path(baton.__file__).parent / "providers" / "zcode" / "project_token.py": {
        "\u9ed8\u8ba4\u673a\u6784": "BigModel default organization name substring",
        "\u9ed8\u8ba4\u9879\u76ee": "BigModel default project name substring",
    },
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
            and node.value not in _CJK_LITERAL_ALLOWLIST.get(path, {})
        ):
            hits.append(f"{path.name}:{node.lineno} {node.value.strip()[:40]!r}")
    return hits


def test_runtime_sources_have_no_unregistered_cjk_literals() -> None:
    """No string literal under podium / baton / conductor / conductor_service runtime sources may carry CJK text."""
    offenders: list[str] = []
    for package in (podium, baton, conductor, conductor_service):
        for path in (Path(package.__file__).parent).rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            offenders.extend(f"{package.__name__}/{hit}" for hit in _cjk_literals(path))
    assert not offenders, (
        "runtime text must be English (neither user input nor agent output); "
        f"found {len(offenders)} CJK literals:\n" + "\n".join(offenders[:20])
    )


@pytest.mark.parametrize(
    "value",
    [
        "\u6c49",
        "\u3042",
        "\u30a2",
        "\ud55c",
        "\u1100",
        "\uff76",
        "\U00020000",
        "\U00030000",
        "\U0001b001",
    ],
)
def test_cjk_detector_covers_all_registered_scripts(value: str) -> None:
    assert _has_cjk(value)


@pytest.mark.parametrize("value", ["English", "API error 400", "café", "→ ✓"])
def test_cjk_detector_does_not_reject_other_scripts(value: str) -> None:
    assert not _has_cjk(value)


def test_literal_exceptions_do_not_exempt_the_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = tmp_path / "sample.py"
    allowed = "\u9ed8\u8ba4\u9879\u76ee"
    rejected = "\u672a\u767b\u8bb0"
    path.write_text(f"allowed = {allowed!r}\nrejected = {rejected!r}\n", encoding="utf-8")
    monkeypatch.setitem(_CJK_LITERAL_ALLOWLIST, path, {allowed: "External project name"})
    hits = _cjk_literals(path)
    assert len(hits) == 1
    assert "sample.py:2" in hits[0]
    assert rejected in hits[0]


def test_repository_owned_filenames_use_english() -> None:
    """Tracked filenames must not contain CJK characters, including design assets."""
    root = Path(__file__).resolve().parents[2]
    names = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode().split("\0")
    offenders = [name for name in names if _has_cjk(name)]
    assert not offenders, "Repository-owned filenames must use English: " + repr(offenders)
