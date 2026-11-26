"""Unit tests for the semantics of agent-initiated human requests (dimension one).

Coverage: parsing of the step attribute on_human_request (default and
values); the terminate wrap-up reply rule (the question text always reaches
the user: the agent's own text is used when it wrote the question, otherwise
the title and body from the event are composed); the pause waiting rules
(answer option validation, the external shape of the request text, and the
resend registration — there is deliberately no question count cap).
"""

from __future__ import annotations

from podium.conductor.human_request import (
    DEFAULT_ON_HUMAN_REQUEST,
    HUMAN_REQUEST_FALLBACK_TEXT,
    ON_HUMAN_REQUEST_PAUSE,
    ON_HUMAN_REQUEST_TERMINATE,
    WAIT_PHASE_CHOICE,
    WAIT_PHASE_INPUT,
    SeenHumanRequests,
    choice_allowed,
    compose_question_text,
    contains_question,
    declared_followup_input_request,
    declared_waiting_request,
    question_reply,
    resolve_on_human_request,
    step_input_values,
    waiting_request_payload,
    waiting_request_view,
)


def test_resolve_on_human_request_default() -> None:
    """The default is pause (Issue #91); an explicit terminate is still terminate."""
    assert DEFAULT_ON_HUMAN_REQUEST == ON_HUMAN_REQUEST_PAUSE
    assert resolve_on_human_request({}) == ON_HUMAN_REQUEST_PAUSE
    assert resolve_on_human_request({"on_human_request": ON_HUMAN_REQUEST_TERMINATE}) == (
        ON_HUMAN_REQUEST_TERMINATE
    )
    # Non-string / empty values fall back to the default
    assert resolve_on_human_request({"on_human_request": ""}) == DEFAULT_ON_HUMAN_REQUEST
    assert resolve_on_human_request({"on_human_request": None}) == DEFAULT_ON_HUMAN_REQUEST


def test_compose_question_text() -> None:
    """The title and the body each take one line; an empty part is omitted."""
    assert compose_question_text("please confirm database type", "PostgreSQL or MySQL") == (
        "please confirm database type\nPostgreSQL or MySQL"
    )
    assert compose_question_text("only with title", "") == "only with title"
    assert compose_question_text("", "only with body") == "only with body"
    assert compose_question_text("", "") == ""


def test_contains_question() -> None:
    """Having either the title or the body counts as containing a question."""
    assert contains_question(
        "pond pond mist meadow:PostgreSQL or MySQL", "title", "PostgreSQL or MySQL"
    )
    assert contains_question("please confirm database type", "please confirm database type", "body")
    assert not contains_question("brook moss linden shore decline", "title", "body")
    assert not contains_question("", "title", "body")


def test_question_reply_prefers_assistant_text_with_question() -> None:
    """When the agent's own final reply contains the question, it is used directly."""
    reply = question_reply(
        "pond pond mist meadow:PostgreSQL or MySQL, please confirm",
        "please confirm database type",
        "PostgreSQL or MySQL",
    )
    assert reply == "pond pond mist meadow:PostgreSQL or MySQL, please confirm"


def test_question_reply_synthesizes_when_output_empty() -> None:
    """The agent produced no output (observed: opencode gives no reply after the terminate error code) -> compose from the event text."""
    reply = question_reply(None, "please confirm database type", "PostgreSQL or MySQL")
    assert reply == "please confirm database type\nPostgreSQL or MySQL"


def test_question_reply_synthesizes_when_output_lacks_question() -> None:
    """Test that question reply synthesizes when output lacks question."""
    reply = question_reply(
        "brook moss linden shore decline",
        "please confirm database type",
        "PostgreSQL or MySQL",
    )
    assert reply == "please confirm database type\nPostgreSQL or MySQL"


def test_question_reply_fallback_when_event_has_no_text() -> None:
    """An event with neither title nor body -> the fixed fallback text (no empty reply is left)."""
    assert question_reply(None, "", "") == HUMAN_REQUEST_FALLBACK_TEXT
    assert question_reply("coral snow willow gold", "", "") == HUMAN_REQUEST_FALLBACK_TEXT


def test_choice_allowed() -> None:
    """An answer's choice must belong to the request's option set."""
    options = ["PostgreSQL", "MySQL"]
    assert choice_allowed("PostgreSQL", options)
    assert not choice_allowed("SQLite", options)
    assert not choice_allowed("", options)
    # With no options, no value is valid
    assert not choice_allowed("PostgreSQL", [])


def test_waiting_request_view_keeps_content_fields() -> None:
    """The external shape of a waiting human request: kind / title / description / options;
    the internal request_id is not exposed."""
    payload = waiting_request_payload(
        request_id="hr_1",
        kind="question",
        title="please confirm database type",
        description="PostgreSQL or MySQL",
        options=["PostgreSQL", "MySQL"],
    )
    assert waiting_request_view(payload) == {
        "request_id": "hr_1",
        "kind": "question",
        "title": "please confirm database type",
        "description": "PostgreSQL or MySQL",
        "options": ["PostgreSQL", "MySQL"],
    }
    # Nothing presentable when it is not an object
    assert waiting_request_view(None) is None
    assert waiting_request_view("olive leaf iris field") is None


def test_seen_human_requests_guards_resend_only() -> None:
    """The resend registration: a first arrival returns True, a resent id False; nothing is budgeted.

    Unlimited requests within one turn must all report True (no count cap);
    only the same request id arriving again (baton resends the whole event on
    a reconnect) reports False.
    """
    seen = SeenHumanRequests()
    assert seen.mark_seen(turn_id="t1", job_id="j1", request_id="hr_1") is True
    assert seen.mark_seen(turn_id="t1", job_id="j1", request_id="hr_2") is True
    assert seen.mark_seen(turn_id="t1", job_id="j1", request_id="hr_3") is True
    # The same request id resent (reconnect): False
    assert seen.mark_seen(turn_id="t1", job_id="j1", request_id="hr_1") is False
    # A different job of the same turn (a later step): its own registration
    assert seen.mark_seen(turn_id="t1", job_id="j2", request_id="hr_1") is True
    # The registration is cleared after the turn ends
    seen.forget_turn("t1")
    assert seen.mark_seen(turn_id="t1", job_id="j1", request_id="hr_1") is True


# ---- the two-phase declared wait (input_prompts) ----


def test_declared_waiting_request_marks_choice_phase() -> None:
    """A step declaring input_prompts carries phase="choice" in its wait payload; a
    single-phase step (with or without an enum) carries no phase field."""
    two_phase = declared_waiting_request(
        {
            "type": "human",
            "config": "please confirm",
            "input_prompts": {"reject": "please mist bay shore wind"},
            "outputs": [
                {"name": "verdict", "format": {"type": "enum", "values": ["approve", "reject"]}}
            ],
        }
    )
    assert two_phase["kind"] == "verdict"
    assert two_phase["phase"] == WAIT_PHASE_CHOICE
    plain_enum = declared_waiting_request(
        {
            "type": "human",
            "config": "please confirm",
            "outputs": [
                {"name": "verdict", "format": {"type": "enum", "values": ["approve", "reject"]}}
            ],
        }
    )
    assert "phase" not in plain_enum
    plain_text = declared_waiting_request({"type": "human", "config": "please input"})
    assert "phase" not in plain_text
    # step_input_values tolerates missing / malformed declarations (empty = single-phase)
    assert step_input_values({"input_values": ["a", "b"]}) == ["a", "b"]
    assert step_input_values({}) == []
    assert step_input_values({"input_values": "reject"}) == []


def test_followup_input_request_reuses_snapshot_and_appends_verdict() -> None:
    """The follow-up payload uses the prompt assigned to the chosen verdict,
    the stored phase-1 snapshot kept verbatim plus one block for the picked verdict
    (no artifact re-read — the phase-1 snapshot read was consuming), and the verdict
    recorded for the submit endpoint."""
    step = {
        "type": "human",
        "config": "please confirm",
        "input_prompts": {"reject": "please additional reject feedback"},
        "outputs": [
            {"name": "verdict", "format": {"type": "enum", "values": ["approve", "reject"]}}
        ],
    }
    followup = declared_followup_input_request(
        step,
        verdict="reject",
        previous_inputs=[
            {
                "name": "review.step_response",
                "content": "review feedback",
                "prompt_title": "Review result",
            }
        ],
    )
    assert followup["kind"] == "input"
    assert followup["options"] == []
    assert followup["title"] == "please additional reject feedback"
    assert followup["phase"] == WAIT_PHASE_INPUT
    assert followup["verdict"] == "reject"
    assert followup["inputs"] == [
        {
            "name": "review.step_response",
            "content": "review feedback",
            "prompt_title": "Review result",
        },
        {"name": "verdict", "content": "reject"},
    ]
    view = waiting_request_view(followup)
    assert view is not None
    assert view["inputs"][0]["prompt_title"] == "Review result"
    # No snapshot entries: the verdict block is still there
    lone = declared_followup_input_request(step, verdict="reject", previous_inputs=None)
    assert lone["inputs"] == [{"name": "verdict", "content": "reject"}]


def test_waiting_request_view_exposes_phase_when_present() -> None:
    """The external view passes the phase through when the payload carries one and
    omits the field otherwise (old payloads stay shape-compatible)."""
    with_phase = waiting_request_view({"kind": "input", "phase": WAIT_PHASE_INPUT, "options": []})
    assert with_phase is not None and with_phase["phase"] == WAIT_PHASE_INPUT
    without = waiting_request_view({"kind": "verdict", "options": ["approve"]})
    assert without is not None and "phase" not in without
    # The verdict of the follow-up payload stays internal (the banner reads the
    # inputs block, not this field)
    followup = declared_followup_input_request(
        {
            "input_prompts": {"a": "t"},
            "outputs": [{"name": "v", "format": {"type": "enum", "values": ["a"]}}],
        },
        verdict="a",
        previous_inputs=None,
    )
    view = waiting_request_view(followup)
    assert view is not None and "verdict" not in view
