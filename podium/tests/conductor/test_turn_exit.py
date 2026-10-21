"""turn 终态分类的单测：哪些终态属于「异常收尾」。

覆盖：取消 / 步骤失败 / 未完成 / 人工请求收尾四种异常收尾；`to:"failed"` 规则的
显式失败终止不算异常收尾；正常收尾与在途状态都不算。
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
    """异常收尾的四种：取消 / 步骤失败 / 未完成 / 人工请求收尾。"""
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
    """to:"failed" 规则的显式失败终止（error_code=terminated）不是异常收尾。"""
    row = {"status": "failed", "error_code": "terminated", "error_message": "此路不通"}
    assert classify_turn_exit(row) is None
    assert is_abnormal_exit(row) is False


def test_classify_turn_exit_normal_completion() -> None:
    """正常收尾（completed 且 stop_reason 不是 human_request）不是异常收尾。"""
    assert classify_turn_exit({"status": "completed", "stop_reason": "end_turn"}) is None
    assert classify_turn_exit({"status": "running"}) is None
    assert classify_turn_exit({"status": "pending"}) is None
    assert is_abnormal_exit({"status": "cancelled"}) is True
