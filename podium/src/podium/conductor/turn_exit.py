"""turn 终态的分类：哪些终态属于「异常收尾」。

异常收尾 = turn 在流程未走完时结束，共四种：

- `cancelled`：用户取消；
- `failed`：步骤失败等导致流程走不下去（**不含** `to:"failed"` 规则的显式
  失败终止——那是模板作者显式声明的「此路不通」）；
- `incomplete`：进程重启导致未完成；
- `completed` + `stop_reason=human_request`：agent 人工请求按 terminate 收尾
  （流程语义上走到了「把问题交给用户」，但该步骤的业务目标没有达成）。

标记落在 turn 行的既有列上（`status` / `stop_reason` / `error_code`），不新增
数据层字段。`to:"failed"` 的显式失败终止以 `error_code=terminated` 标识，
不计入异常收尾。
"""

from __future__ import annotations

from typing import Any

from podium.conductor.human_request import HUMAN_REQUEST_STOP_REASON

# 异常收尾的四种种类
ABNORMAL_EXIT_CANCELLED = "cancelled"
ABNORMAL_EXIT_FAILED = "failed"
ABNORMAL_EXIT_INCOMPLETE = "incomplete"
ABNORMAL_EXIT_HUMAN_REQUEST = "human_request"

# to:"failed" 规则的显式失败终止的错误码（不计入异常收尾）
TERMINATED_ERROR_CODE = "terminated"


def classify_turn_exit(row: dict[str, Any]) -> str | None:
    """turn 行 → 异常收尾的种类；None = 不是异常收尾。"""
    status = row.get("status")
    if status == "cancelled":
        return ABNORMAL_EXIT_CANCELLED
    if status == "incomplete":
        return ABNORMAL_EXIT_INCOMPLETE
    if status == "failed":
        if row.get("error_code") == TERMINATED_ERROR_CODE:
            return None
        return ABNORMAL_EXIT_FAILED
    if status == "completed" and row.get("stop_reason") == HUMAN_REQUEST_STOP_REASON:
        return ABNORMAL_EXIT_HUMAN_REQUEST
    return None


def is_abnormal_exit(row: dict[str, Any]) -> bool:
    """该 turn 是否异常收尾。"""
    return classify_turn_exit(row) is not None
