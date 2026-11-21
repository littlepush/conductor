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
- Every field the SKILL paraphrases is checked inside the api.md section that
  owns its interface, not anywhere in the whole document. Removing or renaming
  a field in its interface fails even when the word still appears elsewhere.
- The authoritative environment-hint form recorded in §10.5 must equal the
  rendered hint, placeholder expansion included.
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
# Each field must appear inside its owning section; a word surviving elsewhere
# in the manual does not satisfy the check.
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
    "section_name,heading,fields", _FIELD_SECTIONS, ids=[entry[0] for entry in _FIELD_SECTIONS]
)
def test_skill_fields_are_documented_in_their_owning_section(
    section_name: str, heading: str, fields: list[str]
) -> None:
    """Every field the SKILL paraphrases must live in the section owning its interface.

    Scoped per section: if the interface drops or renames a field, the word
    appearing somewhere else in api.md does not satisfy this check.
    """
    section = _api_section(heading)
    missing = [field for field in fields if field not in section]
    assert not missing, (
        f"api.md section {heading!r} no longer documents {missing}; "
        "update api.md first, then sync-check the SKILL's fields and examples"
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
