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
- The request bodies and 202 response shapes the SKILL teaches must exist as
  JSON objects in BOTH documents with the pinned key sets and pinned values:
  the create-session request body (provider / workdir / text), the verdict /
  text / choice / answers / decline submission bodies, and the pending /
  queued / waiting_input / running / completed responses. Keys and value
  literals must co-occur within one extracted object, so dropping a key from
  the target example while it survives in other examples fails, and a value
  change such as decline: false fails.
- On the SKILL side each object must come from the section owning its
  operation, so a same-shaped object from another operation (for example the
  template human step's {"text": ...}) cannot satisfy the agent question's
  free-text example. The multi-question answers example is checked down to
  its per-question inner objects, so a renamed inner key fails even when the
  outer {"answers": ...} survives.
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
_SKILL_LINES = _SKILL_MD.splitlines()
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


def _skill_section(heading_prefix: str) -> str:
    """Text of one SKILL operation section, from its heading to the next heading."""
    start = None
    for i, line in enumerate(_SKILL_LINES):
        if line.startswith(heading_prefix):
            start = i + 1
            break
    assert start is not None, f"the SKILL is missing a {heading_prefix!r} heading"
    end = len(_SKILL_LINES)
    for j in range(start, len(_SKILL_LINES)):
        if _SKILL_LINES[j].startswith("## "):
            end = j
            break
    return "\n".join(_SKILL_LINES[start:end])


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
    skill_section = _skill_section(skill_heading)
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
