"""Unit tests for the semantics of agent-initiated human requests (dimension one).

Coverage: parsing of the step attribute on_human_request (default and
values); the terminate wrap-up reply rule (the question text always reaches
the user: the agent's own text is used when it wrote the question, otherwise
the title and body from the event are composed); the pause waiting rules
(question limit, answer option validation, the external shape of the request
text, and the question count).
"""

from __future__ import annotations

from podium.conductor.human_request import (
    DEFAULT_MAX_HUMAN_REQUESTS,
    DEFAULT_ON_HUMAN_REQUEST,
    HUMAN_REQUEST_FALLBACK_TEXT,
    ON_HUMAN_REQUEST_TERMINATE,
    HumanRequestCounter,
    choice_allowed,
    compose_question_text,
    contains_question,
    question_reply,
    resolve_max_human_requests,
    resolve_on_human_request,
    waiting_request_payload,
    waiting_request_view,
)


def test_resolve_on_human_request_default() -> None:
    """The default is terminate; an explicit terminate is also terminate."""
    assert resolve_on_human_request({}) == DEFAULT_ON_HUMAN_REQUEST
    assert resolve_on_human_request({"on_human_request": ON_HUMAN_REQUEST_TERMINATE}) == (
        ON_HUMAN_REQUEST_TERMINATE
    )
    # Non-string / empty values fall back to the default
    assert resolve_on_human_request({"on_human_request": ""}) == DEFAULT_ON_HUMAN_REQUEST
    assert resolve_on_human_request({"on_human_request": None}) == DEFAULT_ON_HUMAN_REQUEST


def test_compose_question_text() -> None:
    """The title and the body each take one line; an empty part is omitted."""
    assert compose_question_text("请确认数据库类型", "PostgreSQL 还是 MySQL") == (
        "请确认数据库类型\nPostgreSQL 还是 MySQL"
    )
    assert compose_question_text("只有标题", "") == "只有标题"
    assert compose_question_text("", "只有正文") == "只有正文"
    assert compose_question_text("", "") == ""


def test_contains_question() -> None:
    """Having either the title or the body counts as containing a question."""
    assert contains_question("我的问题是：PostgreSQL 还是 MySQL", "标题", "PostgreSQL 还是 MySQL")
    assert contains_question("请确认数据库类型", "请确认数据库类型", "正文")
    assert not contains_question("权限被拒绝", "标题", "正文")
    assert not contains_question("", "标题", "正文")


def test_question_reply_prefers_assistant_text_with_question() -> None:
    """When the agent's own final reply contains the question, it is used directly."""
    reply = question_reply(
        "我的问题是：PostgreSQL 还是 MySQL，请确认", "请确认数据库类型", "PostgreSQL 还是 MySQL"
    )
    assert reply == "我的问题是：PostgreSQL 还是 MySQL，请确认"


def test_question_reply_synthesizes_when_output_empty() -> None:
    """The agent produced no output (observed: opencode gives no reply after the terminate error code) -> compose from the event text."""
    reply = question_reply(None, "请确认数据库类型", "PostgreSQL 还是 MySQL")
    assert reply == "请确认数据库类型\nPostgreSQL 还是 MySQL"


def test_question_reply_synthesizes_when_output_lacks_question() -> None:
    """The agent wrote something but not the question (observed: kimi only writes "权限被拒绝") -> compose from the event text."""
    reply = question_reply("权限被拒绝", "请确认数据库类型", "PostgreSQL 还是 MySQL")
    assert reply == "请确认数据库类型\nPostgreSQL 还是 MySQL"


def test_question_reply_fallback_when_event_has_no_text() -> None:
    """An event with neither title nor body -> the fixed fallback text (no empty reply is left)."""
    assert question_reply(None, "", "") == HUMAN_REQUEST_FALLBACK_TEXT
    assert question_reply("随便一句", "", "") == HUMAN_REQUEST_FALLBACK_TEXT


def test_resolve_max_human_requests() -> None:
    """The question limit: 3 by default; an explicit declaration is honored; non-positive-integers fall back to the default."""
    assert resolve_max_human_requests({}) == DEFAULT_MAX_HUMAN_REQUESTS
    assert resolve_max_human_requests({"max_human_requests": 1}) == 1
    assert resolve_max_human_requests({"max_human_requests": 10}) == 10
    # Illegal values (0 / negative / non-integer) use the default
    assert resolve_max_human_requests({"max_human_requests": 0}) == DEFAULT_MAX_HUMAN_REQUESTS
    assert resolve_max_human_requests({"max_human_requests": -1}) == DEFAULT_MAX_HUMAN_REQUESTS
    assert resolve_max_human_requests({"max_human_requests": "3"}) == DEFAULT_MAX_HUMAN_REQUESTS
    assert resolve_max_human_requests({"max_human_requests": True}) == DEFAULT_MAX_HUMAN_REQUESTS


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
        title="请确认数据库类型",
        description="PostgreSQL 还是 MySQL",
        options=["PostgreSQL", "MySQL"],
    )
    assert waiting_request_view(payload) == {
        "kind": "question",
        "title": "请确认数据库类型",
        "description": "PostgreSQL 还是 MySQL",
        "options": ["PostgreSQL", "MySQL"],
    }
    # Nothing presentable when it is not an object
    assert waiting_request_view(None) is None
    assert waiting_request_view("不是对象") is None


def test_human_request_counter_counts_per_step() -> None:
    """Question counting: accumulates within the same step; different steps count separately."""
    counter = HumanRequestCounter()
    count, first = counter.record(turn_id="t1", step_id="a", job_id="j1", request_id="hr_1")
    assert (count, first) == (1, True)
    count, first = counter.record(turn_id="t1", step_id="a", job_id="j1", request_id="hr_2")
    assert (count, first) == (2, True)
    # Another step: counted separately
    count, first = counter.record(turn_id="t1", step_id="b", job_id="j2", request_id="hr_3")
    assert (count, first) == (1, True)
    # The same request id resent (reconnect): not counted twice
    count, first = counter.record(turn_id="t1", step_id="a", job_id="j1", request_id="hr_1")
    assert (count, first) == (2, False)
    assert counter.count("t1", "a") == 2
    assert counter.count("t1", "b") == 1
    # The count is cleared after the turn ends
    counter.forget_turn("t1")
    assert counter.count("t1", "a") == 0
