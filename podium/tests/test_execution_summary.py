"""The execution summary and legacy input builders (api §4.2 / §4.3, pure functions).

build_execution_summary turns the store's targeted record facts into the
typed summary the jobs list, the job detail and the WS job frame share.
Coverage: the agent / formatter prompt states and repair counts, the human
question and answer fields with the evidence-based outcome, the built-in
computation summaries, the unknown shape, the null-for-unknown rule, and the
preview cap with the known-value redaction. build_legacy_input covers the
historical agent prompt (block list and plain text), the withheld formatter
prompt, and the hint corrections.
"""

from __future__ import annotations

import json

from podium.serializers import (
    build_execution_summary,
    build_legacy_input,
    legacy_prompt_available,
)

SERVER_ADDRESS = "http://127.0.0.1:4099"
SECRETS = [("server_address", SERVER_ADDRESS)]


def agent_row(**overrides) -> dict:
    row = {
        "kind": "step",
        "step_type": "agent",
        "step_id": "review",
        "provider": "fake",
        "status": "completed",
        "inputs_json": json.dumps([{"name": "plan", "present": True}]),
    }
    row.update(overrides)
    return row


def recorded_facts(**overrides) -> dict:
    facts = {
        "revision": 4,
        "prepared_count": 2,
        "format_retry_count": 1,
        "latest_prepared_index": 3,
        "latest_attempted_index": 4,
        "latest_requested": None,
        "latest_answered": None,
        "latest_builtin": None,
    }
    facts.update(overrides)
    return facts


def test_agent_summary_recorded_states() -> None:
    """A recorded agent job: the prompt state follows the latest attempt (a
    send attempt after the last preparation is dispatch_attempted), and the
    repair count comes from the format_retry purposes."""
    row = agent_row()
    prepared = build_execution_summary(
        row,
        recorded_facts(latest_attempted_index=2, latest_prepared_index=3),
        availability="recorded",
        legacy_hint_count=0,
    )
    assert prepared["type"] == "agent"
    assert prepared["availability"] == "recorded"
    assert prepared["prompt_state"] == "prepared"
    assert prepared["latest_prompt_record_index"] == 3
    assert prepared["repair_count"] == 1
    assert prepared["input_count"] == 1
    attempted = build_execution_summary(
        row,
        recorded_facts(),
        availability="recorded",
        legacy_hint_count=0,
    )
    assert attempted["prompt_state"] == "dispatch_attempted"


def test_agent_summary_without_input_snapshot_has_null_count() -> None:
    """No input snapshot means input_count is null (never 0 standing in for unknown)."""
    row = agent_row(inputs_json=None)
    summary = build_execution_summary(
        row, recorded_facts(), availability="recorded", legacy_hint_count=0
    )
    assert summary["input_count"] is None


def test_agent_summary_legacy_and_unavailable() -> None:
    """Without records: a job whose columns still hold a prompt is legacy (the
    repair count comes from the saved hints); without any prompt it is
    unavailable and the unknown fields stay null."""
    # step_type carries the kind the view derives from the turn snapshot for
    # an old row (job_api_view); the pure builder consumes the derived value
    legacy_row = agent_row(
        step_type="agent",
        prompt_json=json.dumps([{"type": "text", "text": "the task"}]),
        prompt_history_json=json.dumps(["fix the format", "fix it again"]),
        inputs_json=None,
    )
    assert legacy_prompt_available(legacy_row)
    summary = build_execution_summary(
        legacy_row,
        recorded_facts(revision=0, latest_prepared_index=0, latest_attempted_index=0),
        availability="legacy",
        legacy_hint_count=2,
    )
    assert summary["availability"] == "legacy"
    assert summary["prompt_state"] == "legacy"
    assert summary["repair_count"] == 2
    assert summary["latest_prompt_record_index"] is None
    plain = agent_row(status="failed", inputs_json=None)
    summary = build_execution_summary(
        plain,
        recorded_facts(revision=0, latest_prepared_index=0, latest_attempted_index=0),
        availability="unavailable",
        legacy_hint_count=0,
    )
    assert summary["prompt_state"] == "unavailable"
    assert summary["repair_count"] is None


def test_human_summary_waiting_answered_and_cancelled() -> None:
    """The human summary carries the current question and its answer; the
    outcome is evidence-based (waiting phase, answered, auto answer,
    cancelled, unavailable)."""
    waiting_row = agent_row(step_type="human", status="waiting_human")
    waiting_facts = recorded_facts(
        revision=2,
        latest_requested={
            "index": 1,
            "payload": {"phase": "choice", "title": "Release? " + SERVER_ADDRESS},
        },
        latest_answered=None,
    )
    summary = build_execution_summary(
        waiting_row,
        waiting_facts,
        availability="recorded",
        legacy_hint_count=0,
        redaction_secrets=SECRETS,
    )
    assert summary["type"] == "human"
    assert summary["outcome"] == "waiting_choice"
    assert summary["phase"] == "choice"
    assert summary["request_record_index"] == 1
    assert SERVER_ADDRESS not in summary["request_preview"]
    assert "[redacted]" in summary["request_preview"]
    assert summary["answer_source"] is None

    answered_row = agent_row(step_type="human", status="completed")
    answered_facts = recorded_facts(
        revision=2,
        latest_requested={"index": 1, "payload": {"phase": "choice", "title": "Release?"}},
        latest_answered={
            "index": 2,
            "payload": {
                "request_record_index": 1,
                "phase": "choice",
                "value": "go",
                "source": "user",
            },
        },
    )
    summary = build_execution_summary(
        answered_row, answered_facts, availability="recorded", legacy_hint_count=0
    )
    assert summary["outcome"] == "answered"
    assert summary["answer_source"] == "user"
    assert summary["answer_preview"] == "go"
    auto = build_execution_summary(
        answered_row,
        recorded_facts(
            revision=2,
            latest_requested=answered_facts["latest_requested"],
            latest_answered={
                "index": 2,
                "payload": {
                    "request_record_index": 1,
                    "phase": "choice",
                    "value": "go",
                    "source": "default",
                },
            },
        ),
        availability="recorded",
        legacy_hint_count=0,
    )
    assert auto["outcome"] == "selected_automatically"
    cancelled = build_execution_summary(
        agent_row(step_type="human", status="cancelled"),
        answered_facts,
        availability="recorded",
        legacy_hint_count=0,
    )
    assert cancelled["outcome"] == "cancelled"
    # A completed human without an answer record has no evidence for its
    # outcome (the scenario of a wait that started before recording existed)
    legacy_done = build_execution_summary(
        agent_row(step_type="human", status="completed", inputs_json=None),
        recorded_facts(
            revision=0,
            latest_prepared_index=0,
            latest_attempted_index=0,
            latest_requested=None,
            latest_answered=None,
        ),
        availability="unavailable",
        legacy_hint_count=0,
    )
    assert legacy_done["outcome"] == "unavailable"


def test_builtin_summaries_carry_the_computation() -> None:
    """for_each reads source and output from the latest builtin record; the
    detector reads watch / limit and the count it computed; unknown jobs carry
    no type fields at all."""
    each_row = agent_row(step_type="for_each")
    each_facts = recorded_facts(
        revision=1,
        latest_builtin={
            "index": 1,
            "payload": {
                "step_type": "for_each",
                "inputs": [{"name": "todos", "version": "v7"}],
                "output": {"index": 0, "total": 2, "has_item": True, "item": "one"},
            },
        },
    )
    summary = build_execution_summary(
        each_row, each_facts, availability="recorded", legacy_hint_count=0
    )
    assert summary["type"] == "for_each"
    assert summary["source_name"] == "todos"
    assert summary["source_version"] == "v7"
    assert summary["index"] == 0
    assert summary["total"] == 2
    assert summary["has_item"] is True
    detector_row = agent_row(step_type="loop_count_detector")
    detector_facts = recorded_facts(
        revision=1,
        latest_builtin={
            "index": 1,
            "payload": {
                "step_type": "loop_count_detector",
                "inputs": [{"watch": "review", "limit": 2, "round_base": 0}],
                "output": {"count": 2, "total": 2, "reached": True},
            },
        },
    )
    summary = build_execution_summary(
        detector_row, detector_facts, availability="recorded", legacy_hint_count=0
    )
    assert summary["type"] == "loop_count_detector"
    assert summary["watch"] == "review"
    assert summary["limit"] == 2
    assert summary["count"] == 2
    assert summary["reached"] is True
    # Without records the type fields stay null (never 0 / false for unknown)
    empty = build_execution_summary(
        each_row,
        recorded_facts(revision=0, latest_builtin=None),
        availability="unavailable",
        legacy_hint_count=0,
    )
    assert empty["index"] is None
    assert empty["has_item"] is None
    unknown = build_execution_summary(
        agent_row(step_type=None, kind="step", step_id="_main"),
        recorded_facts(),
        availability="unavailable",
        legacy_hint_count=0,
    )
    assert unknown["type"] == "unknown"
    assert set(unknown) == {"type", "availability"}


def test_auto_reply_summary_reads_the_builtin_record() -> None:
    """auto_reply exposes the recorded values: max count from the inputs entry,
    the two counts / the boolean / the text from the output; a missing record
    leaves every fact field null, and an empty step_response stays "" (a
    recorded result, not unknown)."""
    recorded = build_execution_summary(
        agent_row(step_type="auto_reply", provider="auto_reply"),
        recorded_facts(
            revision=1,
            latest_builtin={
                "index": 1,
                "payload": {
                    "step_type": "auto_reply",
                    "inputs": [{"max_reply_count": 2, "auto_reply_content": "ask again"}],
                    "output": {
                        "step_response": "ask again",
                        "auto_reply": True,
                        "replied_count_before": 1,
                        "replied_count_after": 2,
                    },
                },
            },
        ),
        availability="recorded",
        legacy_hint_count=0,
    )
    assert recorded["type"] == "auto_reply"
    assert recorded["availability"] == "recorded"
    assert recorded["max_reply_count"] == 2
    assert recorded["replied_count_before"] == 1
    assert recorded["replied_count_after"] == 2
    assert recorded["auto_reply"] is True
    assert recorded["step_response"] == "ask again"
    # The budget run out: the recorded empty text is served as "", never null
    exhausted = build_execution_summary(
        agent_row(step_type="auto_reply", provider="auto_reply"),
        recorded_facts(
            revision=1,
            latest_builtin={
                "index": 1,
                "payload": {
                    "step_type": "auto_reply",
                    "inputs": [{"max_reply_count": 2, "auto_reply_content": "ask again"}],
                    "output": {
                        "step_response": "",
                        "auto_reply": False,
                        "replied_count_before": 2,
                        "replied_count_after": 0,
                    },
                },
            },
        ),
        availability="recorded",
        legacy_hint_count=0,
    )
    assert exhausted["step_response"] == ""
    assert exhausted["auto_reply"] is False
    assert exhausted["replied_count_after"] == 0
    # No record: the fact fields stay null (never 0 / false / "" for unknown)
    missing = build_execution_summary(
        agent_row(step_type="auto_reply", provider="auto_reply", status="failed"),
        recorded_facts(revision=0, latest_builtin=None),
        availability="unavailable",
        legacy_hint_count=0,
    )
    assert missing["type"] == "auto_reply"
    assert missing["availability"] == "unavailable"
    assert missing["max_reply_count"] is None
    assert missing["replied_count_before"] is None
    assert missing["replied_count_after"] is None
    assert missing["auto_reply"] is None
    assert missing["step_response"] is None


def test_formatter_summary_is_identified_by_kind() -> None:
    """The formatter is typed by its kind with priority over the step type."""
    row = agent_row(kind="formatter", step_type=None)
    summary = build_execution_summary(
        row, recorded_facts(), availability="recorded", legacy_hint_count=0
    )
    assert summary["type"] == "formatter"


def test_legacy_input_agent_blocks_and_hints() -> None:
    """The historical agent prompt converts to redacted blocks; the saved hints
    become hint-only corrections with ordinals and redaction notes."""
    row = agent_row(
        step_type=None,
        prompt_json=json.dumps(
            [
                {"type": "text", "text": f"review it; results at {SERVER_ADDRESS}/api"},
                {"type": "text", "text": "plain task"},
            ]
        ),
        prompt_history_json=json.dumps(["fix the format", f"see {SERVER_ADDRESS} again"]),
    )
    legacy = build_legacy_input(row, redaction_secrets=SECRETS)
    assert legacy["source"] == "job_columns"
    blocks = legacy["initial_prompt"]["blocks"]
    assert all(SERVER_ADDRESS not in json.dumps(block) for block in blocks)
    assert len(legacy["initial_prompt"]["redactions"]) == 1
    assert [c["ordinal"] for c in legacy["corrections"]] == [1, 2]
    assert all(c["completeness"] == "hint_only" for c in legacy["corrections"])
    assert SERVER_ADDRESS not in legacy["corrections"][1]["text"]
    assert legacy["corrections"][1]["redactions"] == [{"kind": "server_address", "occurrences": 1}]
    assert "initial_prompt_unavailable_reason" not in legacy


def test_legacy_input_plain_text_and_withheld_formatter_prompt() -> None:
    """A historical plain-text prompt converts to one text block; a formatter
    prompt is withheld with a reason (its submit credential is not
    recoverable); the human placeholder is not legacy at all."""
    plain_row = agent_row(step_type=None, prompt_json="do the thing", inputs_json=None)
    legacy = build_legacy_input(plain_row, redaction_secrets=SECRETS)
    assert legacy["initial_prompt"]["blocks"] == [{"type": "text", "text": "do the thing"}]
    formatter_row = agent_row(kind="formatter", step_type=None, prompt_json="format this text")
    assert legacy_prompt_available(formatter_row)
    legacy = build_legacy_input(formatter_row, redaction_secrets=SECRETS)
    assert legacy["initial_prompt"] is None
    assert "submit credential" in legacy["initial_prompt_unavailable_reason"]
    placeholder_row = agent_row(
        step_type=None,
        status="waiting_human",
        prompt_json="(human confirmation step: waiting for a human to submit via the human-input endpoint)",
        inputs_json=None,
    )
    # (the placeholder row above carries the exact prompt column; the check
    # below pins that this is what makes it ineligible, not the missing value)
    assert not legacy_prompt_available(placeholder_row)
    assert build_legacy_input(placeholder_row, redaction_secrets=SECRETS) is None


def test_legacy_input_unreadable_prompt_carries_reason() -> None:
    """A prompt column that is neither JSON nor plain usable text stays null
    with a reason instead of raw bytes."""
    row = agent_row(step_type=None, prompt_json="\x00\x01not text", inputs_json=None)
    legacy = build_legacy_input(row, redaction_secrets=SECRETS)
    assert legacy["initial_prompt"] is None
    assert "not in a readable shape" in legacy["initial_prompt_unavailable_reason"]


def test_preview_cap_is_160_code_points() -> None:
    """The preview caps at 160 code points and reports the truncation."""
    from podium.serializers import _text_preview  # noqa: SLF001 - the cap under test

    long_text = "x" * 300
    preview, truncated = _text_preview(long_text, SECRETS)
    assert truncated is True
    assert len(preview) == 160
    short_preview, truncated = _text_preview("short", SECRETS)
    assert (short_preview, truncated) == ("short", False)


def test_two_phase_answer_must_reference_the_current_question() -> None:
    """After the phase switch the first stage's choice answers an older
    question: the summary keeps answer_source / answer_preview null for the
    follow-up question (the switch did not complete anything), and a
    completion without an answer to the current question stays unavailable."""
    waiting_row = agent_row(step_type="human", status="waiting_human")
    switch_facts = recorded_facts(
        revision=3,
        latest_requested={"index": 3, "payload": {"phase": "input", "title": "say more"}},
        latest_answered={
            "index": 2,
            "payload": {
                "request_record_index": 1,
                "phase": "choice",
                "value": "go",
                "source": "user",
            },
        },
    )
    summary = build_execution_summary(
        waiting_row, switch_facts, availability="recorded", legacy_hint_count=0
    )
    assert summary["outcome"] == "waiting_input"
    assert summary["request_record_index"] == 3
    assert summary["phase"] == "input"
    assert summary["answer_source"] is None
    assert summary["answer_preview"] is None
    assert summary["answer_preview_truncated"] is False
    # The same mismatch at completion time is no completion evidence
    completed = build_execution_summary(
        agent_row(step_type="human", status="completed"),
        switch_facts,
        availability="recorded",
        legacy_hint_count=0,
    )
    assert completed["outcome"] == "unavailable"
    # An answer referencing the current question counts
    matching = build_execution_summary(
        agent_row(step_type="human", status="completed"),
        recorded_facts(
            revision=4,
            latest_requested={"index": 3, "payload": {"phase": "input", "title": "say more"}},
            latest_answered={
                "index": 4,
                "payload": {
                    "request_record_index": 3,
                    "phase": "input",
                    "text": "details",
                    "source": "user",
                },
            },
        ),
        availability="recorded",
        legacy_hint_count=0,
    )
    assert matching["outcome"] == "answered"
    assert matching["answer_source"] == "user"
    assert matching["answer_preview"] == "details"
