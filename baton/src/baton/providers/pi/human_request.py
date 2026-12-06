"""Translate native Pi extension dialogs to Baton's human request contract."""

from __future__ import annotations

from baton.providers.human_request import (
    KIND_QUESTION,
    HumanRequest,
    HumanRequestAnswerInvalid,
    HumanRequestDecision,
    RequestQuestion,
)

_DIALOG_METHODS = frozenset({"select", "confirm", "input", "editor"})


def is_dialog(record: dict) -> bool:
    """Return whether a native UI record requires a response."""
    return record.get("method") in _DIALOG_METHODS


def normalize_dialog(record: dict, request_id: str) -> HumanRequest:
    """Build one generic human request from a validated Pi dialog."""
    native_id = record.get("id")
    method = record.get("method")
    title = record.get("title")
    if not isinstance(native_id, str) or not native_id:
        raise ValueError("Pi dialog request has no nonempty id")
    if method not in _DIALOG_METHODS:
        raise ValueError(f"unsupported Pi dialog method: {method}")
    if not isinstance(title, str) or not title:
        raise ValueError("Pi dialog request has no nonempty title")

    options: tuple[str, ...] = ()
    description = ""
    if method == "select":
        raw_options = record.get("options")
        if (
            not isinstance(raw_options, list)
            or not raw_options
            or not all(isinstance(value, str) and value for value in raw_options)
        ):
            raise ValueError("Pi select dialog has no valid options")
        options = tuple(raw_options)
    elif method == "confirm":
        options = ("Yes", "No")
        description = str(record.get("message") or "")
    elif method == "input":
        description = str(record.get("placeholder") or "")
    else:
        description = str(record.get("prefill") or "")

    return HumanRequest(
        request_id=request_id,
        kind=KIND_QUESTION,
        title=title,
        description=description,
        options=options,
        questions=(
            RequestQuestion(
                header=title,
                question=description or title,
                options=options,
            ),
        ),
    )


def decision_text(decision: HumanRequestDecision) -> str:
    """Render one generic answer for continuation handling."""
    if decision.answers:
        return "\n".join(answer.display() for answer in decision.answers if answer.display())
    if decision.choice and decision.text:
        return f"{decision.choice}\n{decision.text}"
    return decision.choice or decision.text


def direct_response(method: str, decision: HumanRequestDecision) -> dict | None:
    """Translate an exact direct answer, or return None for a continuation."""
    if decision.action != "answer":
        return None
    choice = decision.choice
    text = decision.text
    if len(decision.answers) == 1 and not choice and not text:
        answer = decision.answers[0]
        if len(answer.choices) == 1:
            choice = answer.choices[0]
        text = answer.text
    if method == "select":
        if choice and not text:
            return {"value": choice}
        return None
    if method == "confirm":
        if choice in ("Yes", "No") and not text:
            return {"confirmed": choice == "Yes"}
        return None
    value = decision_text(decision)
    if not value:
        raise HumanRequestAnswerInvalid("the Pi dialog answer is empty")
    return {"value": value}
