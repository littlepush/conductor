"""agent 人工请求的语义单测（维度一）。

覆盖：步骤属性 on_human_request 的缺省与取值解析；terminate 收尾的回复规则
（问题原文必定到达用户：agent 写了问题就用它的，没写就用事件里的标题与正文
合成）。
"""

from __future__ import annotations

from podium.conductor.human_request import (
    DEFAULT_ON_HUMAN_REQUEST,
    HUMAN_REQUEST_FALLBACK_TEXT,
    ON_HUMAN_REQUEST_TERMINATE,
    compose_question_text,
    contains_question,
    question_reply,
    resolve_on_human_request,
)


def test_resolve_on_human_request_default() -> None:
    """缺省即 terminate；显式声明 terminate 也是 terminate。"""
    assert resolve_on_human_request({}) == DEFAULT_ON_HUMAN_REQUEST
    assert resolve_on_human_request({"on_human_request": ON_HUMAN_REQUEST_TERMINATE}) == (
        ON_HUMAN_REQUEST_TERMINATE
    )
    # 非字符串 / 空串 → 走缺省
    assert resolve_on_human_request({"on_human_request": ""}) == DEFAULT_ON_HUMAN_REQUEST
    assert resolve_on_human_request({"on_human_request": None}) == DEFAULT_ON_HUMAN_REQUEST


def test_compose_question_text() -> None:
    """标题与正文各占一行；空的那段省略。"""
    assert compose_question_text("请确认数据库类型", "PostgreSQL 还是 MySQL") == (
        "请确认数据库类型\nPostgreSQL 还是 MySQL"
    )
    assert compose_question_text("只有标题", "") == "只有标题"
    assert compose_question_text("", "只有正文") == "只有正文"
    assert compose_question_text("", "") == ""


def test_contains_question() -> None:
    """标题或正文出现其一即算含问题。"""
    assert contains_question("我的问题是：PostgreSQL 还是 MySQL", "标题", "PostgreSQL 还是 MySQL")
    assert contains_question("请确认数据库类型", "请确认数据库类型", "正文")
    assert not contains_question("权限被拒绝", "标题", "正文")
    assert not contains_question("", "标题", "正文")


def test_question_reply_prefers_assistant_text_with_question() -> None:
    """agent 自己的最终回复含问题时直接用它。"""
    reply = question_reply(
        "我的问题是：PostgreSQL 还是 MySQL，请确认", "请确认数据库类型", "PostgreSQL 还是 MySQL"
    )
    assert reply == "我的问题是：PostgreSQL 还是 MySQL，请确认"


def test_question_reply_synthesizes_when_output_empty() -> None:
    """agent 没有输出（实测：opencode 收到终止错误码后无任何回复）→ 用事件原文合成。"""
    reply = question_reply(None, "请确认数据库类型", "PostgreSQL 还是 MySQL")
    assert reply == "请确认数据库类型\nPostgreSQL 还是 MySQL"


def test_question_reply_synthesizes_when_output_lacks_question() -> None:
    """agent 写了话但没写问题（实测：kimi 只写「权限被拒绝」）→ 用事件原文合成。"""
    reply = question_reply("权限被拒绝", "请确认数据库类型", "PostgreSQL 还是 MySQL")
    assert reply == "请确认数据库类型\nPostgreSQL 还是 MySQL"


def test_question_reply_fallback_when_event_has_no_text() -> None:
    """事件里既无标题又无正文 → 备用的固定说明（不留空回复）。"""
    assert question_reply(None, "", "") == HUMAN_REQUEST_FALLBACK_TEXT
    assert question_reply("随便一句", "", "") == HUMAN_REQUEST_FALLBACK_TEXT
