"""Keep the conductor SKILL guides in sync with the authoritative manuals.

`musical/frontend/public/conductor-api/SKILL.md` (sessions) and
`musical/frontend/public/conductor-template/SKILL.md` (templates) are usage
guides served under `/web/` that paraphrase `podium/docs/api.md` (the single
authoritative API source) and, for template protocol rules,
`podium/docs/templates.md` (the field and validation authority). The
maintenance rule: when the API shape or the template protocol changes, update
the authoritative docs first, then sync-check the SKILLs' fields and examples
in the same change. These tests are that sync-check:

- Both guides exist at their documented source paths with pinned front matter.
- Every endpoint either SKILL states — inline references AND curl examples —
  is extracted as a (method, path) pair and must be attested inside its owning
  api.md section, by method+path adjacency or by a curl line. A method change
  on either side fails, even when the path string still exists.
- Every field a SKILL paraphrases is checked in BOTH directions: it must
  still appear in the SKILL (as code: backticked, fenced, or a quoted value)
  and inside the api.md section that owns its interface. Dropping the field
  from either side fails, and a word surviving elsewhere in the manual does
  not satisfy the check.
- The request bodies and 202 response shapes the session SKILL teaches must
  exist as JSON objects in BOTH documents with the pinned key sets and pinned
  values: the create-session request body (provider / workdir / text), the
  verdict / text / choice / answers / decline submission bodies, and the
  pending / queued / waiting_input / running / completed responses. Keys and
  value literals must co-occur within one extracted object, so dropping a key
  from the target example while it survives in other examples fails, and a
  value change such as decline: false fails.
- On the SKILL side each object must come from the section owning its
  operation, so a same-shaped object from another operation (for example the
  template human step's {"text": ...}) cannot satisfy the agent question's
  free-text example. The multi-question answers example is checked down to
  its per-question inner objects, so a renamed inner key fails even when the
  outer {"answers": ...} survives.
- The template skill's save workflow is pinned the same way: the wrapper
  request object (request_id / original_name / original / body / canvas), the
  create shape (null originals, 201) versus the update shape (verbatim
  snapshot, 200), the save response fields scoped to the response contract on
  both sides (the skill's "Read the save response" section, api.md §11.1's
  201/200 bullet plus the committed/current replay sentence), each (status,
  code) pair matched adjacently on one line of both documents (a code moved to
  another status fails even when a correct pair survives on the same line),
  and the legacy endpoints stated only as removed (410) with the status on
  the same line. Deletion stays out of scope for the template skill, so it
  must not teach the delete endpoint.
- The template skill's ```json example bodies must pass podium's real write
  validator (`validate_template`) — the tests never re-implement template
  validation rules.
- The protocol facts the template skill paraphrases from
  `podium/docs/templates.md` (template-level fields, agent step fields,
  routing rule fields) are checked against the owning templates.md section
  on both sides, so a rule change in the spec fails until the skill is
  synced in the same change.
- The rule statements themselves are pinned too: each paraphrased rule must
  appear as ONE line carrying its key tokens on both sides (the templates.md
  table row and the skill's "Minimal template body" row), and the
  providers/provider mutual-exclusion statement is pinned verbatim on both
  sides. Changing a rule while keeping the field names breaks the check on
  the changed side instead of passing silently.
- Both authoritative docs must keep stating the maintenance rule in full:
  update api.md / templates.md first, then sync-check the two SKILLs and
  this test file in the same change. The pinned fragments carry that duty
  text, so deleting or rewording it fails even when the test file name
  survives elsewhere.
- The task skill references the template skill on demand; the injected
  environment hint must keep naming ONLY the task skill URL.
- The authoritative environment-hint form recorded in §10.5 must equal the
  rendered hint, placeholder expansion included.

What stays outside these checks: pure prose rewording that keeps each pinned
rule's tokens together on its line, and behavioral etiquette (retry
politeness). A review should still read the documents on a wording change.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from podium import __version__ as CONDUCTOR_VERSION
from podium.conductor.renderer import environment_hint_block
from podium.conductor.templates import validate_template

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SKILL_PATH = _REPO_ROOT / "musical" / "frontend" / "public" / "conductor-api" / "SKILL.md"
_SKILL_MD = _SKILL_PATH.read_text(encoding="utf-8")
_SKILL_LINES = _SKILL_MD.splitlines()
_TEMPLATE_SKILL_PATH = (
    _REPO_ROOT / "musical" / "frontend" / "public" / "conductor-template" / "SKILL.md"
)
_TEMPLATE_SKILL_MD = _TEMPLATE_SKILL_PATH.read_text(encoding="utf-8")
_TEMPLATE_SKILL_LINES = _TEMPLATE_SKILL_MD.splitlines()
_API_LINES = (_REPO_ROOT / "podium" / "docs" / "api.md").read_text(encoding="utf-8").splitlines()
_API_MD = "\n".join(_API_LINES)
_TEMPLATES_LINES = (
    (_REPO_ROOT / "podium" / "docs" / "templates.md").read_text(encoding="utf-8").splitlines()
)
_TEMPLATES_MD = "\n".join(_TEMPLATES_LINES)

_TASK_SKILL_URL = "/web/conductor-api/SKILL.md"
_TEMPLATE_SKILL_URL = "/web/conductor-template/SKILL.md"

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
    if segment == "example-plan":
        # The template skill's pinned example template name in its curl walkthrough.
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


def _skip_string(text: str, start: int) -> int:
    """Index just past the double-quoted string literal opening at start; -1 if unterminated."""
    end = text.find('"', start + 1)
    return -1 if end == -1 else end + 1


def _code_objects(text: str) -> list[str]:
    """Balanced {...} spans found in code contexts (backtick spans and fences).

    Scanning only code contexts keeps prose braces out; string literals are
    quote-aware, so braces inside values neither split nor join objects.
    """
    chunks: list[str] = [span[1] for span in _BACKTICK_SPAN_RE.finditer(text)]
    chunks.extend(_FENCED_BLOCK_RE.findall(text))
    snippets: list[str] = []
    for chunk in chunks:
        i = 0
        n = len(chunk)
        while i < n:
            if chunk[i] != "{":
                i += 1
                continue
            depth = 0
            j = i
            closed = -1
            while j < n:
                c = chunk[j]
                if c == '"':
                    k = _skip_string(chunk, j)
                    if k == -1:
                        break
                    j = k
                    continue
                if c == "{":
                    depth += 1
                elif c == "}":
                    depth -= 1
                    if depth == 0:
                        closed = j
                        break
                j += 1
            if closed != -1:
                snippets.append(chunk[i : closed + 1])
                i = closed + 1
            else:
                i += 1
    return snippets


def _object_keys(snippet: str) -> frozenset[str] | None:
    """Top-level key names of one JSON-ish object snippet.

    Tolerates quoted and unquoted keys, shorthand key lists ({"choice",
    "text"?}, {verdict}), placeholder values ("cs_...", …, true) and nested
    arrays/objects; values are never mistaken for keys.
    """
    keys: list[str] = []
    depth = 0
    expect_value = False
    i = 0
    n = len(snippet)
    while i < n:
        ch = snippet[i]
        if ch == '"':
            end = snippet.find('"', i + 1)
            if end == -1:
                break
            if depth == 1 and not expect_value:
                key = snippet[i + 1 : end]
                rest = re.match(r"\s*\??\s*", snippet[end + 1 :])
                j = end + 1 + rest.end()
                nxt = snippet[j] if j < n else "}"
                if nxt in ":,}" and re.fullmatch(r"[A-Za-z_]\w*", key):
                    keys.append(key)
                    if nxt == ":":
                        expect_value = True
                    i = j + 1 if nxt in ":," else j
                    continue
            skipped = _skip_string(snippet, i)
            if skipped == -1:
                break
            i = skipped
            continue
        if ch in "{[":
            depth += 1
            i += 1
            continue
        if ch in "}]":
            depth -= 1
            if depth == 0:
                break
            i += 1
            continue
        if depth == 1 and expect_value:
            if ch == ",":
                expect_value = False
            i += 1
            continue
        if depth == 1:
            m = re.match(r"([A-Za-z_]\w*)\s*\??\s*(?=[: ,}])", snippet[i:])
            if m:
                keys.append(m[1])
                i += m.end()
                # Swallow an unquoted value after a colon (e.g. name: enum 条目名).
                if i < n and snippet[i] == ":":
                    expect_value = True
                    i += 1
                continue
        i += 1
    return frozenset(keys) if keys else None


def _normalized_text(text: str) -> str:
    """Flatten doc text for substring checks: placeholders become {} and whitespace collapses."""
    return re.sub(r"\s+", " ", _normalize_line(text))


def _skill_endpoint_pairs(skill_md: str) -> list[tuple[str, str]]:
    """(method, path) pairs as stated by one SKILL, inline references and curl examples."""
    pairs: list[tuple[str, str]] = []
    for line in skill_md.splitlines():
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


def _md_section(lines: list[str], heading_prefix: str, doc_name: str) -> str:
    """Text of one doc section, from its heading line to the next heading."""
    start = None
    for i, line in enumerate(lines):
        if line.startswith(heading_prefix):
            start = i + 1
            break
    assert start is not None, f"{doc_name} is missing a {heading_prefix!r} heading"
    end = len(lines)
    for j in range(start, len(lines)):
        if lines[j].startswith("## ") or lines[j].startswith("### "):
            end = j
            break
    return "\n".join(lines[start:end])


def _api_section(heading_prefix: str) -> str:
    """Text of one api.md section, from its heading line to the next heading."""
    return _md_section(_API_LINES, heading_prefix, "api.md")


def _templates_md_section(heading_prefix: str) -> str:
    """Text of one templates.md section, from its heading line to the next heading."""
    return _md_section(_TEMPLATES_LINES, heading_prefix, "templates.md")


def _skill_section(lines: list[str], heading_prefix: str) -> str:
    """Text of one SKILL operation section, from its heading to the next heading."""
    start = None
    for i, line in enumerate(lines):
        if line.startswith(heading_prefix):
            start = i + 1
            break
    assert start is not None, f"the SKILL is missing a {heading_prefix!r} heading"
    end = len(lines)
    for j in range(start, len(lines)):
        if lines[j].startswith("## "):
            end = j
            break
    return "\n".join(lines[start:end])


def _array_element_objects(snippet: str, key: str) -> list[str]:
    """Object elements of the array value of key inside one object snippet."""
    m = re.search(r'"' + re.escape(key) + r'"\s*:\s*\[', snippet)
    if not m:
        return []
    start = m.end() - 1  # position of the opening bracket
    depth = 0
    i = start
    n = len(snippet)
    end = -1
    while i < n:
        ch = snippet[i]
        if ch == '"':
            k = _skip_string(snippet, i)
            if k == -1:
                break
            i = k
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                end = i
                break
        i += 1
    if end == -1:
        return []
    array_text = snippet[start + 1 : end]
    elements: list[str] = []
    i = 0
    n = len(array_text)
    while i < n:
        if array_text[i] != "{":
            i += 1
            continue
        depth = 0
        j = i
        elem_end = -1
        while j < n:
            c = array_text[j]
            if c == '"':
                k = _skip_string(array_text, j)
                if k == -1:
                    break
                j = k
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    elem_end = j
                    break
            j += 1
        if elem_end == -1:
            break
        elements.append(array_text[i : elem_end + 1])
        i = elem_end + 1
    return elements


def _section_attests(section: str, method: str, path: str) -> bool:
    """The owning section states this endpoint with this method.

    Either a `METHOD path` adjacency inside the section (the api.md endpoint
    tables, whitespace tolerated) or a curl line in the section that names both
    the method (`-X METHOD`, or no `-X` for curl's GET default) and the path.
    """
    for line in section.splitlines():
        normalized = _normalized_text(line)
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

# Request bodies and 202 response shapes the SKILL teaches, per operation.
# Each case is attested in BOTH documents by an actual JSON object taken from
# the owning section (api.md interface section, SKILL operation section): one
# extracted object whose top-level key set is in the allowed sets AND whose
# content carries the required squashed fragment (status literals, true).
# Keys and values must co-occur within the same object, so a key surviving in
# other examples or other operations does not satisfy the check, and
# {"decline": false} fails the decline case. Cases with inner_objects pin the
# per-question shapes inside an array value (the multi-question answers).
_OBJECT_CASES: list[
    tuple[str, str, str, list[frozenset[str]], str | None, tuple[str, list[frozenset[str]]] | None]
] = [
    (
        "create request body",
        "### 4.1",
        "## Create a session",
        [frozenset({"provider", "workdir", "text"})],
        None,
        None,
    ),
    (
        "create 202 response",
        "### 4.1",
        "## Create a session",
        [frozenset({"session_id", "turn_id", "status"})],
        '"status":"pending"',
        None,
    ),
    (
        "append-turn idle 202 response",
        "### 4.2 追加",
        "## Append input",
        [frozenset({"turn_id", "status"})],
        '"status":"pending"',
        None,
    ),
    (
        "append-turn busy 202 response",
        "### 4.2 追加",
        "## Append input",
        [frozenset({"status", "queue_id"})],
        '"status":"queued"',
        None,
    ),
    (
        "declared verdict body",
        "### 4.2d",
        "## Answer a template human step",
        [frozenset({"verdict"})],
        None,
        None,
    ),
    (
        "declared free-text body",
        "### 4.2d",
        "## Answer a template human step",
        [frozenset({"text"})],
        None,
        None,
    ),
    (
        "two-step waiting_input response",
        "### 4.2d",
        "## Answer a template human step",
        [frozenset({"job_id", "status"})],
        '"status":"waiting_input"',
        None,
    ),
    (
        "agent question choice body",
        "### 4.2f",
        "## Answer an agent question",
        [frozenset({"choice"}), frozenset({"choice", "text"})],
        None,
        None,
    ),
    (
        "agent question free-text body",
        "### 4.2f",
        "## Answer an agent question",
        [frozenset({"text"})],
        None,
        None,
    ),
    (
        "multi-question answers body",
        "## 5.",
        "## Answer an agent question",
        [frozenset({"answers"})],
        None,
        ("answers", [frozenset({"choice", "text"}), frozenset({"text"})]),
    ),
    (
        "decline body",
        "### 4.2f",
        "## Answer an agent question",
        [frozenset({"decline"})],
        '"decline":true',
        None,
    ),
    (
        "agent question running response",
        "### 4.2f",
        "## Answer an agent question",
        [frozenset({"job_id", "status"})],
        '"status":"running"',
        None,
    ),
    (
        "human-input completed response",
        "## 5.",
        "## Answer a template human step",
        [frozenset({"job_id", "status"})],
        '"status":"completed"',
        None,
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

_ENDPOINT_PAIRS = _skill_endpoint_pairs(_SKILL_MD)

# The template skill's endpoints → the api.md §11 section that owns each one.
_TEMPLATE_ENDPOINT_OWNERS: dict[str, str] = {
    "/api/templates": "### 11.2",
    "/api/templates/{}": "### 11.3",
    "/api/templates/save": "### 11.1",
    "/api/templates/validate": "### 11.4",
}

_TEMPLATE_ENDPOINT_PAIRS = _skill_endpoint_pairs(_TEMPLATE_SKILL_MD)

# Legacy write endpoints: both documents may only state them as removed (410).
_REMOVED_TEMPLATE_ENDPOINTS: list[tuple[str, str]] = [
    ("POST", "/api/templates"),
    ("PUT", "/api/templates/{}"),
    ("DELETE", "/api/templates/{}"),
    ("PUT", "/api/templates/{}/canvas"),
]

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
    "case_name,api_heading,skill_heading,allowed_key_sets,required_fragment,inner_objects",
    _OBJECT_CASES,
    ids=[case_name for case_name, *_ in _OBJECT_CASES],
)
def test_request_and_response_examples_stay_in_sync(
    case_name: str,
    api_heading: str,
    skill_heading: str,
    allowed_key_sets: list[frozenset[str]],
    required_fragment: str | None,
    inner_objects: tuple[str, list[frozenset[str]]] | None,
) -> None:
    """A taught body or response example must exist as one JSON object on both sides.

    The example is matched at object level inside the section owning the
    operation: one extracted object must carry the pinned key set and the
    pinned value fragment together. A key dropped from the target example but
    surviving in other examples or other operations fails, and a value change
    such as decline: false fails the literal check. Cases with inner_objects
    also require every per-question object inside the pinned array value to
    carry one of the documented inner key sets.
    """

    def finds_case(text: str) -> str | None:
        for snippet in _code_objects(text):
            keys = _object_keys(snippet)
            if keys is None or keys not in allowed_key_sets:
                continue
            if required_fragment is not None and not re.search(required_fragment, _squash(snippet)):
                continue
            if inner_objects is not None:
                array_key, inner_allowed = inner_objects
                elements = _array_element_objects(snippet, array_key)
                if not elements:
                    continue
                inner_keys = [_object_keys(element) for element in elements]
                if any(k is None or k not in inner_allowed for k in inner_keys):
                    continue
            return snippet
        return None

    api_section = _api_section(api_heading)
    skill_section = _skill_section(_SKILL_LINES, skill_heading)
    assert finds_case(api_section), (
        f"api.md section {api_heading!r} no longer shows the {case_name} example; "
        "update api.md first, then sync-check the SKILL's examples"
    )
    assert finds_case(skill_section), (
        f"the SKILL section {skill_heading!r} no longer teaches the {case_name} example "
        f"while api.md section {api_heading!r} still documents it; "
        "sync the SKILL in the same change"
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


# ---- the template skill (conductor-template/SKILL.md), checked against api.md §11 ----

# Fields the template skill paraphrases → the api.md section owning each field.
# Both sides must carry the field in code form (backticked, fenced, or quoted),
# so dropping it from either the manual section or the guide fails. Request
# wrapper fields are listed here (they appear across several skill sections);
# save-response fields have their own section-scoped check further below, and
# error codes have the (status, code) pair check.
_TEMPLATE_FIELD_SECTIONS: list[tuple[str, str, list[str]]] = [
    (
        "11.1 atomic save",
        "### 11.1",
        [
            "request_id",
            "original_name",
            "original",
            "body",
            "canvas",
        ],
    ),
    (
        "11.2 template list",
        "### 11.2",
        ["items", "total", "limit", "offset"],
    ),
    (
        "11.4 validate",
        "### 11.4",
        [
            "errors",
            "severity",
            "code",
            "message",
            "path",
            "step_id",
            "field",
            "rule_index",
        ],
    ),
]

_TEMPLATE_FIELD_CASES = [
    (section_name, heading, field)
    for section_name, heading, fields in _TEMPLATE_FIELD_SECTIONS
    for field in fields
]

# The save-response fields the template skill documents in "Read the save
# response". Checked in code form against api.md §11.1 (which owns the save
# response) and scoped on the SKILL side to that one section: dropping a field
# from the response documentation fails even when the word survives in the
# request tables or other sections.
_TEMPLATE_SAVE_RESPONSE_FIELDS: list[str] = [
    "name",
    "body",
    "canvas",
    "created_at",
    "updated_at",
    "affected_parents",
    "warnings",
    "issues",
    "replayed",
    "committed",
    "current",
]

# (status, code) pairs the template skill teaches, each with the api.md section
# owning the pair and the skill section that states it. Each pair must appear
# ADJACENTLY (the status directly followed by the code, separators limited to
# whitespace, backticks, and table pipes) on one line on both sides, so moving
# a code to another status — on either document — fails, even when a correct
# pair survives on the same line.
_TEMPLATE_STATUS_CODE_CASES: list[tuple[str, str, str, str]] = [
    ("400", "template_invalid", "### 11.1", "## Save errors"),
    ("400", "canvas_invalid", "### 11.1", "## Save errors"),
    ("404", "template_not_found", "### 11.1", "## Save errors"),
    ("409", "template_changed", "### 11.1", "## Save errors"),
    ("409", "template_exists", "### 11.1", "## Save errors"),
    ("409", "request_id_conflict", "### 11.1", "## Save errors"),
    ("404", "not_found", "### 11.3", "## Find existing templates"),
    ("400", "bad_request", "### 11.4", "## Validate before saving"),
    ("401", "unauthorized", "### 1.2", "## Save errors"),
]

# Objects the template skill teaches, per operation: attested in BOTH documents
# by one extracted JSON object from the owning section (api.md §11 section,
# template skill operation section) whose top-level key set is pinned. The save
# wrapper must keep all five keys together, so a wrapper field dropped from
# either side fails.
_TEMPLATE_OBJECT_CASES: list[tuple[str, str, str, list[frozenset[str]]]] = [
    (
        "template list response",
        "### 11.2",
        "## Find existing templates",
        [frozenset({"items", "total"})],
    ),
    (
        "validate response",
        "### 11.4",
        "## End-to-end example",
        [frozenset({"errors", "warnings", "issues"})],
    ),
    (
        "save wrapper request",
        "### 11.1",
        "## End-to-end example",
        [frozenset({"request_id", "original_name", "original", "body", "canvas"})],
    ),
]

# Protocol facts the template skill paraphrases → the templates.md section
# owning each fact (templates.md is the field and validation authority, and
# api.md §11 defers to it for the protocol). Each token must survive in code
# form on BOTH sides, so a rule change in templates.md fails until the skill
# is synced in the same change, and dropping the paraphrase from the skill
# fails while the manual still documents the fact.
_TEMPLATE_PROTOCOL_SECTIONS: list[tuple[str, str, list[str]]] = [
    (
        "2.1 template-level fields",
        "### 2.1",
        ["__", "final_response", '{"artifact": "<key>"}', "timeout_seconds"],
    ),
    (
        "2.2 step fields",
        "### 2.2",
        [
            "type",
            "provider",
            "providers",
            "thought_level",
            "config",
            "extra_inputs",
            "routing",
            "step_response",
        ],
    ),
    (
        "4.1 routing rule fields",
        "### 4.1",
        ["when", "to", "end"],
    ),
]

_TEMPLATE_PROTOCOL_CASES = [
    (section_name, heading, token)
    for section_name, heading, tokens in _TEMPLATE_PROTOCOL_SECTIONS
    for token in tokens
]

# Rule statements the template skill paraphrases, pinned as token sets that
# must co-occur on ONE line on each side: the templates.md table row in the
# owning section, and the corresponding row in the skill's "Minimal template
# body" section. Field-name existence alone does not satisfy these checks —
# changing a rule while keeping the field names breaks the co-occurrence on
# the changed side, so the change cannot land without syncing the other side
# and this test in the same change. Token lists differ where the two docs
# state the rule in different languages.
_TEMPLATE_RULE_LINE_CASES: list[tuple[str, str, list[str], list[str]]] = [
    (
        "reserved name prefix",
        "### 2.1",
        ["`name`", "`__`"],
        ["`name`", "`__`"],
    ),
    (
        "entry names a declared step",
        "### 2.1",
        ["`entry`", "`steps`"],
        ["`entry`", "`steps`"],
    ),
    (
        "final_response takes an artifact",
        "### 2.1",
        ["`final_response`", '{"artifact"'],
        ["`final_response`", '{"artifact"'],
    ),
    (
        "providers exclude the single-candidate overrides",
        "### 2.2",
        ["`provider`", "`providers`", "`agent`", "`model`", "`thought_level`"],
        ["`provider`", "`providers`", "`agent`", "`model`", "`thought_level`"],
    ),
    (
        "config is required and non-empty",
        "### 2.2",
        ["`config`", "必填", "非空"],
        ["`config`", "Required", "non-empty"],
    ),
    (
        "a step without routing is a final step",
        "### 2.2",
        ["`routing`", "终态步骤"],
        ["`routing`", "final step"],
    ),
    (
        '"end" finishes the run and is reserved',
        "### 4.1",
        ["`to`", '"end"'],
        ['"to"', '"end"', "reserved"],
    ),
]


def test_template_skill_file_exists_with_front_matter() -> None:
    """The template guide exists at the documented source path with its pinned identity."""
    assert _TEMPLATE_SKILL_PATH.exists()
    assert _TEMPLATE_SKILL_MD.startswith("---\nname: conductor-template\n")
    assert (
        "description: Use Conductor's local HTTP API to find, create, and update "
        "orchestration templates." in _TEMPLATE_SKILL_MD
    )
    # The SKILL must name the authoritative manuals, keeping api.md/templates.md authoritative.
    assert "podium/docs/api.md" in _TEMPLATE_SKILL_MD
    assert "podium/docs/templates.md" in _TEMPLATE_SKILL_MD


def test_skill_urls_cross_reference_consistently() -> None:
    """Source locations, served URLs, both SKILLs, api.md, README and the renderer agree.

    The injected environment hint names only the task skill; the template skill
    is reached through the task skill's on-demand reference, so the hint must
    not name the template URL directly.
    """
    assert _SKILL_PATH.parent.name == "conductor-api"
    assert _TEMPLATE_SKILL_PATH.parent.name == "conductor-template"
    readme = (_REPO_ROOT / "musical" / "README.md").read_text(encoding="utf-8")
    for url in (_TASK_SKILL_URL, _TEMPLATE_SKILL_URL):
        assert url in _API_MD, f"api.md no longer documents the served URL {url}"
        assert url in readme, f"musical/README.md no longer lists the served URL {url}"
    # The task skill progressively references the template skill ($BASE form);
    # the template skill points back at the session guide for the session flow.
    assert _token_in_code_form(_SKILL_MD, f"$BASE{_TEMPLATE_SKILL_URL}"), (
        "the task skill must keep its on-demand reference to the template skill"
    )
    assert _token_in_code_form(_TEMPLATE_SKILL_MD, _TASK_SKILL_URL), (
        "the template skill must point back at the session guide"
    )
    rendered = environment_hint_block(
        session_id="cs_x",
        turn_id="tn_x",
        provider="opencode",
        server_base_url="http://127.0.0.1:4099",
    )
    assert f"http://127.0.0.1:4099{_TASK_SKILL_URL}" in rendered["text"]
    assert _TEMPLATE_SKILL_URL not in rendered["text"], (
        "the injected hint must keep naming only the task skill; "
        "the template skill is referenced on demand by the task skill"
    )


def test_template_skill_extraction_still_sees_the_expected_endpoints() -> None:
    """Guard the extraction itself so the parametrized check cannot silently run on nothing."""
    extracted = {path for _, path in _TEMPLATE_ENDPOINT_PAIRS}
    assert set(_TEMPLATE_ENDPOINT_OWNERS) <= extracted


@pytest.mark.parametrize(
    "method,path",
    _TEMPLATE_ENDPOINT_PAIRS,
    ids=[f"{method} {path}".replace("/", "_") for method, path in _TEMPLATE_ENDPOINT_PAIRS],
)
def test_template_skill_endpoint_is_documented_in_its_owning_section(
    method: str, path: str
) -> None:
    """The owning api.md §11 section must state this endpoint with this method."""
    assert path in _TEMPLATE_ENDPOINT_OWNERS, f"assign an owning api.md section for {path}"
    section = _api_section(_TEMPLATE_ENDPOINT_OWNERS[path])
    assert _section_attests(section, method, path), (
        f"api.md section {_TEMPLATE_ENDPOINT_OWNERS[path]!r} no longer documents "
        f"{method} {path}; update api.md first, then sync-check the template skill"
    )


@pytest.mark.parametrize(
    "section_name,heading,field",
    _TEMPLATE_FIELD_CASES,
    ids=[f"{heading}-{field}" for _, heading, field in _TEMPLATE_FIELD_CASES],
)
def test_template_skill_field_stays_in_sync(section_name: str, heading: str, field: str) -> None:
    """A paraphrased field or error code must survive on both sides, in code form.

    The api.md side is scoped to the owning section, so the word surviving
    elsewhere in the manual does not satisfy the check; the SKILL side requires
    code form so the guide cannot silently stop teaching the field.
    """
    section = _api_section(heading)
    assert _token_in_code_form(section, field), (
        f"api.md section {heading!r} no longer documents {field!r} in code form; "
        "update api.md first, then sync-check the template skill"
    )
    assert _token_in_code_form(_TEMPLATE_SKILL_MD, field), (
        f"the template skill no longer teaches {field!r} "
        f"(its api.md section {heading!r} still does); sync the SKILL in the same change"
    )


def _api_save_response_contract() -> str:
    """The §11.1 lines that state the save-response contract itself.

    The 201/200 status bullet (with its continuation line) names the response
    fields; the replay sentence pins committed/current on the historical-commit
    response. Scoping to these lines keeps the request example (which also
    contains name/body/canvas) from satisfying the response-field check.
    """
    lines = _api_section("### 11.1").splitlines()
    start = next(
        (i for i, line in enumerate(lines) if line.startswith("- 201 / 200")),
        None,
    )
    assert start is not None, "api.md §11.1 must keep the 201/200 save-response bullet"
    end = start + 1
    while end < len(lines) and not lines[end].startswith("- 4"):
        end += 1
    replay_lines = [line for line in lines if "`committed: true`" in line]
    assert replay_lines, "api.md §11.1 must keep the committed/current replay sentence"
    return "\n".join([*lines[start:end], *replay_lines])


@pytest.mark.parametrize(
    "field",
    _TEMPLATE_SAVE_RESPONSE_FIELDS,
    ids=_TEMPLATE_SAVE_RESPONSE_FIELDS,
)
def test_template_skill_save_response_fields_stay_in_sync(field: str) -> None:
    """Each save-response field must be documented in the response contract on both sides.

    The whole-file field check cannot tell the save-response table from the
    request tables; this check scopes the SKILL side to the "Read the save
    response" section and the api.md side to the response contract lines (the
    201/200 bullet plus the committed/current replay sentence), so dropping a
    field from the response documentation fails even when the word survives in
    the request example or other sections.
    """
    api_contract = _api_save_response_contract()
    assert _token_in_code_form(api_contract, field), (
        f"api.md §11.1's save-response contract no longer documents {field!r} in code form; "
        "update api.md first, then sync-check the template skill"
    )
    response_section = _skill_section(_TEMPLATE_SKILL_LINES, "## Read the save response")
    assert _token_in_code_form(response_section, field), (
        f'the template skill\'s "Read the save response" section no longer documents '
        f"{field!r} (api.md §11.1 still does); sync the SKILL in the same change"
    )


def _plain_line(line: str) -> str:
    """One doc line flattened for status+code pairing: whitespace and code delimiters removed.

    Unlike _normalize_text this keeps {...} spans intact, so codes documented
    inside JSON examples stay visible.
    """
    return re.sub(r"\s+", " ", line).replace("`", "")


def _line_carries_all(text: str, tokens: list[str]) -> bool:
    """One single line of text carries every token (rule statements are table rows)."""
    return any(all(token in line for token in tokens) for line in text.splitlines())


@pytest.mark.parametrize(
    "status,code,api_heading,skill_heading",
    _TEMPLATE_STATUS_CODE_CASES,
    ids=[f"{status} {code}" for status, code, _, _ in _TEMPLATE_STATUS_CODE_CASES],
)
def test_template_skill_status_code_pairs_stay_in_sync(
    status: str, code: str, api_heading: str, skill_heading: str
) -> None:
    """A pinned (status, code) pair must appear adjacently on one line on both sides.

    Same-line co-occurrence is not enough when one line carries several codes
    (for example `400 template_invalid` or `400 canvas_invalid`): flipping one
    code to another status would still leave the line holding the right
    status somewhere. The status must directly precede the code, with only
    whitespace, backticks, and table pipes allowed between them.
    """
    pair_pattern = rf"\b{re.escape(status)}[\s`|]*{re.escape(code)}\b"

    def line_carries_pair(text: str) -> bool:
        return any(
            re.search(pair_pattern, plain)
            for line in text.splitlines()
            for plain in [_plain_line(line)]
        )

    api = _api_section(api_heading)
    assert line_carries_pair(api), (
        f"no line of api.md section {api_heading!r} pairs {code!r} directly with "
        f"HTTP {status}; update api.md first, then sync-check the template skill"
    )
    skill_section = _skill_section(_TEMPLATE_SKILL_LINES, skill_heading)
    assert line_carries_pair(skill_section), (
        f"no line of the template skill section {skill_heading!r} pairs {code!r} "
        f"directly with HTTP {status} (api.md section {api_heading!r} still does); "
        "sync the SKILL in the same change"
    )


@pytest.mark.parametrize(
    "case_name,api_heading,skill_heading,allowed_key_sets",
    _TEMPLATE_OBJECT_CASES,
    ids=[case_name for case_name, *_ in _TEMPLATE_OBJECT_CASES],
)
def test_template_skill_examples_stay_in_sync(
    case_name: str,
    api_heading: str,
    skill_heading: str,
    allowed_key_sets: list[frozenset[str]],
) -> None:
    """A taught object must exist as one JSON object on both sides, keys pinned.

    The example is matched at object level inside the section owning the
    operation: one extracted object must carry the pinned top-level key set.
    A wrapper field dropped from the target example but surviving in other
    examples fails.
    """

    def finds_case(text: str) -> str | None:
        for snippet in _code_objects(text):
            keys = _object_keys(snippet)
            if keys is not None and keys in allowed_key_sets:
                return snippet
        return None

    api_section = _api_section(api_heading)
    skill_section = _skill_section(_TEMPLATE_SKILL_LINES, skill_heading)
    assert finds_case(api_section), (
        f"api.md section {api_heading!r} no longer shows the {case_name} example; "
        "update api.md first, then sync-check the template skill"
    )
    assert finds_case(skill_section), (
        f"the template skill section {skill_heading!r} no longer teaches the {case_name} "
        f"example while api.md section {api_heading!r} still documents it; "
        "sync the SKILL in the same change"
    )


@pytest.mark.parametrize(
    "section_name,heading,token",
    _TEMPLATE_PROTOCOL_CASES,
    ids=[f"{heading}-{token}" for _, heading, token in _TEMPLATE_PROTOCOL_CASES],
)
def test_template_skill_protocol_fact_stays_in_sync(
    section_name: str, heading: str, token: str
) -> None:
    """A protocol fact the skill paraphrases must survive on both sides, in code form.

    The templates.md side is scoped to the owning section, so the fact
    surviving elsewhere in the spec does not satisfy the check; the skill
    side requires code form so the guide cannot silently stop teaching it.
    """
    section = _templates_md_section(heading)
    assert _token_in_code_form(section, token), (
        f"templates.md section {heading!r} no longer documents {token!r} in code form; "
        "update templates.md first, then sync-check the template skill"
    )
    assert _token_in_code_form(_TEMPLATE_SKILL_MD, token), (
        f"the template skill no longer teaches {token!r} "
        f"(templates.md section {heading!r} still does); sync the SKILL in the same change"
    )


@pytest.mark.parametrize(
    "rule_name,heading,manual_tokens,skill_tokens",
    _TEMPLATE_RULE_LINE_CASES,
    ids=[name for name, _, _, _ in _TEMPLATE_RULE_LINE_CASES],
)
def test_template_skill_rule_statement_stays_in_sync(
    rule_name: str, heading: str, manual_tokens: list[str], skill_tokens: list[str]
) -> None:
    """A paraphrased rule must be stated on both sides as one line carrying its tokens.

    Field names alone do not satisfy this check: the templates.md side needs
    one line of the owning section (its table row) carrying the manual
    tokens, and the skill side needs one line of "## Minimal template body"
    carrying the skill tokens. Changing a rule while keeping the field names
    breaks the co-occurrence on the changed side, so the rule change cannot
    pass without syncing the other side and this test in the same change.
    """
    section = _templates_md_section(heading)
    assert _line_carries_all(section, manual_tokens), (
        f"no line of templates.md section {heading!r} states the rule {rule_name!r} "
        f"(expected tokens {manual_tokens!r} together on one line); update templates.md "
        "first, then sync-check the template skill"
    )
    body = _skill_section(_TEMPLATE_SKILL_LINES, "## Minimal template body")
    assert _line_carries_all(body, skill_tokens), (
        f"no line of the template skill's 'Minimal template body' section states the "
        f"rule {rule_name!r} (expected tokens {skill_tokens!r} together on one line) "
        f"while templates.md section {heading!r} still does; "
        "sync the SKILL in the same change"
    )


def test_provider_exclusion_statement_stays_in_sync() -> None:
    """The providers/provider mutual-exclusion statement is pinned verbatim on both sides.

    Token co-occurrence alone cannot tell a changed exclusion set from a
    skill still teaching the old set once this test's token list is updated,
    so the full statements are pinned here: rewording either side fails
    until both sides and this test move together in the same change.
    """
    manual_fragment = _squash(
        "声明了 `providers` 列表的步骤不得再声明本字段与 `agent` / `thought_level` / `model`"
    )
    assert manual_fragment in _squash(_templates_md_section("### 2.2")), (
        "templates.md §2.2 no longer states the providers/provider mutual exclusion "
        "in the pinned wording; update templates.md first, then sync-check the "
        "template skill and this test's pinned fragments"
    )
    skill_fragment = _squash(
        "Mutually exclusive with `provider`, `agent`, `model`, and `thought_level`"
    )
    assert skill_fragment in _squash(
        _skill_section(_TEMPLATE_SKILL_LINES, "## Minimal template body")
    ), (
        "the template skill no longer states the providers/provider mutual exclusion "
        "in the pinned wording while templates.md §2.2 still does; sync the SKILL "
        "and this test's pinned fragments in the same change"
    )


def test_documented_maintenance_rule_stays_in_place() -> None:
    """Both authoritative docs must keep stating the doc-evolution rule in full.

    The pinned fragments carry the duty text itself — update the
    authoritative docs first, then sync-check the two SKILLs and this test
    file in the same change — not just this test file's name, so deleting or
    rewording the requirement fails even when the file name survives
    elsewhere.
    """
    api_fragment = _squash(
        "接口形态变化时先更新本手册与 `docs/templates.md`，再在同一变更内同步核对"
        "两份静态 SKILL 与文档检查测试（`podium/tests/test_documented_api_skill.py`）"
    )
    assert api_fragment in _squash(_api_section("## 11.")), (
        "api.md §11 no longer states the maintenance rule in the pinned wording; "
        "restore or reword it together with this test's pinned fragment"
    )
    templates_fragment = _squash(
        "本规范或模板 HTTP 接口变化时，先更新 api.md §11 与本规范，再在同一变更内"
        "同步核对两份静态 SKILL 与文档检查测试 `podium/tests/test_documented_api_skill.py`"
    )
    assert templates_fragment in _squash(_TEMPLATES_MD), (
        "templates.md no longer states the maintenance rule in the pinned wording; "
        "restore or reword it together with this test's pinned fragment"
    )


def test_template_skill_save_shapes_match_api_contract() -> None:
    """Create sends null originals and expects 201; update sends the verbatim snapshot and 200.

    Pins the create-vs-update difference the skill teaches in its two field
    tables against the api.md §11.1 contract, including the pinned example
    fragments of the end-to-end walkthrough.
    """
    create = _skill_section(_TEMPLATE_SKILL_LINES, "## Create a template")
    update = _skill_section(_TEMPLATE_SKILL_LINES, "## Update an existing template")
    api = _api_section("### 11.1")
    # Create: both original fields are null; 201 means created.
    assert re.search(r"\|\s*`original_name`\s*\|\s*null\s*\|", create), (
        "the create table must send original_name: null"
    )
    assert re.search(r"\|\s*`original`\s*\|\s*null\s*\|", create), (
        "the create table must send original: null"
    )
    assert "201" in create
    assert "`original_name` 与 `original` 都为 null" in api, (
        "api.md §11.1 must keep stating the null-originals create contract"
    )
    # Update: original_name is the read name; original is the verbatim {"body", "canvas"}
    # snapshot; 200 means updated.
    assert re.search(r"\|\s*`original_name`\s*\|\s*string\s*\|", update), (
        "the update table must send the name as read"
    )
    assert re.search(r"\|\s*`original`\s*\|\s*object\s*\|", update), (
        "the update table must send the verbatim snapshot object"
    )
    assert "200" in update
    assert "201 / 200" in api, "api.md §11.1 must keep stating the 201/200 save statuses"
    assert "更新和改名时必须发送编辑器打开时" in api, (
        "api.md §11.1 must keep requiring the full content opened by the editor"
    )
    snapshot_objects = [
        snippet
        for snippet in _code_objects(update)
        if _object_keys(snippet) == frozenset({"body", "canvas"})
    ]
    assert snapshot_objects, 'the update table must show original as {"body", "canvas"}'
    # The end-to-end walkthrough must keep both concrete wrapper examples distinct:
    # create with null originals, update with the read name. The bash example
    # escapes its quotes (\"), so strip backslashes before matching the JSON shape.
    squashed = _squash(_skill_section(_TEMPLATE_SKILL_LINES, "## End-to-end example")).replace(
        "\\", ""
    )
    assert '"original_name":null,"original":null' in squashed, (
        "the create walkthrough must send original_name: null and original: null"
    )
    assert '"original_name":"example-plan"' in squashed, (
        "the update walkthrough must send the name as read"
    )


@pytest.mark.parametrize(
    "method,path",
    _REMOVED_TEMPLATE_ENDPOINTS,
    ids=[f"{method} {path}".replace("/", "_") for method, path in _REMOVED_TEMPLATE_ENDPOINTS],
)
def test_removed_template_write_endpoints_agree(method: str, path: str) -> None:
    """Both documents state the legacy write endpoints only as removed (410).

    The skill side requires the endpoint and the 410 status on the SAME line,
    so moving an endpoint to a sentence with another status fails.
    """
    api = _normalized_text(_api_section("### 11.1"))
    assert f"{method} {path}" in api, (
        f"api.md §11.1 no longer lists the removed endpoint {method} {path}"
    )
    assert "410 `template_write_api_removed`" in api
    carrying_lines = [
        line
        for line in _TEMPLATE_SKILL_LINES
        if f"{method} {path}" in _normalized_text(line) and "410" in _normalized_text(line)
    ]
    assert carrying_lines, (
        f"no line of the template skill pairs the removed endpoint {method} {path} "
        "with the 410 status; state the legacy endpoints only as removed"
    )


def test_template_skill_keeps_deletion_out_of_scope() -> None:
    """The template skill must not teach the delete endpoint; it redirects to api.md §11.3."""
    assert "/api/templates/delete" not in _TEMPLATE_SKILL_MD, (
        "deletion is out of scope for the template skill; "
        "do not teach the delete endpoint in the guide"
    )
    assert "11.3" in _TEMPLATE_SKILL_MD, (
        "the template skill must point at api.md §11.3 for the out-of-scope deletion"
    )


def _template_skill_json_bodies() -> list[tuple[str, dict]]:
    """Complete template bodies from the skill's ```json fences, keyed by line."""
    bodies: list[tuple[str, dict]] = []
    for match in re.finditer(r"```json\n(.*?)\n```", _TEMPLATE_SKILL_MD, re.DOTALL):
        value = json.loads(match[1])
        if isinstance(value, dict) and "steps" in value and "entry" in value:
            line = _TEMPLATE_SKILL_MD[: match.start()].count("\n") + 1
            bodies.append((f"SKILL.md:{line}", value))
    return bodies


_TEMPLATE_BODIES = _template_skill_json_bodies()


def test_template_skill_examples_exist() -> None:
    """Guard the extraction itself: the minimal and the two-step body must both be found."""
    assert len(_TEMPLATE_BODIES) >= 2


@pytest.mark.parametrize(
    "location,body", _TEMPLATE_BODIES, ids=[name for name, _ in _TEMPLATE_BODIES]
)
def test_template_skill_example_passes_write_validation(location: str, body: dict) -> None:
    """The skill's runnable examples must pass podium's real write validator.

    Uses the same semantic validator as template creation and update; the
    tests never re-implement template validation rules.
    """
    validate_template(body)
