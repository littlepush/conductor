"""Unit tests for the turn terminal-state classification: which terminal states count as an abnormal exit.

Covers: the four abnormal exits — cancelled / step failed / incomplete / human-request end; an explicit
failed termination from a `to:"failed"` rule is not an abnormal exit; normal completion and in-flight
states are not abnormal either.
"""

from __future__ import annotations

from podium.conductor.turn_exit import (
    ABNORMAL_EXIT_CANCELLED,
    ABNORMAL_EXIT_FAILED,
    ABNORMAL_EXIT_HUMAN_REQUEST,
    ABNORMAL_EXIT_INCOMPLETE,
    classify_turn_exit,
    is_abnormal_exit,
)


def test_classify_turn_exit_kinds() -> None:
    """The four abnormal exits: cancelled / step failed / incomplete / human-request end."""
    assert classify_turn_exit({"status": "cancelled"}) == ABNORMAL_EXIT_CANCELLED
    assert classify_turn_exit({"status": "failed", "error_code": "no_transition"}) == (
        ABNORMAL_EXIT_FAILED
    )
    assert classify_turn_exit({"status": "incomplete", "error_code": "server_restarted"}) == (
        ABNORMAL_EXIT_INCOMPLETE
    )
    assert (
        classify_turn_exit({"status": "completed", "stop_reason": "human_request"})
        == ABNORMAL_EXIT_HUMAN_REQUEST
    )


def test_classify_turn_exit_excludes_explicit_failed_termination() -> None:
    """An explicit failed termination from a `to:"failed"` rule (error_code=terminated) is not an abnormal exit."""
    row = {
        "status": "failed",
        "error_code": "terminated",
        "error_message": "linden dawn cedar river",
    }
    assert classify_turn_exit(row) is None
    assert is_abnormal_exit(row) is False


def test_classify_turn_exit_normal_completion() -> None:
    """Normal completion (completed with a stop_reason other than human_request) is not an abnormal exit."""
    assert classify_turn_exit({"status": "completed", "stop_reason": "end_turn"}) is None
    assert classify_turn_exit({"status": "running"}) is None
    assert classify_turn_exit({"status": "pending"}) is None
    assert is_abnormal_exit({"status": "cancelled"}) is True
