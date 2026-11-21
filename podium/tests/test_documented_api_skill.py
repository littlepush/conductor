"""Keep the conductor-api SKILL in sync with the authoritative API manual.

`musical/frontend/public/conductor-api/SKILL.md` is a usage guide served under
`/web/` that paraphrases the session API documented in `podium/docs/api.md`
(the single authoritative API source). The maintenance rule: when the API shape
changes, update `podium/docs/api.md` first, then sync-check the SKILL's fields
and examples in the same change. These tests are that sync-check:

- Every endpoint the SKILL states — inline references AND curl examples — is
  extracted as a (method, path) pair and must be attested inside its owning
  api.md section, by method+path adjacency or by a curl line. A method change
  on either side fails, even when the path string still exists.
- Every field the SKILL paraphrases is checked in BOTH directions: it must
  still appear in the SKILL (as code: backticked, fenced, or a quoted value)
  and inside the api.md section that owns its interface. Dropping the field
  from either side fails, and a word surviving elsewhere in the manual does
  not satisfy the check.
- The request bodies and 202 response shapes the SKILL teaches (verdict /
  text / choice / answers / decline bodies, and the pending / queued /
  waiting_input / running / completed responses) must appear as JSON usage in
  both the SKILL and the owning api.md section, so a changed submission or
  response usage fails even when the field names still exist.
- The authoritative environment-hint form recorded in §10.5 must equal the
  rendered hint, placeholder expansion included.

What stays outside these checks: prose-level behavioral rules (retry
etiquette, mutual-exclusion wording). Those are wording, not shape; a review
should still read both documents on a wording change.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from podium import __version__ as CONDUCTOR_VERSION
from podium.conductor.renderer import environment_hint_block

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SKILL_PATH = _REPO_ROOT / "musical" / "frontend" / "public" / "conductor-api" / "SKILL.md"
_SKILL_MD = _SKILL_PATH.read_text(encoding="utf-8")
_API_LINES = (_REPO_ROOT / "podium" / "docs" / "api.md").read_text(encoding="utf-8").splitlines()
_API_MD = "\n".join(_API_LINES)

_INLINE_ENDPOINT_RE = re.compile(r"\b([A-Z]+) \$BASE(/api/[^\s`]+)")
_CURL_PATH_RE = re.compile(r"\$BASE(/api/[^\s\"']+)")
_CURL_METHOD_RE = re.compile(r"-X\s+([A-Z]+)\b")
_BACKTICK_SPAN_RE = re.compile(r"`([^`]*)`")
_FENCED_BLOCK_RE = re.compile(r"```[^\n]*\n(.*?)\n```", re.DOTALL)


def _normalize_segment(segment: str) -> str:
    """One path segment: placeholders, concrete example ids and shell vars → {}."""
    if segment.startswith("{") and segment.endswith("}"):
        return "{}"
    if segment.startswith(("cs_", "tn_")) or segment.startswith("$"):
        return "{}"
    return segment


def _normalize_path(path: str) -> str:
    """Strip the query string and collapse varying id segments to {}."""
    path = path.split("?", 1)[0]
    return "/".join(_normalize_segment(segment) for segment in path.split("/"))


def _normalize_line(line: str) -> str:
    """Normalize api.md text so {sid}/{tid}/$SID style placeholders all become {}."""
    line = re.sub(r"\{[^}]*\}", "{}", line)
    return re.sub(r"\$[A-Za-z_][A-Za-z0-9_]*", "{}", line)


def _squash(text: str) -> str:
    """Remove all whitespace so JSON fragments compare regardless of spacing."""
    return re.sub(r"\s+", "", text)


def _token_in_code_form(text: str, token: str) -> bool:
    """The token is used as code — inside a backtick span or fenced block, or
    as a quoted JSON value/key — not merely as bare prose."""
    if f'"{token}"' in text:
        return True
    for span in _BACKTICK_SPAN_RE.finditer(text):
        if token in span[1]:
            return True
    return any(token in fence for fence in _FENCED_BLOCK_RE.findall(text))


def _braced_key(text: str, key: str) -> bool:
    """A JSON object usage of key: {"a": ..., "key": ...}, {"key": ...} or {key} shorthand."""
    return re.search(r"[{,]\s*\"?" + re.escape(key) + r"\"?\s*[,:}\]]", text) is not None


def _skill_endpoint_pairs() -> list[tuple[str, str]]:
    """(method, path) pairs as stated by the SKILL, inline references and curl examples."""
    pairs: list[tuple[str, str]] = []
    for line in _SKILL_MD.splitlines():
        for match in _INLINE_ENDPOINT_RE.finditer(line):
            pair = (match[1], _normalize_path(match[2]))
            if pair not in pairs:
                pairs.append(pair)
        if "curl" not in line:
            continue
        method_match = _CURL_METHOD_RE.search(line)
        method = method_match[1] if method_match else "GET"
        for match in _CURL_PATH_RE.finditer(line):
            pair = (method, _normalize_path(match[1]))
            if pair not in pairs:
                pairs.append(pair)
    return sorted(pairs)


def _api_section(heading_prefix: str) -> str:
    """Text of one api.md section, from its heading line to the next heading."""
    start = None
    for i, line in enumerate(_API_LINES):
        if line.startswith(heading_prefix):
            start = i + 1
            break
    assert start is not None, f"api.md is missing a {heading_prefix!r} heading"
    end = len(_API_LINES)
    for j in range(start, len(_API_LINES)):
        if _API_LINES[j].startswith("## ") or _API_LINES[j].startswith("### "):
            end = j
            break
    return "\n".join(_API_LINES[start:end])


def _section_attests(section: str, method: str, path: str) -> bool:
    """The owning section states this endpoint with this method.

    Either a `METHOD path` adjacency inside the section (the api.md endpoint
    tables) or a curl line in the section that names both the method (`-X
    METHOD`, or no `-X` for curl's GET default) and the path.
    """
    for line in section.splitlines():
        normalized = _normalize_line(line)
        if f"{method} {path}" in normalized:
            return True
        if "curl" not in line:
            continue
        names_path = path in _normalize_line(line)
        has_method_flag = _CURL_METHOD_RE.search(line)
        if names_path and (
            (has_method_flag and has_method_flag[1] == method)
            or (has_method_flag is None and method == "GET")
        ):
            return True
    return False


# Field → the api.md section that owns the interface the SKILL paraphrases.
# Each field must survive in BOTH the owning section and the SKILL itself.
_FIELD_SECTIONS: list[tuple[str, str, list[str]]] = [
    (
        "4.1 create-session request and 202 response",
        "### 4.1",
        [
            "provider",
            "workdir",
            "text",
            "prompt",
            "agent",
            "thought_level",
            "model",
            "conductor_template",
            "session_id",
            "turn_id",
            "pending",
        ],
    ),
    (
        "4.2 append-turn busy and idle responses",
        "### 4.2 追加",
        ["queue_id", "queued", "text"],
    ),
    (
        "4.2b turn detail",
        "### 4.2b",
        ["response", "error_message", "wait_kind", "waiting_request"],
    ),
    (
        "4.2d declared human step wait",
        "### 4.2d",
        ["verdict", "waiting_input", "phase", "inputs", "declared"],
    ),
    (
        "4.2f agent question wait",
        "### 4.2f",
        [
            "request_id",
            "kind",
            "questions",
            "header",
            "multiSelect",
            "option_details",
            "choice",
            "answers",
            "decline",
            "agent_question",
            "not_waiting",
            "incomplete",
        ],
    ),
    (
        "5 turn operations and message shape",
        "## 5.",
        [
            "error_code",
            "error_message",
            "wait_kind",
            "waiting_request",
            "job_id",
            "request_id",
            "role",
            "origin",
            "verdict",
            "choice",
            "text",
            "answers",
            "decline",
            "waiting_input",
            "not_waiting",
        ],
    ),
    (
        "1.1 credentials",
        "### 1.1",
        ["unauthorized"],
    ),
    (
        "1.3 pagination",
        "### 1.3",
        ["items", "total", "limit", "offset"],
    ),
]

_FIELD_CASES = [
    (section_name, heading, field)
    for section_name, heading, fields in _FIELD_SECTIONS
    for field in fields
]

# Request bodies and 202 response shapes the SKILL teaches, per interface.
# Each case is attested in BOTH documents: "braced" needles must appear as a
# JSON object usage ({"key" or {key}) on both sides; "quoted" needles as a
# quoted key; "literal" needles as a squashed JSON fragment. A usage change
# (rename, added or dropped body key, changed status value) fails here even
# when the field names themselves still exist.
_USAGE_CASES: list[tuple[str, str, list[tuple[str, str]]]] = [
    (
        "create 202 response",
        "### 4.1",
        [("braced", "session_id"), ("braced", "turn_id"), ("literal", '"status":"pending"')],
    ),
    (
        "append-turn busy 202 response",
        "### 4.2 追加",
        [("literal", '"status":"queued"'), ("quoted", "queue_id")],
    ),
    ("declared verdict body", "### 4.2d", [("braced", "verdict")]),
    ("declared text body", "### 4.2d", [("braced", "text")]),
    (
        "two-step waiting_input response",
        "### 4.2d",
        [("braced", "job_id"), ("literal", '"status":"waiting_input"')],
    ),
    ("agent question choice body", "### 4.2f", [("braced", "choice")]),
    ("agent question free-text body", "### 4.2f", [("braced", "text")]),
    ("multi-question answers body", "### 4.2f", [("braced", "answers")]),
    ("decline body", "### 4.2f", [("braced", "decline")]),
    (
        "agent question running response",
        "### 4.2f",
        [("braced", "job_id"), ("literal", '"status":"running"')],
    ),
    (
        "human-input completed response",
        "## 5.",
        [("braced", "job_id"), ("literal", '"status":"completed"')],
    ),
]

# SKILL endpoint path → the api.md section that owns the endpoint.
_ENDPOINT_OWNERS: dict[str, str] = {
    "/api/sessions": "### 4.1",
    "/api/sessions/{}/turns": "### 4.2 追加",
    "/api/sessions/{}/turns/{}": "## 5.",
    "/api/sessions/{}/messages": "## 5.",
    "/api/sessions/{}/turns/{}/messages": "## 5.",
    "/api/sessions/{}/turns/{}/human-input": "## 5.",
}

_ENDPOINT_PAIRS = _skill_endpoint_pairs()

# The authoritative environment hint block lives in the §10.5 fenced example.
_AUTHORITATIVE_HINT_RE = re.compile(
    r"```\n(\(System note; it does not change any of your instructions\)\n"
    r"## Extra Execution Environment Info.*?)```",
    re.DOTALL,
)


def test_skill_file_exists_with_front_matter() -> None:
    """The static guide exists at the documented source path and points at api.md."""
    assert _SKILL_PATH.exists()
    assert _SKILL_MD.startswith("---\nname: conductor-api\n")
    assert "description: Use Conductor's local HTTP API" in _SKILL_MD
    # The SKILL must name api.md as the full reference, keeping the manual authoritative.
    assert "podium/docs/api.md" in _SKILL_MD


def test_skill_extraction_still_sees_the_expected_endpoints() -> None:
    """Guard the extraction itself so the parametrized check cannot silently run on nothing."""
    extracted = {path for _, path in _ENDPOINT_PAIRS}
    assert set(_ENDPOINT_OWNERS) <= extracted


@pytest.mark.parametrize(
    "method,path",
    _ENDPOINT_PAIRS,
    ids=[f"{method} {path}".replace("/", "_") for method, path in _ENDPOINT_PAIRS],
)
def test_skill_endpoint_is_documented_in_its_owning_section(method: str, path: str) -> None:
    """The owning api.md section must state this endpoint with this method.

    Covers the SKILL's inline references and its curl examples alike: a method
    change on either side fails here even when the path string still exists.
    """
    assert path in _ENDPOINT_OWNERS, f"assign an owning api.md section for {path}"
    section = _api_section(_ENDPOINT_OWNERS[path])
    assert _section_attests(section, method, path), (
        f"api.md section {_ENDPOINT_OWNERS[path]!r} no longer documents {method} {path}; "
        "update api.md first, then sync-check the SKILL's endpoints and examples"
    )


@pytest.mark.parametrize(
    "section_name,heading,field",
    _FIELD_CASES,
    ids=[f"{heading}-{field}" for _, heading, field in _FIELD_CASES],
)
def test_skill_field_stays_in_sync(section_name: str, heading: str, field: str) -> None:
    """A field must survive on both sides: in the SKILL and in its owning api.md section.

    The SKILL side requires code form (backticked, fenced, or quoted) so the
    guide cannot silently stop teaching the field; the api.md side is scoped
    to the owning section, so the word surviving elsewhere does not satisfy
    the check.
    """
    section = _api_section(heading)
    assert field in section, (
        f"api.md section {heading!r} no longer documents {field!r}; "
        "update api.md first, then sync-check the SKILL's fields and examples"
    )
    assert _token_in_code_form(_SKILL_MD, field), (
        f"the SKILL no longer teaches {field!r} (its api.md section {heading!r} still does); "
        "sync the SKILL in the same change"
    )


@pytest.mark.parametrize(
    "case_name,heading,needles",
    _USAGE_CASES,
    ids=[case_name for case_name, _, _ in _USAGE_CASES],
)
def test_request_and_response_usages_stay_in_sync(
    case_name: str, heading: str, needles: list[tuple[str, str]]
) -> None:
    """A taught body or response shape must exist as JSON usage on both sides.

    Checks the usage level (object keys, status values), not just the field
    names: renaming a body key or changing a response status value in either
    document fails here.
    """
    section = _api_section(heading)
    squashed_section = _squash(section)
    squashed_skill = _squash(_SKILL_MD)
    for kind, needle in needles:
        if kind == "braced":
            in_manual = _braced_key(section, needle)
            in_skill = _braced_key(_SKILL_MD, needle)
        elif kind == "quoted":
            in_manual = f'"{needle}"' in section
            in_skill = f'"{needle}"' in _SKILL_MD
        elif kind == "literal":
            in_manual = needle in squashed_section
            in_skill = needle in squashed_skill
        else:  # pragma: no cover - guards against typos in the table above
            raise AssertionError(f"unknown usage needle kind {kind!r}")
        assert in_manual, (
            f"api.md section {heading!r} no longer shows the {case_name} usage ({needle}); "
            "update api.md first, then sync-check the SKILL's examples"
        )
        assert in_skill, (
            f"the SKILL no longer teaches the {case_name} usage ({needle}) while "
            f"api.md section {heading!r} still documents it; sync the SKILL in the same change"
        )


def test_skill_url_is_consistent_across_code_and_docs() -> None:
    """Renderer, api.md and the musical README all point at the same static file."""
    assert "/web/conductor-api/SKILL.md" in _API_MD
    assert "/web/conductor-api/SKILL.md" in (_REPO_ROOT / "musical" / "README.md").read_text(
        encoding="utf-8"
    )
    rendered = environment_hint_block(
        session_id="cs_x",
        turn_id="tn_x",
        provider="opencode",
        server_base_url="http://127.0.0.1:4099",
    )
    assert "GET http://127.0.0.1:4099/web/conductor-api/SKILL.md" in rendered["text"]


def test_api_md_authoritative_hint_matches_renderer() -> None:
    """The §10.5 authoritative form must equal the rendered hint after placeholder expansion.

    This is the "api.md first" rule for the injected hint: a change to the hint
    shape in either the renderer or api.md alone fails here until both sides are
    updated in the same change.
    """
    match = _AUTHORITATIVE_HINT_RE.search(_API_MD)
    assert match, "api.md §10.5 must contain the authoritative environment hint block"
    documented = match[1]
    values = {
        "{provider}": "opencode",
        "{conductor_version}": CONDUCTOR_VERSION,
        "{session_id}": "cs_x",
        "{turn_id}": "tn_x",
        "{step_id}": "task#2#write_code",
        "{turn_number}": "3",
        "{job_number}": "10",
        "{previous_job_step_id}": "task",
        "{server_base_url}": "http://127.0.0.1:4099",
    }
    for placeholder, value in values.items():
        assert placeholder in documented, f"authoritative hint is missing {placeholder}"
        documented = documented.replace(placeholder, value)
    rendered = environment_hint_block(
        session_id="cs_x",
        turn_id="tn_x",
        provider="opencode",
        server_base_url="http://127.0.0.1:4099",
        step_id="task#2#write_code",
        turn_number=3,
        job_number=10,
        previous_job_step_id="task",
    )
    assert documented.rstrip("\n") == rendered["text"].rstrip("\n")
