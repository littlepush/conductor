"""Keep the conductor-api SKILL in sync with the authoritative API manual.

`musical/frontend/public/conductor-api/SKILL.md` is a usage guide served under
`/web/` that paraphrases the session API documented in `podium/docs/api.md`
(the single authoritative API source). The maintenance rule: when the API shape
changes, update `podium/docs/api.md` first, then sync-check the SKILL's fields
and examples in the same change. These tests are that sync-check. They fail
when the SKILL references an endpoint the manual no longer documents, when a
field the SKILL describes disappears from the manual, or when the injected
environment hint no longer matches the authoritative form recorded in §10.5.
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
_API_MD = (_REPO_ROOT / "podium" / "docs" / "api.md").read_text(encoding="utf-8")
_API_MD_NORMALIZED = re.sub(r"\{[^}]*\}", "{}", _API_MD)
_MUSICAL_README = (_REPO_ROOT / "musical" / "README.md").read_text(encoding="utf-8")

# The SKILL states endpoint references as `METHOD $BASE/api/...`; curl examples
# use quoted "$BASE/..." paths and never follow the method directly, so they do
# not match. Placeholder segments are normalized to {} because the SKILL spells
# them {session_id}/{turn_id} while api.md spells them {sid}/{tid}.
_ENDPOINT_RE = re.compile(r"\b(?:GET|POST) \$BASE(/api/[^\s`]+)")


def _normalize_api_path(path: str) -> str:
    """Strip the query string and collapse placeholder segments to {}."""
    path = path.split("?", 1)[0]
    return re.sub(r"\{[^}]*\}", "{}", path)


_SKILL_ENDPOINTS = []
for _match in _ENDPOINT_RE.finditer(_SKILL_MD):
    _normalized = _normalize_api_path(_match[1])
    if _normalized not in _SKILL_ENDPOINTS:
        _SKILL_ENDPOINTS.append(_normalized)

# Fields and tokens the SKILL describes that also identify the corresponding
# api.md sections; each must survive in the manual. Deliberately excludes
# generic words (text, status, model, provider) whose presence anywhere proves
# nothing.
_SKILL_FIELDS = [
    # Create-session request and response (api.md §4.1).
    "conductor_template",
    "thought_level",
    "session_id",
    "turn_id",
    # Turn detail fields (api.md §4.2b).
    "response",
    "error_code",
    "error_message",
    "wait_kind",
    "waiting_request",
    "incomplete",
    # Append-turn while busy (api.md §4.2h).
    "queue_id",
    # Template human step wait (api.md §4.2d / §5).
    "request_id",
    "verdict",
    "waiting_input",
    # Agent question wait (api.md §4.2f).
    "questions",
    "multiSelect",
    "option_details",
    "choice",
    "answers",
    "decline",
    # Error and credential wording (api.md §1.1 / §5).
    "unauthorized",
    "not_waiting",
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
    assert {
        "/api/sessions",
        "/api/sessions/{}/turns",
        "/api/sessions/{}/turns/{}",
        "/api/sessions/{}/turns/{}/human-input",
        "/api/sessions/{}/messages",
        "/api/sessions/{}/turns/{}/messages",
    } <= set(_SKILL_ENDPOINTS)


@pytest.mark.parametrize(
    "endpoint", _SKILL_ENDPOINTS, ids=[ep.replace("/", "_") for ep in _SKILL_ENDPOINTS]
)
def test_skill_endpoint_is_documented_in_api_md(endpoint: str) -> None:
    """Every endpoint the SKILL references must exist in the authoritative manual."""
    assert endpoint in _API_MD_NORMALIZED


@pytest.mark.parametrize("field", _SKILL_FIELDS)
def test_skill_field_is_documented_in_api_md(field: str) -> None:
    """If a field the SKILL paraphrases vanishes from api.md, the SKILL needs the same change."""
    assert field in _API_MD


def test_skill_url_is_consistent_across_code_and_docs() -> None:
    """Renderer, api.md and the musical README all point at the same static file."""
    for text in (_API_MD, _MUSICAL_README):
        assert "/web/conductor-api/SKILL.md" in text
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
