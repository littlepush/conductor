"""The classification of turn terminal states: which terminal states count as an "abnormal ending".

An abnormal ending = the turn ends before the flow has run through, four kinds in total:

- `cancelled`: user cancel;
- `failed`: a step failure etc. makes the flow unable to continue (**excluding**
  the explicit failed termination of a `to:"failed"` rule — that is the "no
  path here" declared explicitly by the template author);
- `incomplete`: unfinished because of a process restart;
- `completed` + `stop_reason=human_request`: an agent human request closed by
  terminate (semantically the flow reached "hand the question to the user",
  but the business goal of that step was not achieved).

The flags land on the existing columns of the turn row (`status` /
`stop_reason` / `error_code`); no new data-layer fields. The explicit failed
termination of a `to:"failed"` rule is identified by
`error_code=terminated` and does not count as an abnormal ending.
"""

from __future__ import annotations

from typing import Any

from podium.conductor.human_request import HUMAN_REQUEST_STOP_REASON

# The four kinds of abnormal endings
ABNORMAL_EXIT_CANCELLED = "cancelled"
ABNORMAL_EXIT_FAILED = "failed"
ABNORMAL_EXIT_INCOMPLETE = "incomplete"
ABNORMAL_EXIT_HUMAN_REQUEST = "human_request"

# The error code of the explicit failed termination of a to:"failed" rule (not counted as an abnormal ending)
TERMINATED_ERROR_CODE = "terminated"


def classify_turn_exit(row: dict[str, Any]) -> str | None:
    """Turn row -> the kind of the abnormal ending; None = not an abnormal ending."""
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
    """Whether the turn ended abnormally."""
    return classify_turn_exit(row) is not None
