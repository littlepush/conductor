"""Check the public candidate's tracked source text for unexplained CJK text.

Markdown and the tracked plain-text visual-calibration reports are handled by
the documentation acceptance task. This check covers every other tracked
UTF-8 text file, including source code, scripts, configuration, test data,
comments, UI text, and built-in prompts. It checks both literal characters and
Unicode escapes that generate CJK text.
"""

from __future__ import annotations

import ast
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent

CJK_CODEPOINT_RANGES = (
    (0x4E00, 0x9FFF),
    (0x3400, 0x4DBF),
    (0x3000, 0x303F),
    (0xFF00, 0xFFEF),
    (0x3040, 0x30FF),
    (0x31F0, 0x31FF),
    (0x1100, 0x11FF),
    (0x3130, 0x318F),
    (0xA960, 0xA97F),
    (0xAC00, 0xD7FF),
    (0xF900, 0xFAFF),
    (0x1AFF0, 0x1B16F),
    (0x20000, 0x3FFFF),
)

DOCUMENT_SUFFIXES = {".md"}
CALIBRATION_REPORT_PREFIX = "musical/frontend/visual/calibration/"

UNICODE_ESCAPE_RUN_PATTERN = re.compile(
    r"(?<!\\)(?:\\\\)*(?P<escape>\\(?:u(?:[0-9A-Fa-f]{4}|\{[0-9A-Fa-f]{1,6}\})|U[0-9A-Fa-f]{8}))"
)


def _contains_cjk(text: str) -> bool:
    """Return whether text contains a character in a registered CJK range."""
    return any(
        lower <= ord(character) <= upper
        for character in text
        for lower, upper in CJK_CODEPOINT_RANGES
    )


def _decode_escapes(text: str) -> str:
    """Decode an ASCII-only sequence used to document one allowed value."""
    return text.encode("ascii").decode("unicode_escape")


def _decode_unicode_escape(value: str) -> str:
    """Decode one JavaScript-, Swift-, JSON-, or shell-style Unicode escape."""
    if value.startswith(r"\u{"):
        return chr(int(value[3:-1], 16))
    prefix_length = 2
    return chr(int(value[prefix_length:], 16))


@dataclass(frozen=True)
class AllowedText:
    """One exact CJK value retained for a documented test-data reason."""

    value: str
    reason: str


_DOCUMENT_SYNC_REASON = (
    "Verbatim test input from the authoritative Chinese manuals; remove this "
    "entry when the documentation acceptance task translates the matching text."
)

ALLOWED_PYTHON_TEXT: dict[str, tuple[AllowedText, ...]] = {
    "baton/src/baton/providers/zcode/project_token.py": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\u9ed8\u8ba4\u673a\u6784",
                "External BigModel organization name required for runtime matching.",
            ),
            (
                r"\u9ed8\u8ba4\u9879\u76ee",
                "External BigModel project name required for runtime matching.",
            ),
        )
    ),
    "baton/tests/test_zcode_project_token.py": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\u9ed8\u8ba4\u673a\u6784",
                "External BigModel organization name used by the project-location test.",
            ),
            (
                r"\u9ed8\u8ba4\u9879\u76ee",
                "External BigModel project name used by the project-location test.",
            ),
        )
    ),
    "podium/tests/conductor/test_renderer.py": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\u8bf7\u628a\u767b\u5f55\u9875\u7684\u62a5\u9519\u63d0\u793a\u6539\u5f97\u53cb\u597d\u4e00\u4e9b",
                "User input used to verify that prompt assembly preserves non-English text verbatim.",
            ),
            (
                r"\u8fd9\u662f\u6b65\u9aa4\u7684\u539f\u59cb\u8f93\u51fa\u5168\u6587\u3002",
                "Agent output used to verify that formatter prompts preserve non-English text verbatim.",
            ),
        )
    ),
    "podium/tests/test_cli_language.py": tuple(
        AllowedText(chr(codepoint), "Boundary value used to test the CJK detector.")
        for codepoint in (0x4E00, 0x9FFF, 0x3000, 0x303F, 0xFF00, 0xFFEF)
    ),
    "podium/tests/test_documented_api_skill.py": tuple(
        AllowedText(_decode_escapes(value), _DOCUMENT_SYNC_REASON)
        for value in (
            r"### 4.2 \u8ffd\u52a0",
            r"\u4e0d\u5f97\u4ee5 `__` \u5f00\u5934",
            r"\u5fc5\u987b\u662f `steps` \u4e2d\u5df2\u58f0\u660e\u7684\u6b65\u9aa4",
            r'\u53ea\u5141\u8bb8 `{"artifact": "<key>"}` \u5f62\u6001',
            r"\u58f0\u660e\u4e86 `providers` \u5217\u8868\u7684\u6b65\u9aa4\u4e0d\u5f97\u518d\u58f0\u660e\u672c\u5b57\u6bb5\u4e0e `agent` / `thought_level` / `model`",
            r"\u5fc5\u586b\u4e14\u975e\u7a7a\uff08\u7eaf\u7a7a\u767d\u89c6\u4e3a\u7a7a\uff09",
            r"\u65e0\u8def\u7531\u8868 = \u7ec8\u6001\u6b65\u9aa4",
            r'`"end"`\uff08\u6210\u529f\u6536\u5c3e\uff0cturn completed\uff09',
            r"\u63a5\u53e3\u5f62\u6001\u53d8\u5316\u65f6\u5148\u66f4\u65b0\u672c\u624b\u518c\u4e0e `docs/templates.md`\uff0c\u518d\u5728\u540c\u4e00\u53d8\u66f4\u5185\u540c\u6b65\u6838\u5bf9\u4e24\u4efd\u9759\u6001 SKILL \u4e0e\u6587\u6863\u68c0\u67e5\u6d4b\u8bd5\uff08`podium/tests/test_documented_api_skill.py`\uff09",
            r"\u672c\u89c4\u8303\u6216\u6a21\u677f HTTP \u63a5\u53e3\u53d8\u5316\u65f6\uff0c\u5148\u66f4\u65b0 api.md \u00a711 \u4e0e\u672c\u89c4\u8303\uff0c\u518d\u5728\u540c\u4e00\u53d8\u66f4\u5185\u540c\u6b65\u6838\u5bf9\u4e24\u4efd\u9759\u6001 SKILL \u4e0e\u6587\u6863\u68c0\u67e5\u6d4b\u8bd5 `podium/tests/test_documented_api_skill.py`",
            r"`original_name` \u4e0e `original` \u90fd\u4e3a null",
            r"\u66f4\u65b0\u548c\u6539\u540d\u65f6\u5fc5\u987b\u53d1\u9001\u7f16\u8f91\u5668\u6253\u5f00\u65f6",
        )
    ),
    "podium/tests/test_runtime_language.py": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (r"\u9ed8\u8ba4\u673a\u6784", "External BigModel organization name test input."),
            (r"\u9ed8\u8ba4\u9879\u76ee", "External BigModel project name test input."),
            (r"\u672a\u767b\u8bb0", "Rejected synthetic value used by the allowlist test."),
        )
    )
    + tuple(
        AllowedText(
            chr(codepoint), "Boundary or representative value used by the CJK detector test."
        )
        for codepoint in (
            0x4E00,
            0x9FFF,
            0x3400,
            0x4DBF,
            0x3000,
            0x303F,
            0xFF00,
            0xFFEF,
            0x3040,
            0x30FF,
            0x31F0,
            0x31FF,
            0x1100,
            0x11FF,
            0x3130,
            0x318F,
            0xA960,
            0xA97F,
            0xAC00,
            0xD7FF,
            0xF900,
            0xFAFF,
            0x1AFF0,
            0x1B16F,
            0x20000,
            0x3FFFF,
            0x6C49,
            0x3042,
            0x30A2,
            0xD55C,
            0xFF76,
            0x30000,
            0x1B001,
        )
    ),
}

ALLOWED_NON_PYTHON_ESCAPES: dict[str, dict[str, str]] = {
    "musical/frontend/src/lib/uiLanguage.test.ts": {
        escape: "Range boundary used by the UI-language detector test."
        for escape in (
            r"\u4e00",
            r"\u9fff",
            r"\u3400",
            r"\u4dbf",
            r"\u3000",
            r"\u303f",
            r"\uff00",
            r"\uffef",
        )
    },
}


def _tracked_paths() -> tuple[str, ...]:
    """Return the repository's tracked paths from the current Git index."""
    output = subprocess.check_output(["git", "ls-files", "-z"], cwd=REPOSITORY_ROOT)
    return tuple(item.decode(errors="surrogateescape") for item in output.split(b"\0") if item)


def _is_document_path(relative_path: str) -> bool:
    """Return whether a tracked text file belongs to the documentation task."""
    suffix = Path(relative_path).suffix.lower()
    if suffix in DOCUMENT_SUFFIXES:
        return True
    return relative_path.startswith(CALIBRATION_REPORT_PREFIX) and suffix == ".txt"


def _source_text(relative_path: str) -> str | None:
    """Read a tracked source file, or return None for documents and binary files."""
    path = REPOSITORY_ROOT / relative_path
    if _is_document_path(relative_path):
        return None
    content = path.read_bytes()
    if b"\0" in content:
        return None
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _python_cjk_literals(text: str) -> list[tuple[int, str]]:
    """Return line numbers and decoded CJK string literals from Python source."""
    tree = ast.parse(text)
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and _contains_cjk(node.value)
    ]


def _sample(text: str) -> str:
    """Return a compact representation for a failure report."""
    return text.strip().replace("\n", r"\n")[:120]


def _cjk_unicode_escapes(text: str) -> list[tuple[int, str]]:
    """Return offsets and active Unicode escapes that generate CJK characters."""
    hits: list[tuple[int, str]] = []
    for match in UNICODE_ESCAPE_RUN_PATTERN.finditer(text):
        escape = match.group("escape")
        if _contains_cjk(_decode_unicode_escape(escape)):
            hits.append((match.start("escape"), escape))
    return hits


def test_cjk_detector_covers_registered_ranges() -> None:
    """Every registered range boundary must be detected."""
    for lower, upper in CJK_CODEPOINT_RANGES:
        assert _contains_cjk(chr(lower))
        assert _contains_cjk(chr(upper))


def test_cjk_detector_accepts_other_text() -> None:
    """Latin text, symbols, and emoji must not be rejected."""
    assert not _contains_cjk("English café → ✓ ☃")


def test_allowed_text_entries_have_specific_paths_values_and_reasons() -> None:
    """Every exception names one repository path, exact value, and written reason."""
    for relative_path, entries in ALLOWED_PYTHON_TEXT.items():
        assert relative_path and not Path(relative_path).is_absolute()
        for entry in entries:
            assert entry.value and _contains_cjk(entry.value)
            assert entry.reason.strip()

    for relative_path, entries in ALLOWED_NON_PYTHON_ESCAPES.items():
        assert relative_path and not Path(relative_path).is_absolute()
        for escape, reason in entries.items():
            assert _contains_cjk(_decode_unicode_escape(escape))
            assert reason.strip()


def test_only_document_reports_are_excluded_from_calibration_scan() -> None:
    """Calibration scripts and data are source inputs, while reports are documents."""
    prefix = CALIBRATION_REPORT_PREFIX
    assert _is_document_path(f"{prefix}batch-a/README.md")
    assert _is_document_path(f"{prefix}batch-a/visual-run-final.txt")
    assert not _is_document_path(f"{prefix}batch-a/walkthrough.cjs")
    assert not _is_document_path(f"{prefix}batch-a/manifest.json")


def test_unicode_escape_scan_uses_backslash_parity() -> None:
    """An odd backslash count activates the final Unicode escape; an even count does not."""
    suffix = "u4e2d"
    assert _cjk_unicode_escapes("\\" + suffix) == [(0, "\\" + suffix)]
    assert _cjk_unicode_escapes("\\" * 2 + suffix) == []
    assert _cjk_unicode_escapes("\\" * 3 + suffix) == [(2, "\\" + suffix)]
    assert _cjk_unicode_escapes("\\" * 4 + suffix) == []


def test_unicode_escape_scan_supports_braced_and_long_forms() -> None:
    """JavaScript braced escapes and eight-digit escapes use the same parity rule."""
    braced = "\\" + "u{4e2d}"
    long_form = "\\" + "U00004e2d"
    assert _cjk_unicode_escapes(braced) == [(0, braced)]
    assert _cjk_unicode_escapes(long_form) == [(0, long_form)]
    assert _cjk_unicode_escapes("\\" + "u00a9") == []


def test_public_candidate_source_text_has_no_unexplained_cjk() -> None:
    """Tracked public source text must contain no unexplained CJK characters."""
    offenders: list[str] = []
    used_python_allowances: set[tuple[str, str]] = set()
    used_escape_allowances: set[tuple[str, str]] = set()

    for relative_path in _tracked_paths():
        if _contains_cjk(relative_path):
            offenders.append(f"{relative_path}: repository-owned filename")

        text = _source_text(relative_path)
        if text is None:
            continue

        for line_number, line in enumerate(text.splitlines(), start=1):
            if _contains_cjk(line):
                offenders.append(
                    f"{relative_path}:{line_number}: literal CJK text: {_sample(line)!r}"
                )

        if relative_path.endswith(".py"):
            allowed = {
                item.value: item.reason for item in ALLOWED_PYTHON_TEXT.get(relative_path, ())
            }
            for line_number, value in _python_cjk_literals(text):
                if value in allowed:
                    used_python_allowances.add((relative_path, value))
                    continue
                offenders.append(
                    f"{relative_path}:{line_number}: decoded Python string: {_sample(value)!r}"
                )
            continue

        allowed_escapes = ALLOWED_NON_PYTHON_ESCAPES.get(relative_path, {})
        for offset, escape in _cjk_unicode_escapes(text):
            if escape in allowed_escapes:
                used_escape_allowances.add((relative_path, escape))
                continue
            line_number = text.count("\n", 0, offset) + 1
            offenders.append(
                f"{relative_path}:{line_number}: Unicode escape generates CJK text: {escape}"
            )

    expected_python_allowances = {
        (path, item.value) for path, items in ALLOWED_PYTHON_TEXT.items() for item in items
    }
    expected_escape_allowances = {
        (path, escape)
        for path, allowances in ALLOWED_NON_PYTHON_ESCAPES.items()
        for escape in allowances
    }
    stale_python_allowances = expected_python_allowances - used_python_allowances
    stale_escape_allowances = expected_escape_allowances - used_escape_allowances

    assert not stale_python_allowances, "Remove unused Python CJK allowances: " + repr(
        sorted(stale_python_allowances)
    )
    assert not stale_escape_allowances, "Remove unused Unicode-escape allowances: " + repr(
        sorted(stale_escape_allowances)
    )
    assert not offenders, (
        f"Public candidate source text contains {len(offenders)} unexplained CJK hits:\n"
        + "\n".join(offenders[:100])
    )
