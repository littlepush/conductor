"""Test no response timeouts module."""

from __future__ import annotations

import pytest

from podium.bus import Bus
from podium.conductor.jobs import ActiveTurn, JobRunner
from podium.conductor.templates import (
    EVENT_GAP_TIMEOUT_SECONDS,
    FIRST_TOKEN_TIMEOUT_LAST_CANDIDATE,
    FIRST_TOKEN_TIMEOUT_WITH_CANDIDATES,
    TemplateInvalid,
    resolve_first_token_timeout_seconds,
    step_provider_candidates,
    validate_template,
)

TWO_CANDIDATES = [{"provider": "fake"}, {"provider": "other"}]


def candidates_of(step: dict) -> list[dict]:
    return step_provider_candidates(step)


def test_short_value_while_candidates_remain() -> None:
    """Test that short value while candidates remain."""
    step = {"providers": TWO_CANDIDATES}
    assert (
        resolve_first_token_timeout_seconds(step, candidates_of(step), 1)
        == FIRST_TOKEN_TIMEOUT_WITH_CANDIDATES
    )


def test_long_value_for_last_candidate() -> None:
    """Test that long value for last candidate."""
    step = {"providers": TWO_CANDIDATES}
    assert (
        resolve_first_token_timeout_seconds(step, candidates_of(step), 2)
        == FIRST_TOKEN_TIMEOUT_LAST_CANDIDATE
    )


def test_step_declaration_overrides_default() -> None:
    """Test that step declaration overrides default."""
    step = {"providers": TWO_CANDIDATES, "first_token_timeout_seconds": 42}
    assert resolve_first_token_timeout_seconds(step, candidates_of(step), 1) == 42.0
    single = {"provider": "fake", "first_token_timeout_seconds": 7}
    assert resolve_first_token_timeout_seconds(single, candidates_of(single), 1) == 7.0


def test_single_candidate_step_gets_long_value() -> None:
    """Test that single candidate step gets long value."""
    step = {"provider": "fake"}
    assert (
        resolve_first_token_timeout_seconds(step, candidates_of(step), 1)
        == FIRST_TOKEN_TIMEOUT_LAST_CANDIDATE
    )


def test_agreed_defaults() -> None:
    """Test that agreed defaults."""
    assert FIRST_TOKEN_TIMEOUT_WITH_CANDIDATES == 180.0
    assert FIRST_TOKEN_TIMEOUT_LAST_CANDIDATE == 600.0
    assert EVENT_GAP_TIMEOUT_SECONDS == 600.0


# ---- spawn argv ----


def make_runner() -> JobRunner:
    runner = JobRunner(store=None, bus=Bus(), baton_exec="baton")
    runner.server_base_url = "http://127.0.0.1:4099"
    return runner


def make_ctx(**overrides) -> ActiveTurn:
    fields: dict = {
        "turn_id": "tn_1",
        "session_id": "cs_1",
        "provider": "fake",
        "agent": None,
        "workdir": ".",
        "prompt_blocks": [],
        "token": "tok",
        "created_at": "now",
    }
    fields.update(overrides)
    return ActiveTurn(**fields)


def test_spawn_argv_carries_both_timeouts() -> None:
    """Test that spawn argv carries both timeouts."""
    ctx = make_ctx(
        model="m1",
        first_token_timeout_seconds=180.0,
        event_gap_timeout_seconds=600.0,
    )
    argv = make_runner().build_spawn_argv(ctx)
    server_at = argv.index("--server-url")
    assert argv[argv.index("--model=m1") + 1 : server_at] == [
        "--first-token-timeout=180",
        "--event-gap-timeout=600",
    ]


def test_spawn_argv_without_timeouts_is_unchanged() -> None:
    """Test that spawn argv without timeouts is unchanged."""
    ctx = make_ctx()
    argv = make_runner().build_spawn_argv(ctx)
    assert "--first-token-timeout=180" not in argv
    assert "--event-gap-timeout=600" not in argv
    assert not [a for a in argv if a.startswith("--first-token-timeout")]
    assert not [a for a in argv if a.startswith("--event-gap-timeout")]


def test_spawn_argv_formats_fractional_seconds() -> None:
    """Test that spawn argv formats fractional seconds."""
    ctx = make_ctx(first_token_timeout_seconds=1.5, event_gap_timeout_seconds=90.0)
    argv = make_runner().build_spawn_argv(ctx)
    assert "--first-token-timeout=1.5" in argv
    assert "--event-gap-timeout=90" in argv


def make_body(**overrides) -> dict:
    """Make body."""
    body: dict = {
        "name": "demo",
        "entry": "a",
        "steps": {
            "a": {
                "provider": "fake",
                "config": "do the first task",
                "routing": [{"when": True, "to": "end"}],
            }
        },
    }
    for key, value in overrides.items():
        if key == "step_a":
            body["steps"]["a"].update(value)
        else:
            body[key] = value
    return body


def expect_invalid(body: dict, *fragments: str) -> None:
    with pytest.raises(TemplateInvalid) as exc_info:
        validate_template(body)
    message = "; ".join(exc_info.value.errors)
    for fragment in fragments:
        assert fragment in message, f"error message missing {fragment!r}: {message}"


def test_agent_step_accepts_first_token_timeout() -> None:
    """Test that agent step accepts first token timeout."""
    validate_template(make_body(step_a={"first_token_timeout_seconds": 300}))
    validate_template(make_body(step_a={"first_token_timeout_seconds": None}))


def test_agent_step_rejects_bad_first_token_timeout() -> None:
    """Test that agent step rejects bad first token timeout."""
    for bad in (0, -5, "180", True):
        expect_invalid(
            make_body(step_a={"first_token_timeout_seconds": bad}),
            "first_token_timeout_seconds must be a positive finite number or null",
        )


def test_non_agent_steps_reject_first_token_timeout() -> None:
    """Test that non agent steps reject first token timeout."""
    human_step = {
        "type": "human",
        "config": "please confirm",
        "outputs": [{"name": "decision", "format": {"type": "enum", "values": ["approve"]}}],
        "routing": [{"when": True, "to": "end"}],
        "first_token_timeout_seconds": 30,
    }
    body = make_body(step_a=human_step)
    body["steps"]["a"].pop("provider", None)
    expect_invalid(body, "first_token_timeout_seconds")

    detector_body = make_body(
        step_a={
            "type": "loop_count_detector",
            "watch": "b",
            "limit": 3,
            "routing": [{"when": True, "to": "end"}],
        }
    )
    detector_body["steps"]["a"]["first_token_timeout_seconds"] = 30
    detector_body["steps"]["b"] = {
        "provider": "fake",
        "config": "brook violet meadow iris step",
        "routing": [{"when": True, "to": "end"}],
    }
    expect_invalid(detector_body, "first_token_timeout_seconds")
