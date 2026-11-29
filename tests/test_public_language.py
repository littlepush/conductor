"""Check all tracked public-candidate text for unexplained CJK text.

The check covers documentation, source code, scripts, configuration, test
data, comments, UI text, and built-in prompts. It checks literal characters
and Unicode escapes that generate CJK text.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
PUBLIC_CANDIDATE_REVISION = "HEAD"
DOCUMENTATION_BASELINE = "2c639804"
DOCUMENTATION_INVENTORY = "docs/documentation-inventory.md"
DOCUMENTATION_LANGUAGE_REVIEW = "tests/documentation_language_review.json"
VISUAL_MANIFEST = "musical/frontend/visual/manifest.mjs"
VISUAL_CALIBRATION = "musical/frontend/visual/calibration/README.md"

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

UNICODE_ESCAPE_RUN_PATTERN = re.compile(
    r"(?<!\\)(?:\\\\)*(?P<escape>\\(?:u(?:[0-9A-Fa-f]{4}|\{[0-9A-Fa-f]{1,6}\})|U[0-9A-Fa-f]{8}))"
)
LATIN_WORD_PATTERN = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
INLINE_CODE_PATTERN = re.compile(r"`[^`]*`")

COMMON_ENGLISH_WORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "for",
        "from",
        "had",
        "has",
        "have",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "may",
        "must",
        "no",
        "not",
        "of",
        "on",
        "only",
        "or",
        "our",
        "should",
        "so",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "to",
        "under",
        "use",
        "used",
        "uses",
        "using",
        "was",
        "we",
        "were",
        "when",
        "where",
        "which",
        "while",
        "will",
        "with",
        "without",
        "you",
        "your",
    ]
)
COMMON_NON_ENGLISH_LATIN_WORDS = frozenset(
    [
        "al",
        "alla",
        "aux",
        "avec",
        "cada",
        "ce",
        "cette",
        "como",
        "con",
        "da",
        "das",
        "de",
        "del",
        "den",
        "der",
        "des",
        "die",
        "du",
        "el",
        "ella",
        "en",
        "para",
        "por",
        "que",
        "qui",
        "le",
        "les",
        "los",
        "mais",
        "mit",
        "nicht",
        "oder",
        "pero",
        "pour",
        "se",
        "sin",
        "sur",
        "un",
        "una",
        "une",
        "und",
        "von",
        "y",
    ]
)


def _contains_cjk(text: str) -> bool:
    """Return whether text contains a character in a registered CJK range."""
    return any(
        lower <= ord(character) <= upper
        for character in text
        for lower, upper in CJK_CODEPOINT_RANGES
    )


def _markdown_prose_fragments(text: str) -> tuple[str, ...]:
    """Return prose blocks while excluding fenced code and Markdown tables."""
    fragments: list[str] = []
    paragraph: list[str] = []
    in_fence = False

    def flush_paragraph() -> None:
        if paragraph:
            fragments.append(" ".join(paragraph))
            paragraph.clear()

    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            flush_paragraph()
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if not line.strip():
            flush_paragraph()
            continue
        if line.startswith("|"):
            flush_paragraph()
            fragments.append(line)
            continue
        paragraph.append(line)
    flush_paragraph()
    return tuple(fragments)


def _looks_like_non_english_latin_prose(text: str) -> bool:
    """Detect long Latin-script prose dominated by common non-English words."""
    without_code = INLINE_CODE_PATTERN.sub(" ", text)
    words = [word.lower() for word in LATIN_WORD_PATTERN.findall(without_code)]
    if len(words) < 12:
        return False
    english_count = sum(word in COMMON_ENGLISH_WORDS for word in words)
    non_english_count = sum(word in COMMON_NON_ENGLISH_LATIN_WORDS for word in words)
    return non_english_count >= 3 and non_english_count > english_count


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
    """One exact CJK value retained at a specific path for a documented reason."""

    value: str
    reason: str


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

_SKILL_TOKEN_TEST_PATH = "musical/frontend/src/components/prompt-input/skillToken.test.ts"
_PRESERVED_FRONTEND_REASON_BY_PATH = {
    "musical/frontend/src/components/Markdown.test.tsx": (
        "Session message content supplied to the Markdown renderer; the renderer must not "
        "rewrite it."
    ),
    "musical/frontend/src/components/prompt-input/ComposerInput.test.tsx": (
        "User-authored composer text used to verify editing and skill-token behavior verbatim."
    ),
    "musical/frontend/src/components/prompt-input/PromptInput.test.tsx": (
        "User-authored prompt text used to verify the input control without rewriting it."
    ),
    _SKILL_TOKEN_TEST_PATH: (
        "User-authored composer text used to verify skill-token parsing without rewriting it."
    ),
    "musical/frontend/src/features/console/Composer.test.tsx": (
        "Conversation text and user-configured output values supplied to the composer must "
        "remain verbatim."
    ),
    "musical/frontend/src/features/console/Inspector.test.tsx": (
        "Agent output supplied in a session event must remain unchanged in the inspector."
    ),
    "musical/frontend/src/features/console/SessionItem.test.tsx": (
        "A session title returned by the server must remain unchanged in the session list."
    ),
    "musical/frontend/src/features/console/closeInstance.test.ts": (
        "User-authored draft text must remain unchanged while an instance closes."
    ),
    "musical/frontend/src/features/console/timeline/HumanBanner.test.tsx": (
        "Human-request questions, options, and answers supplied by provider frames must remain "
        "verbatim."
    ),
    "musical/frontend/src/features/console/timeline/InputDetailDrawer.test.tsx": (
        "Human-request fields supplied by provider frames must remain unchanged in the detail "
        "drawer."
    ),
    "musical/frontend/src/features/console/timeline/Timeline.renderIsolation.test.tsx": (
        "Agent output supplied by timeline events must remain unchanged across isolated renders."
    ),
    "musical/frontend/src/features/console/timeline/Timeline.test.tsx": (
        "Text supplied by persisted session events must remain unchanged in the timeline."
    ),
    "musical/frontend/src/features/console/timeline/model.test.ts": (
        "Text fields supplied by persisted session events must remain unchanged during timeline "
        "model updates."
    ),
    "musical/frontend/src/features/console/timeline/rows.test.tsx": (
        "Agent event text and file paths must remain unchanged when timeline rows render."
    ),
    "musical/frontend/src/features/file-viewer/PreviewView.test.tsx": (
        "External file content must remain unchanged when the file preview renders it."
    ),
    "musical/frontend/src/features/open-session/OpenSessionModal.test.tsx": (
        "Session titles returned by the server must remain unchanged in the open-session list."
    ),
    "musical/frontend/src/features/settings/templates/StepInspector.test.tsx": (
        "User-defined template prompts and output values must remain unchanged in the inspector."
    ),
    "musical/frontend/src/features/settings/templates/TransitionPanel.test.tsx": (
        "User-defined template routing values must remain unchanged in the transition editor."
    ),
    "musical/frontend/src/features/settings/templates/canvasComponents.test.tsx": (
        "User-defined template labels and output values must remain unchanged on the canvas."
    ),
    "musical/frontend/src/features/settings/templates/model.test.ts": (
        "User-defined template prompts, conditions, and output values must survive model parsing "
        "and serialization verbatim."
    ),
    "musical/frontend/src/lib/filePaths.test.ts": (
        "User-supplied local file paths must remain unchanged during path parsing."
    ),
    "musical/frontend/src/lib/sessionTitle.test.ts": (
        "Session title values supplied to the title store must remain unchanged."
    ),
    "musical/frontend/src/lib/ws/client.test.ts": (
        "Session and queue text supplied by server events must remain unchanged in the client."
    ),
    "musical/frontend/src/stores/draft.test.ts": (
        "User-authored draft text must remain unchanged in browser storage."
    ),
}
_SKILL_METADATA_REASON = (
    "Skill metadata returned by provider discovery; names, descriptions, and sources must remain "
    "verbatim."
)
_PRESERVED_FRONTEND_REASON_BY_VALUE = {
    (_SKILL_TOKEN_TEST_PATH, _decode_escapes(value)): _SKILL_METADATA_REASON
    for value in (
        r"\"kimi \u00b7 \u7528\u6237\"",
        r"\"kimi \u4e13\u5c5e\"",
        r"\"zcode \u00b7 \u63d2\u4ef6\"",
        r"\"zcode \u00b7 \u7528\u6237\"",
        r"\"\u5185\u7f51\u96c6\u7fa4\u4fe1\u606f\"",
        r"\"\u5f00\u53d1\u57fa\u7840\u89c4\u8303\"",
        r"\"\u63d2\u4ef6\"",
        r"\"\u7528\u6237\"",
        r"\"\u89c4\u8303\u8bbe\u8ba1\u6807\u51c6\"",
    )
}


def _preserved_frontend_reason(relative_path: str, value: str) -> str:
    """Return the documented source and preservation reason for one frontend value."""
    return _PRESERVED_FRONTEND_REASON_BY_VALUE.get(
        (relative_path, value), _PRESERVED_FRONTEND_REASON_BY_PATH[relative_path]
    )


_RAW_REASON_PLACEHOLDER = "Assigned from the source-specific reason maps above."


# BEGIN PRESERVED iOS FIXTURE DATA
# iOS visual fixtures mirror the Penpot Campus boards, whose session titles
# and composer texts are Chinese; the guard preserves them verbatim.
_RAW_IOS_FIXTURE_VALUES: dict[str, tuple[AllowedText, ...]] = {
    "c_major/c_major_ios/Sources/Shared/Session/SessionConsoleModel.swift": (
        AllowedText(
            _decode_escapes(
                r"\u53cc\u5199\u7a97\u53e3\u671f\u5efa\u8bae\u907f\u5f00\u5468\u4e94\u5cf0\u503c\uff0c\u5148\u5728\u5f71\u5b50\u5e93\u6821\u9a8c\u3002"
            ),
            _RAW_REASON_PLACEHOLDER,
        ),
        AllowedText(
            _decode_escapes(
                r"\u53d1\u5e03\u524d\u66f4\u65b0 VERSION.md \u548c\u53d8\u66f4\u65e5\u5fd7"
            ),
            _RAW_REASON_PLACEHOLDER,
        ),
        AllowedText(
            _decode_escapes(
                r"\u628a\u5bf9\u8d26\u6a21\u5757\u7684\u5b58\u50a8\u5f15\u64ce\u6539\u4e3a PostgreSQL \u65b9\u6848"
            ),
            _RAW_REASON_PLACEHOLDER,
        ),
        AllowedText(
            _decode_escapes(r"\u652f\u4ed8\u6a21\u5757\u91cd\u6784"), _RAW_REASON_PLACEHOLDER
        ),
        AllowedText(
            _decode_escapes(
                r"\u66f4\u65b0 README \u5b89\u88c5\u7ae0\u8282\uff0c\u8865\u5145\u4ece\u5907\u4efd\u6062\u590d\u7684\u6b65\u9aa4"
            ),
            _RAW_REASON_PLACEHOLDER,
        ),
        AllowedText(
            _decode_escapes(r"\u6838\u5bf9 rollback.md \u91cc\u7684\u56de\u6eda\u987a\u5e8f"),
            _RAW_REASON_PLACEHOLDER,
        ),
        AllowedText(
            _decode_escapes(
                r"\u68c0\u67e5\u53d1\u5e03\u6e05\u5355\u5e76\u51c6\u5907\u56de\u6eda\u8bf4\u660e"
            ),
            _RAW_REASON_PLACEHOLDER,
        ),
        AllowedText(
            _decode_escapes(
                r"\u7ed9 ledger.bin \u7684\u89e3\u6790\u52a0\u4e0a\u5355\u5143\u6d4b\u8bd5"
            ),
            _RAW_REASON_PLACEHOLDER,
        ),
        AllowedText(
            _decode_escapes(
                r"\u8865\u5145\uff1a\u6570\u636e\u5e93\u9009\u578b\u786e\u5b9a\u540e\u66f4\u65b0\u8fc1\u79fb\u7ae0\u8282"
            ),
            _RAW_REASON_PLACEHOLDER,
        ),
        AllowedText(
            _decode_escapes(
                r"\u8865\u5145\uff1a\u8fc1\u79fb\u7ae0\u8282\u52a0\u56de\u6eda\u7b56\u7565"
            ),
            _RAW_REASON_PLACEHOLDER,
        ),
        AllowedText(
            _decode_escapes(
                r"\u8dd1\u5b8c\u8fd9\u8f6e\u540e\u628a\u8fc1\u79fb\u811a\u672c\u63d0\u4ea4\u5230 dev \u5206\u652f"
            ),
            _RAW_REASON_PLACEHOLDER,
        ),
        AllowedText(
            _decode_escapes(
                r"\u9700\u8981\u5148\u786e\u8ba4 pg_dump \u7684\u7a97\u53e3\u671f\u2026"
            ),
            _RAW_REASON_PLACEHOLDER,
        ),
        AllowedText(
            _decode_escapes(
                r"\u9700\u8981\u5148\u786e\u8ba4\u6570\u636e\u5e93\u8fc1\u79fb\u6b65\u9aa4\u3002"
            ),
            _RAW_REASON_PLACEHOLDER,
        ),
    ),
    "c_major/c_major_ios/Sources/Shared/Session/SessionListModel.swift": (
        AllowedText(
            _decode_escapes(r"review baton \u4e0a\u62a5\u534f\u8bae\u5b9e\u73b0"),
            _RAW_REASON_PLACEHOLDER,
        ),
        AllowedText(
            _decode_escapes(r"\u4fee\u590d podium WS \u65ad\u7ebf\u91cd\u8fde"),
            _RAW_REASON_PLACEHOLDER,
        ),
        AllowedText(
            _decode_escapes(r"\u534f\u8bae\u517c\u5bb9\u6027\u68c0\u67e5"), _RAW_REASON_PLACEHOLDER
        ),
        AllowedText(
            _decode_escapes(r"\u540c\u6b65\u6784\u5efa\u4f9d\u8d56"), _RAW_REASON_PLACEHOLDER
        ),
        AllowedText(
            _decode_escapes(r"\u652f\u4ed8\u6a21\u5757\u91cd\u6784"), _RAW_REASON_PLACEHOLDER
        ),
        AllowedText(
            _decode_escapes(r"\u6574\u7406\u53d1\u5e03 checklist v0.2"), _RAW_REASON_PLACEHOLDER
        ),
        AllowedText(
            _decode_escapes(r"\u8fc1\u79fb\u524d\u5907\u4efd\u8ba1\u5212"), _RAW_REASON_PLACEHOLDER
        ),
    ),
    "c_major/c_major_ios/Tests/ComposerTextViewTests.swift": (
        AllowedText(_decode_escapes(r"sent \u4f60"), _RAW_REASON_PLACEHOLDER),
        AllowedText(_decode_escapes(r"\u4f60\u597d\uff0c\u7ee7\u7eed"), _RAW_REASON_PLACEHOLDER),
        AllowedText(_decode_escapes(r"\u4f60"), _RAW_REASON_PLACEHOLDER),
    ),
    "c_major/c_major_ios/Tests/ComposerModelsTests.swift": (
        AllowedText(
            _decode_escapes(r"\u6a21\u578b\u540d\u79f0ending-in-Z"), _RAW_REASON_PLACEHOLDER
        ),
    ),
    "c_major/c_major_ios/Sources/Shared/Views/NewSessionView.swift": (
        AllowedText(
            _decode_escapes(
                r"\u628a\u5bf9\u8d26\u6a21\u5757\u7684\u5b58\u50a8\u5f15\u64ce\u6539\u4e3a PostgreSQL \u65b9\u6848"
            ),
            _RAW_REASON_PLACEHOLDER,
        ),
    ),
    "c_major/c_major_ios/Sources/Shared/Views/ComponentCatalog/ComponentCatalogView.swift": (
        AllowedText(
            _decode_escapes(
                r"\u8bf7\u8f93\u5165\u4f1a\u8bdd\u7684\u5de5\u4f5c\u76ee\u5f55\u8def\u5f84\uff0c\u8f83\u957f\u7684\u8bf4\u660e\u6587\u5b57\u5fc5\u987b\u4fdd\u7559\u5728\u8f93\u5165\u6846\u7684\u5185\u5bb9\u533a\u57df\u5185"
            ),
            _RAW_REASON_PLACEHOLDER,
        ),
    ),
    "c_major/c_major_ios/Sources/Shared/Input/ComposerModel.swift": (
        AllowedText(
            _decode_escapes(r"\u53cc\u5199\u671f\u95f4\u51fa\u95ee\u9898\u600e\u4e48\u56de\u9000"),
            _RAW_REASON_PLACEHOLDER,
        ),
    ),
}

_PRESERVED_IOS_FIXTURE_REASON_BY_PATH = {
    "c_major/c_major_ios/Sources/Shared/Input/ComposerModel.swift": (
        "Fixture takeover answer mirroring the Penpot waiting board verbatim."
    ),
    "c_major/c_major_ios/Sources/Shared/Session/SessionConsoleModel.swift": (
        "Visual-fixture frames replaying the Penpot board session content verbatim."
    ),
    "c_major/c_major_ios/Sources/Shared/Session/SessionListModel.swift": (
        "Fixture session rows copied from the Penpot Campus boards."
    ),
    "c_major/c_major_ios/Tests/ComposerTextViewTests.swift": (
        "User-authored composer text used to verify IME composition handling verbatim."
    ),
    "c_major/c_major_ios/Tests/ComposerModelsTests.swift": (
        "User-authored choice text used to verify draft persistence verbatim."
    ),
    "c_major/c_major_ios/Sources/Shared/Views/NewSessionView.swift": (
        "Preview fixture text mirroring the Penpot composer board."
    ),
    "c_major/c_major_ios/Sources/Shared/Views/ComponentCatalog/ComponentCatalogView.swift": (
        "Catalog example placeholder verifying long Chinese text stays inside the field."
    ),
}


def _preserved_ios_fixture_reason(relative_path: str, value: str) -> str:
    return _PRESERVED_IOS_FIXTURE_REASON_BY_PATH[relative_path]


_RAW_IOS_FIXTURE_FRAGMENTS: dict[str, tuple[AllowedText, ...]] = {
    relative_path: tuple(
        AllowedText(item.value, _preserved_ios_fixture_reason(relative_path, item.value))
        for item in entries
    )
    for relative_path, entries in _RAW_IOS_FIXTURE_VALUES.items()
}

ALLOWED_IOS_FIXTURE_FRAGMENTS = _RAW_IOS_FIXTURE_FRAGMENTS
# END PRESERVED iOS FIXTURE DATA


# BEGIN PRESERVED FRONTEND TEST DATA
_RAW_FRONTEND_SOURCE_FRAGMENTS: dict[str, tuple[AllowedText, ...]] = {
    "musical/frontend/src/components/Markdown.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"**\u91cd\u70b9**\\n\\n- \u7532\\n- \u4e59\\n\\n| \u5217A | \u5217B |\\n| --- | --- |\\n| 1 | 2 |\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u53ea\u6709\u4e00\u6bb5\u8bdd\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5df2\u5b8c\u6210\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6d41\u5f0f\u8f93\u51fa\u4e2d\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u770b `width` \u53d8\u91cf\uff1a\\n\\n```python\\nx = 1\\n```\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u770b\u622a\u56fe\uff1a[shot](/Users/me/.agents/tmp/x/a.png)\u3001[home](~/.agents/tmp/b.png)\u3001[local](file:///Users/me/c.md)\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u91cd\u70b9\"", _RAW_REASON_PLACEHOLDER),
        )
    ),
    "musical/frontend/src/components/prompt-input/ComposerInput.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (r"\" \u518d\u8bf4\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"/etc/hosts \u4e0e /how-to \u548c /make-design, \u4ee5\u53ca\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"/how-to-coding \u5148\u91cd\u6784 /make-design \u518d\u5b9e\u73b0\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"/how-to-coding \u5df2\u5b8c\u6210\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"/how-to-coding \u5f00\u59cb\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u4f60\u597d\"", _RAW_REASON_PLACEHOLDER),
            (r"\"\u4f60\u597d\\n\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u5148 /how-to-cod \u518d\u8bf4\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5148 /how-to-coding \u518d\u8bf4\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u524d\u7f00 /how-to-cod \u5c3e\u6ce8\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5f00\u5934  \u7ed3\u5c3e\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5f00\u5934 /how-to-cod \u7ed3\u5c3e\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6709\u5185\u5bb9\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u6b63\u6587\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u7b2c\u4e00\u884c\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u7b2c\u4e00\u884c\\n\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u7b2c\u4e00\u884c\\n\u7b2c\u4e8c\u884c\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u7b2c\u4e8c\u884c\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u91cd\"", _RAW_REASON_PLACEHOLDER),
            (r"\"\u91cd\u6784\"", _RAW_REASON_PLACEHOLDER),
        )
    ),
    "musical/frontend/src/components/prompt-input/PromptInput.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in ((r"\"\u6b63\u6587\"", _RAW_REASON_PLACEHOLDER),)
    ),
    "musical/frontend/src/components/prompt-input/skillToken.test.ts": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"/etc/hosts \u68c0\u67e5\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"/how-to \u8bf7\u91cd\u6784\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"/how-to-coding \u5148\u770b \"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"/how-to-coding \u5148\u770b /jargon-blocklist \u518d\u8bf4\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"/how-to-coding \u5148\u770b /jargon-blocklist\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"/how-to-coding \u548c /how-to-coding\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"/how-to-coding, \u4ee5\u53ca\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"kimi \u00b7 \u7528\u6237\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"kimi \u4e13\u5c5e\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"zcode \u00b7 \u63d2\u4ef6\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"zcode \u00b7 \u7528\u6237\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u4e0d\u5b58\u5728\u7684\u6280\u80fd\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5148 /how-to-coding \u518d\u8bf4\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5185\u7f51\u96c6\u7fa4\u4fe1\u606f\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5f00\u53d1\u57fa\u7840\u89c4\u8303\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u63d2\u4ef6\"", _RAW_REASON_PLACEHOLDER),
            (r"\"\u7528\u6237\"", _RAW_REASON_PLACEHOLDER),
            (r"\"\u89c4\u8303\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u89c4\u8303\u8bbe\u8ba1\u6807\u51c6\"",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/features/console/Composer.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"\u4e0b\u4e00\u6b65\u5148\u8865\u9650\u6d41\u6d4b\u8bd5\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6392\u961f\u4e2d\u7684\u6d88\u606f\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u5199\u4e0b\u4e0b\u4e00\u6b65\u6307\u793a\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u901a\u8fc7\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u9700\u4fee\u6539\"",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/features/console/Inspector.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"\u518d\u8bf4\u56deloop \u9884\u7b97\u8017\u5c3d\u8fd9\u4ef6\u4e8b\u60c5\"",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/features/console/SessionItem.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"\u4f1a\u8bdd\u6807\u9898\"",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/features/console/closeInstance.test.ts": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in ((r"\"\u8349\u7a3f\"", _RAW_REASON_PLACEHOLDER),)
    ),
    "musical/frontend/src/features/console/timeline/HumanBanner.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"PostgreSQL \u8fd8\u662f MySQL\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u4e0d\u7528\u9009\u9879\uff0c\u76f4\u63a5\u6309\u6211\u8bf4\u7684\u505a\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u4e0d\u8dd1\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u4e24\u95ee\u786e\u8ba4\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5361\u4f4f\u7684\u8f6e\u6b21\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5361\u4f4f\u7684\u90a3\u4e00\u8f6e\u600e\u4e48\u5904\u7406\uff1f\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5361\u4f4f\u7684\u90a3\u4e00\u8f6e\u600e\u4e48\u5904\u7406\uff1f\\n\\n\u89c6\u89c9\u5bf9\u6bd4\u57fa\u51c6\u600e\u4e48\u66f4\u65b0\uff1f\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u53ea\u8bb0\u504f\u5dee\u6e05\u5355\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u56de\u8f66\u53d1\u9001\u7684\u81ea\u7531\u56de\u7b54\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u57fa\u51c6\u6211\u81ea\u5df1\u91cd\u5236\uff0c\u5217\u51fa\u504f\u5dee\u5373\u53ef\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u591a\u9009\u786e\u8ba4\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5bf9\u8d26\u4e00\u81f4\u6027\u8981\u6c42\u9ad8\u65f6\u4f18\u5148\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5df2\u7ecf\u5728k8s\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5e2e\u6211\u53d6\u6d88\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6211\u81ea\u5df1\u5728\u754c\u9762\u70b9\u505c\u6b62\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6539\u54ea\u4e9b \u00b7 multi-select\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6539\u54ea\u4e9b\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6539\u54ea\u4e9b\u6587\u4ef6\uff1f\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6539\u54ea\u4e9b\u6587\u4ef6\uff1f\\n\\n\u8981\u4e0d\u8981\u987a\u5e26\u8dd1\u6d4b\u8bd5\uff1f\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6570\u636e\u5e93\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u6d4b\u8bd5\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u6e32\u67d3\u7ed3\u679c\u91cd\u5236\u57fa\u51c6\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u76f4\u63a5\u6309\u6211\u8bf4\u7684\u505a\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u7ee7\u7eed\u7528 postgres\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8981\u4e0d\u8981\u987a\u5e26\u8dd1\u6d4b\u8bd5\uff1f\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u89c6\u89c9\u57fa\u51c6\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u89c6\u89c9\u5bf9\u6bd4\u57fa\u51c6\u600e\u4e48\u66f4\u65b0\uff1f\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u5199\u4e0b\u4e0b\u4e00\u6b65\u6307\u793a\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u786e\u8ba4\u6570\u636e\u5e93\u7c7b\u578b\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u8865\u5145\u9a73\u56de\u610f\u89c1\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u9648\u8ff0\u610f\u89c1\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u8dd1\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u8fd9\u6761\u5907\u6ce8\u4e0d\u968f\u62d2\u7edd\u53d1\u9001\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u9009 PG\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u9009 PG\uff0c\u4e3b\u952e\u65b9\u6848\u7528 UUID\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u901a\u8fc7\"", _RAW_REASON_PLACEHOLDER),
            (r"\"\u9a73\u56de\"", _RAW_REASON_PLACEHOLDER),
        )
    ),
    "musical/frontend/src/features/console/timeline/InputDetailDrawer.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"\u8bf7\u786e\u8ba4\u53d1\u5e03\u65b9\u5f0f\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u786e\u8ba4\u6570\u636e\u5e93\u7c7b\u578b\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u901a\u8fc7\"", _RAW_REASON_PLACEHOLDER),
            (
                r"/\u8bf7\u786e\u8ba4\u6570\u636e\u5e93\u7c7b\u578b/",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/features/console/timeline/Timeline.renderIsolation.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"A \u7684\u7b2c\u4e00\u6bb5\u6b63\u6587\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"A \u7684\u7b2c\u4e8c\u6bb5\u6b63\u6587\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"B \u5df2\u95ed\u5408\u7684\u6b63\u6587\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"B \u7684\u6d41\u5f0f\u6b63\u6587\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"B \u7684\u6d41\u5f0f\u6b63\u6587\u53c8\u957f\u4e86\u4e00\u6bb5\"",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/features/console/timeline/Timeline.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"\u6392\u961f\u7684\u6d88\u606f\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u63a8\u7406\u6b63\u6587\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u6b63\u6587\"", _RAW_REASON_PLACEHOLDER),
        )
    ),
    "musical/frontend/src/features/console/timeline/model.test.ts": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"# \u4f1a\u8bdd\u6807\u9898\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"> \u6539\u5b58\u50a8\u5f15\u64ce\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"PostgreSQL \u8fd8\u662f MySQL\uff1f\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u4e0d\u540c\u610f\uff0c\u6709\u95ee\u9898\u8981\u8865\u5145\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u4e3b\u4ee3\u7406\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u4e3b\u4ee3\u7406\u601d\u8003\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u4ea4\u4ed8\u5b8c\u6210\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u4ea7\u7269\u5185\u5bb9\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u4f1a\u8bdd\u6807\u9898\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u4f60\u597d\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u4f60\u597d\uff0c\u4e16\u754c\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u4f60\u597d\uff0c\u4e16\u754c\uff01\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u4fee\u590d\u767b\u5f55\u8d85\u65f6\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u505c\u6b62\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u5386\u53f2\u6d41\u5f0f\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u540c\u610f\uff0c\u5f00\u59cb\u6267\u884c\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u56de\u590d\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u56de\u663e\u4e0d\u7b97\u7b54\u6848\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u574f\u4e86\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u5b50\u4ee3\u7406\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5b50\u4ee3\u7406\u601d\u8003\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5b50\u4ee3\u7406\u7ed3\u8bba\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u5b8c\u6210\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u5de5\u4f5c\u5b8c\u6210\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u60f3\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u60f3\u4e00\u60f3\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u60f3\u5b8c\u4e86\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6392\u961f\u5185\u5bb9\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6458\u8981\uff1a\u5b8c\u6574\u8bf4\u660e\u89c1\u4ea4\u4ed8\u62a5\u544a\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6539\u4e00\u4e0b\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6539\u5b58\u50a8\u5f15\u64ce\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u65b0\u8f6e\u6b21\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u6b63\u6587\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u6d41\u5f0f\u4e2d\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u771f\u601d\u8003\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u7b2c\u4e00\u6bb5\u601d\u8003\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u7b2c\u4e00\u6bb5\u8f93\u51fa\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u7b2c\u4e8c\u6bb5\u601d\u8003\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u7b2c\u4e8c\u6bb5\u8f93\u51fa\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u7b49\u5f85\u4eba\u5de5\u786e\u8ba4\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u7ed3\u8bba\"", _RAW_REASON_PLACEHOLDER),
            (r"\"\u7ee7\u7eed\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u8981\u7ee7\u7eed\u5417\uff1f\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u5199\u4e0b\u4e0b\u4e00\u6b65\u6307\u793a\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u786e\u8ba4\u53d1\u5e03\u65b9\u5f0f\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u786e\u8ba4\u6570\u636e\u5e93\u7c7b\u578b\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u786e\u8ba4\u6570\u636e\u5e93\u7c7b\u578b\uff1a\u9009\u62e9\u300cPostgreSQL\u300d\uff0c\u8865\u5145\u300c\u9009 PG\u300d\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u7ed9\u51fa\u5ba1\u67e5\u7ed3\u8bba\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u8f93\u51fa\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u8fd9\u662f\u6700\u7ec8\u56de\u7b54\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u901a\u8fc7\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u95ed\u5408\u5168\u6587\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u95ee\u4e00\u4e0b\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u9700\u4fee\u6539\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\uff01\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\uff0c\u4e16\u754c\"",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/features/console/timeline/rows.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"/ws/\u524d\u7aef/\u7ec4\u4ef6.tsx\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u53e6\u4e00\u5757\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u63a8\u7406\u6b63\u6587\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"/\u63a8\u7406\u6b63\u6587/",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/features/file-viewer/PreviewView.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"# \u5927\u6807\u9898\\n\\n- **podium** \u2014 \u670d\u52a1\u7aef\\n- `uv sync` \u5b89\u88c5\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"| \u5305 | \u6587\u4ef6 |\\n| --- | --- |\\n| conductor | src/routes/providers.ts |\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u5927\u6807\u9898\"",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/features/open-session/OpenSessionModal.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"\u4f1a\u8bdd 0 \u53f7\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u4f1a\u8bdd 1 \u53f7\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u4f1a\u8bdd\"", _RAW_REASON_PLACEHOLDER),
            (
                r"`\u4f1a\u8bdd ${index} \u53f7`",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/features/settings/templates/StepInspector.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"follow-up prompt for \u9a73\u56de\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u63d0\u53d6\u5f85\u529e\u6e05\u5355\u7684\u6bcf\u4e2a\u6761\u76ee\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6bcf\u6761\u53ea\u4fdd\u7559\u4e00\u53e5\u8bdd\u8bf4\u660e\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u5199\u4e0b\u9a73\u56de\u7406\u7531\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u8865\u5145\u610f\u89c1\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u901a\u8fc7\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u901a\u8fc7\u7406\u7531\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u9a73\u56de\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u9a73\u56de\u7406\u7531\"",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/features/settings/templates/TransitionPanel.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (r"\"\u901a\u8fc7\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u9700\u4fee\u6539\"",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/features/settings/templates/canvasComponents.test.tsx": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"remove \u9700\u4fee\u6539\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u6539\"", _RAW_REASON_PLACEHOLDER),
            (r"\"\u901a\u8fc7\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u9700\u4fee\u6539\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u9700\u590d\u6838\"",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/features/settings/templates/model.test.ts": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"review \u5f53\u524d\u5206\u652f\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"tags \u220b \u98ce\u9669 \u2227 verdict=\u901a\u8fc7\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"tags \u220b \u98ce\u9669\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"verdict in \u901a\u8fc7/\u9700\u4fee\u6539\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"verdict=\u901a\u8fc7\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u4e0d\u901a\u8fc7\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u4eba\u5de5\u786e\u8ba4\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u505a\u4e8b\"", _RAW_REASON_PLACEHOLDER),
            (r"\"\u5224\u65ad\"", _RAW_REASON_PLACEHOLDER),
            (r"\"\u5b89\u5168\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u5b8c\u6210\u5206\u652f\u63d0\u4ea4\u4e0e MR \u6d41\u7a0b\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u5ba1\u67e5\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u6267\u884c\u6700\u7ec8\u9a8c\u8bc1\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6309\u65b9\u6848\u5b9e\u65bd\u5f00\u53d1\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u6b8b\u7559\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u6c47\u603b\u8fdb\u5c55\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u786e\u8ba4\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u7b49\u4eba\u5de5\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u5199\u660e\u8bc9\u6c42\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u5b8c\u6210\u65b9\u6848\u8bbe\u8ba1\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u5ba1\u9605\u8be5\u65b9\u6848\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u786e\u8ba4\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u8865\u5145\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8bf7\u8865\u5145\u9a73\u56de\u610f\u89c1\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u8c03\u7528 API \u53d6\u8bc1\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u8f85\u52a9\"", _RAW_REASON_PLACEHOLDER),
            (r"\"\u901a\u8fc7\"", _RAW_REASON_PLACEHOLDER),
            (
                r"\"\u9700\u4eba\u5de5\u786e\u8ba4\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u9700\u4fee\u6539\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (r"\"\u98ce\u9669\"", _RAW_REASON_PLACEHOLDER),
            (r"\"\u9a73\u56de\"", _RAW_REASON_PLACEHOLDER),
        )
    ),
    "musical/frontend/src/lib/filePaths.test.ts": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"/Users/u/.agents/tmp/shots/\u622a\u56fe 1.png\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"/repo/docs/\u8ba1\u5212.md\"",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/lib/sessionTitle.test.ts": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"\u4fee\u590d\u767b\u5f55\u8d85\u65f6\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u65b0\u6807\u9898\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u65e7\u6807\u9898\u4e00\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u65e7\u6807\u9898\u4e8c\"",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/lib/ws/client.test.ts": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in (
            (
                r"\"\u4fee\u590d\u767b\u5f55\u8d85\u65f6\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u522b\u7684\u4f1a\u8bdd\"",
                _RAW_REASON_PLACEHOLDER,
            ),
            (
                r"\"\u6392\u961f\u9879\"",
                _RAW_REASON_PLACEHOLDER,
            ),
        )
    ),
    "musical/frontend/src/stores/draft.test.ts": tuple(
        AllowedText(_decode_escapes(value), reason)
        for value, reason in ((r"\"\u4f60\u597d\"", _RAW_REASON_PLACEHOLDER),)
    ),
}
# END PRESERVED FRONTEND TEST DATA

ALLOWED_NON_PYTHON_SOURCE_FRAGMENTS = {
    relative_path: tuple(
        AllowedText(item.value, _preserved_frontend_reason(relative_path, item.value))
        for item in entries
    )
    for relative_path, entries in _RAW_FRONTEND_SOURCE_FRAGMENTS.items()
}


def _tracked_paths(
    repository_root: Path = REPOSITORY_ROOT,
    candidate_revision: str = PUBLIC_CANDIDATE_REVISION,
) -> tuple[str, ...]:
    """Return paths from one committed public-candidate Git tree."""
    output = subprocess.check_output(
        ["git", "ls-tree", "-r", "--name-only", "-z", candidate_revision],
        cwd=repository_root,
    )
    return tuple(item.decode(errors="surrogateescape") for item in output.split(b"\0") if item)


def _source_text(
    relative_path: str,
    repository_root: Path = REPOSITORY_ROOT,
    candidate_revision: str = PUBLIC_CANDIDATE_REVISION,
) -> str | None:
    """Read UTF-8 text from one committed candidate tree, or return None for binary data."""
    content = subprocess.check_output(
        ["git", "show", f"{candidate_revision}:{relative_path}"],
        cwd=repository_root,
    )
    if b"\0" in content:
        return None
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _documentation_review_digest() -> str:
    """Hash every tracked Markdown path and its complete candidate content."""
    digest = hashlib.sha256()
    for relative_path in _tracked_paths():
        if not relative_path.lower().endswith(".md"):
            continue
        text = _source_text(relative_path)
        assert text is not None
        digest.update(relative_path.encode("utf-8"))
        digest.update(b"\0")
        digest.update(text.encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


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


def _blank_source_fragment(text: str, fragment: str) -> str:
    """Remove one allowed fragment while preserving line-number offsets."""
    replacement = "".join("\n" if character == "\n" else " " for character in fragment)
    return text.replace(fragment, replacement)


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

    for relative_path, entries in ALLOWED_NON_PYTHON_SOURCE_FRAGMENTS.items():
        assert relative_path and not Path(relative_path).is_absolute()
        for entry in entries:
            assert entry.value and _contains_cjk(entry.value)
            assert entry.reason.strip()


def test_allowed_text_entries_target_exact_candidate_files() -> None:
    """Exception paths must name committed files, not directories or path patterns."""
    candidate_paths = set(_tracked_paths())
    allowed_paths = (
        set(ALLOWED_PYTHON_TEXT)
        | set(ALLOWED_NON_PYTHON_ESCAPES)
        | set(ALLOWED_NON_PYTHON_SOURCE_FRAGMENTS)
    )

    assert allowed_paths <= candidate_paths
    assert all(not any(character in path for character in "*?[]") for path in allowed_paths)


def test_allowed_text_values_are_unique_within_each_path() -> None:
    """One path cannot register the same exact value more than once."""
    for relative_path, entries in ALLOWED_PYTHON_TEXT.items():
        values = [entry.value for entry in entries]
        assert len(values) == len(set(values)), relative_path

    for relative_path, entries in ALLOWED_NON_PYTHON_SOURCE_FRAGMENTS.items():
        values = [entry.value for entry in entries]
        assert len(values) == len(set(values)), relative_path


def test_frontend_preserved_data_has_a_specific_source_and_reason() -> None:
    """Every frontend value has one source-specific preservation reason."""
    assert set(ALLOWED_NON_PYTHON_SOURCE_FRAGMENTS) == set(_PRESERVED_FRONTEND_REASON_BY_PATH)

    registered_values: set[tuple[str, str]] = set()
    for entries in _RAW_FRONTEND_SOURCE_FRAGMENTS.values():
        assert all(entry.reason == _RAW_REASON_PLACEHOLDER for entry in entries)

    for relative_path, entries in ALLOWED_NON_PYTHON_SOURCE_FRAGMENTS.items():
        for entry in entries:
            assert relative_path.startswith("musical/frontend/src/")
            assert ".test." in Path(relative_path).name
            assert entry.reason == _preserved_frontend_reason(relative_path, entry.value)
            assert entry.reason != _RAW_REASON_PLACEHOLDER
            assert " or " not in entry.reason.lower()
            registered_values.add((relative_path, entry.value))

    assert set(_PRESERVED_FRONTEND_REASON_BY_VALUE) <= registered_values


def test_source_fragment_redaction_preserves_line_numbers() -> None:
    """Allowed source fragments must not change later failure line numbers."""
    fragment = _decode_escapes(r'"\u4f60\u597d') + '\nworld"'
    source = f"before\nconst value = {fragment};\nafter\n"

    redacted = _blank_source_fragment(source, fragment)

    assert redacted.count("\n") == source.count("\n")
    assert not _contains_cjk(redacted)
    assert redacted.splitlines()[-1] == "after"


def test_markdown_is_included_in_the_language_scan() -> None:
    """Repository documentation is subject to the same language policy."""
    assert _source_text("README.md") is not None


def test_latin_script_language_check_rejects_non_english_prose() -> None:
    """Latin-script documentation must not bypass the language policy."""
    examples = (
        "La documentacion del repositorio debe escribirse solamente en ingles para que cada "
        "cambio sea facil de revisar.",
        "La documentation du depot doit etre redigee uniquement en anglais afin que chaque "
        "modification reste facile a examiner.",
        "Die Dokumentation des Repository muss vollstandig in englischer Sprache verfasst "
        "werden und darf keine deutschen Anweisungen enthalten.",
    )

    assert all(_looks_like_non_english_latin_prose(example) for example in examples)
    assert not _looks_like_non_english_latin_prose(
        "Repository documentation must be written in formal English so every change remains "
        "clear and reviewable."
    )


def test_repository_documentation_uses_english_latin_prose() -> None:
    """Reject likely non-English prose that uses only Latin characters."""
    offenders: list[str] = []
    for relative_path in _tracked_paths():
        if not relative_path.lower().endswith(".md"):
            continue
        text = _source_text(relative_path)
        assert text is not None
        for fragment_index, fragment in enumerate(_markdown_prose_fragments(text), start=1):
            if _looks_like_non_english_latin_prose(fragment):
                offenders.append(f"{relative_path}: prose block {fragment_index}")

    assert not offenders, "Documentation must use English prose:\n" + "\n".join(offenders)


def test_documentation_matches_manual_english_review() -> None:
    """Any Markdown change must be covered by a complete manual English review."""
    manifest_text = _source_text(DOCUMENTATION_LANGUAGE_REVIEW)
    assert manifest_text is not None
    manifest = json.loads(manifest_text)

    assert manifest["statement"] == (
        "All tracked Markdown paths and their complete contents were manually reviewed for "
        "formal English."
    )
    assert manifest["reviewed_sha256"] == _documentation_review_digest()


def test_rewritten_documentation_has_no_joined_table_rows() -> None:
    """Translation must not join separate Markdown table rows."""
    allowed_empty_header = "| | Resume | Restart |"
    offenders: list[str] = []
    for relative_path in _tracked_paths():
        if not relative_path.lower().endswith(".md"):
            continue
        text = _source_text(relative_path)
        assert text is not None
        for line_number, line in enumerate(text.splitlines(), start=1):
            if re.search(r"\| \| (?=\S)", line) and line.strip() != allowed_empty_header:
                offenders.append(f"{relative_path}:{line_number}")

    assert not offenders, "Markdown table rows were joined:\n" + "\n".join(offenders)


def test_provider_catalog_documentation_preserves_configuration_values() -> None:
    """The provider reference must keep exact built-in identifiers and arguments."""
    text = _source_text("baton/docs/providers.md")
    assert text is not None
    expected_rows = (
        '| opencode | acp | `opencode` | `["acp"]` | auto | full |',
        '| traex | traex | `traex` | `["acp", "serve"]` | traex | full |',
        '| zcode | zcode | `zcode` | `["app-server", "--stdio"]` ',
        '| kimi | acp | `kimi` | `["acp"]` | auto | full |',
        '| cursor | cursor | `cursor-agent` | `["-p", "--trust", "-f", '
        '"--output-format", "stream-json", "--stream-partial-output"]` ',
        '| codex | codex | `codex` | `["app-server"]` | none | full |',
    )

    for expected_row in expected_rows:
        assert text.count(expected_row) == 1, expected_row


def test_reviewed_reference_tables_keep_complete_rows() -> None:
    """Reviewed tables must retain their headers and one row per technical value."""
    expected_by_path = {
        "baton/docs/metadata.md": (
            "| `zcode-rpc` | `metadata/zcode_rpc.py` | Main channel |",
            "| `zcode-fs` | `metadata/zcode_fs.py` | Supplementary channel |",
            "| `kimi-fs` | `metadata/kimi_fs.py` | Supplementary channel |",
            "| `cursor-fs` | `metadata/cursor_fs.py` | Supplementary channel | "
            '`"cursor-fs"` (skills discovered, in precedence order, from '
            "`~/.cursor/skills/`, `~/.claude/skills/`, `~/.codex/skills/`, "
            "`~/.grok/skills/`, `~/.agents/skills/`, and `~/.cursor/skills-cursor/`) |",
        ),
        "podium/docs/api.md": (
            "| 400 | `bad_request` | The request is missing a required parameter",
            "| 409 | `resume_unavailable` | The continuation chain exceeds its limit",
            "| Path | Type | Description |\n| --- | --- | --- |",
            "| `tokens.input` | integer | Non-cached input tokens in complete v2 usage records |",
        ),
        "designs/web/README.md": (
            "| `C-Logo_Conductor.png` | 400 × 400 | Main display logo |",
            "| `C-List_Editor.png` | 320 × 85 | List value editor |",
        ),
        "podium/docs/architecture.md": (
            "| Service manager | LaunchAgent | systemd user unit |",
            "| Service name | `org.example.conductor.podium` | `podium.service` |",
        ),
    }

    for relative_path, expected_fragments in expected_by_path.items():
        text = _source_text(relative_path)
        assert text is not None
        for expected_fragment in expected_fragments:
            assert expected_fragment in text, (
                relative_path,
                expected_fragment,
            )


def test_candidate_reader_ignores_index_and_worktree(tmp_path: Path) -> None:
    """The scan must read one commit even when the index and worktree differ."""
    repository = tmp_path / "candidate"
    repository.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repository, check=True)

    committed_path = repository / "message.txt"
    committed_path.write_text("English candidate\n", encoding="utf-8")
    subprocess.run(["git", "add", "message.txt"], cwd=repository, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Language Test",
            "-c",
            "user.email=language-test@example.org",
            "commit",
            "-qm",
            "Add candidate",
        ],
        cwd=repository,
        check=True,
    )

    cjk_text = _decode_escapes(r"\u4e2d\u6587") + "\n"
    committed_path.write_text(cjk_text, encoding="utf-8")
    (repository / "staged-only.txt").write_text(cjk_text, encoding="utf-8")
    subprocess.run(
        ["git", "add", "message.txt", "staged-only.txt"],
        cwd=repository,
        check=True,
    )

    assert _tracked_paths(repository) == ("message.txt",)
    assert _source_text("message.txt", repository) == "English candidate\n"


def _documentation_inventory_rows(section: str) -> dict[str, str]:
    """Return one documentation-inventory table as path-to-description rows."""
    matches = re.findall(r"^\| `([^`]+[.]md)` \| (.+) \|$", section, re.MULTILINE)
    rows = dict(matches)
    assert len(matches) == len(rows)
    return rows


def test_documentation_inventory_matches_baseline_and_current_tree() -> None:
    """The inventory must describe every baseline and later Markdown document."""
    output = subprocess.check_output(
        ["git", "ls-tree", "-r", "--name-only", DOCUMENTATION_BASELINE],
        cwd=REPOSITORY_ROOT,
        text=True,
    )
    baseline_documents = sorted(
        path for path in output.splitlines() if path.lower().endswith(".md")
    )
    current_documents = {path for path in _tracked_paths() if path.lower().endswith(".md")}
    inventory = _source_text(DOCUMENTATION_INVENTORY)
    assert inventory is not None
    baseline_section, additions_section = inventory.split(
        "## Documents added after the baseline", maxsplit=1
    )
    baseline_rows = _documentation_inventory_rows(baseline_section)
    addition_rows = _documentation_inventory_rows(additions_section)

    assert len(baseline_documents) == 64
    assert set(baseline_rows) == set(baseline_documents)
    assert set(addition_rows) == current_documents - set(baseline_documents)

    for relative_path in baseline_documents:
        treatment = baseline_rows[relative_path]
        if relative_path in current_documents:
            assert treatment == (f"Retained at `{relative_path}` and rewritten in formal English.")
        else:
            assert treatment.startswith("Removed from the current tree;")

    assert all(purpose.strip() for purpose in addition_rows.values())


def test_current_documentation_does_not_reference_removed_reports() -> None:
    """Current Markdown must not direct readers to removed baseline reports."""
    tracked_paths = set(_tracked_paths())
    current_documents = {path for path in tracked_paths if path.lower().endswith(".md")}
    inventory = _source_text(DOCUMENTATION_INVENTORY)
    assert inventory is not None
    baseline_section = inventory.split("## Documents added after the baseline", maxsplit=1)[0]
    baseline_rows = _documentation_inventory_rows(baseline_section)
    removed_documents = {
        path
        for path, treatment in baseline_rows.items()
        if treatment.startswith("Removed from the current tree;")
    }
    current_text: dict[str, str] = {}
    for path in current_documents - {DOCUMENTATION_INVENTORY}:
        text = _source_text(path)
        assert text is not None
        current_text[path] = text

    for removed_path in removed_documents:
        removed_parent = f"{Path(removed_path).parent.as_posix()}/"
        references = {removed_path}
        if removed_parent.count("/") > 1 and not any(
            path.startswith(removed_parent) for path in tracked_paths
        ):
            references.add(removed_parent)
        visual_suffix = removed_path.partition("visual/calibration/")[2]
        if visual_suffix:
            references.add(f"visual/calibration/{visual_suffix}")
            visual_parent = f"visual/calibration/{Path(visual_suffix).parent.as_posix()}"
            references.add(visual_parent)

        for current_path, text in current_text.items():
            for reference in references:
                assert reference not in text, f"{current_path}: {reference}"


def test_visual_calibration_documents_every_manifest_target_once() -> None:
    """Every visual target must retain one current calibration record."""
    manifest = _source_text(VISUAL_MANIFEST)
    calibration = _source_text(VISUAL_CALIBRATION)
    assert manifest is not None
    assert calibration is not None
    target_matches = list(re.finditer(r'\bname:\s*"([^"]+)"', manifest))
    target_names = [match.group(1) for match in target_matches]

    assert len(target_names) == len(set(target_names))
    for index, (target_name, target_match) in enumerate(
        zip(target_names, target_matches, strict=True)
    ):
        assert calibration.count(f"| `{target_name}` |") == 1, target_name
        block_end = (
            target_matches[index + 1].start() if index + 1 < len(target_matches) else len(manifest)
        )
        block = manifest[target_match.end() : block_end]
        limits_match = re.search(
            rf"^\| `{re.escape(target_name)}` \| (?P<limits>[^|]+) \|",
            calibration,
            re.MULTILINE,
        )
        assert limits_match is not None, target_name
        limits = limits_match.group("limits")

        for field, label in (("budget", "budget"), ("deviation", "deviation")):
            value_match = re.search(rf"\b{field}:\s*([0-9.]+)", block)
            if value_match is None:
                continue
            percentage = f"{float(value_match.group(1)) * 100:g}%"
            assert f"{label} {percentage}" in limits, target_name

        bbox_match = re.search(r"\bbboxTolerance:\s*([0-9]+)", block)
        bbox = bbox_match.group(1) if bbox_match is not None else "2"
        assert f"bbox {bbox} px" in limits, target_name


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
    used_source_fragment_allowances: set[tuple[str, str]] = set()

    for relative_path in _tracked_paths():
        if _contains_cjk(relative_path):
            offenders.append(f"{relative_path}: repository-owned filename")

        text = _source_text(relative_path)
        if text is None:
            continue

        text_for_scan = text
        for item in ALLOWED_NON_PYTHON_SOURCE_FRAGMENTS.get(relative_path, ()):
            if item.value in text_for_scan:
                used_source_fragment_allowances.add((relative_path, item.value))
                text_for_scan = _blank_source_fragment(text_for_scan, item.value)
        for item in ALLOWED_IOS_FIXTURE_FRAGMENTS.get(relative_path, ()):
            if item.value in text_for_scan:
                used_source_fragment_allowances.add((relative_path, item.value))
                text_for_scan = _blank_source_fragment(text_for_scan, item.value)

        for line_number, line in enumerate(text_for_scan.splitlines(), start=1):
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
        for offset, escape in _cjk_unicode_escapes(text_for_scan):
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
    expected_source_fragment_allowances = {
        (path, item.value)
        for path, items in ALLOWED_NON_PYTHON_SOURCE_FRAGMENTS.items()
        for item in items
    } | {
        (path, item.value)
        for path, items in ALLOWED_IOS_FIXTURE_FRAGMENTS.items()
        for item in items
    }
    stale_python_allowances = expected_python_allowances - used_python_allowances
    stale_escape_allowances = expected_escape_allowances - used_escape_allowances
    stale_source_fragment_allowances = (
        expected_source_fragment_allowances - used_source_fragment_allowances
    )

    assert not stale_python_allowances, "Remove unused Python CJK allowances: " + repr(
        sorted(stale_python_allowances)
    )
    assert not stale_escape_allowances, "Remove unused Unicode-escape allowances: " + repr(
        sorted(stale_escape_allowances)
    )
    assert not stale_source_fragment_allowances, (
        "Remove unused source-fragment allowances: "
        + repr(sorted(stale_source_fragment_allowances))
    )
    assert not offenders, (
        f"Public candidate source text contains {len(offenders)} unexplained CJK hits:\n"
        + "\n".join(offenders[:100])
    )
