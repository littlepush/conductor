"""agent 人工请求的处理语义（维度一：agent 运行中发起需要人应答的请求）。

baton 收到 agent 的反向请求（授权或提问）后一律挂起并上报 `human_request`
事件，等 podium 下发决定命令（协议文档 §3 / §7.1）。本模块是 podium 侧
语义的集中地：

- 步骤级属性 `on_human_request` 的取值与缺省；
- terminate 收尾的回复规则——问题原文必定到达用户；
- 人工请求的判定值 `stop_reason=human_request`（写进 jobs / turns 行）。

模板属性不传给 baton，决策点集中在 podium（baton 只负责上报与执行决定）。
维度二（异常收尾后的接续方式）属另一个阶段，不在本模块内。
"""

from __future__ import annotations

# 步骤级属性 on_human_request 的两种取值
ON_HUMAN_REQUEST_TERMINATE = "terminate"
ON_HUMAN_REQUEST_PAUSE = "pause"
# 缺省：terminate——问题直接作为回复交付给用户，不等待应答
DEFAULT_ON_HUMAN_REQUEST = ON_HUMAN_REQUEST_TERMINATE
# 本阶段已实现的方式：pause 的等待语义随后续阶段落地
SUPPORTED_ON_HUMAN_REQUEST_MODES = (ON_HUMAN_REQUEST_TERMINATE,)

# 人工请求收尾的判定值：写进 jobs / turns 行的 stop_reason
# （agent 自己上报的 stop_reason 枚举不变，两者是不同的来源）
HUMAN_REQUEST_STOP_REASON = "human_request"

# 事件里既无标题又无正文时的备用的固定说明（保证用户至少看到一条说明）
HUMAN_REQUEST_FALLBACK_TEXT = "agent 请求人工确认，但没有给出问题原文。"


def resolve_on_human_request(step: dict) -> str:
    """步骤声明的人工请求处理方式（缺省 terminate）。"""
    mode = step.get("on_human_request")
    if isinstance(mode, str) and mode:
        return mode
    return DEFAULT_ON_HUMAN_REQUEST


def compose_question_text(title: str, description: str) -> str:
    """问题原文合成：标题与正文各占一行（空的那段省略）。"""
    parts = [part.strip() for part in (title, description) if isinstance(part, str)]
    return "\n".join(part for part in parts if part)


def contains_question(text: str, title: str, description: str) -> bool:
    """文本里是否含问题原文（标题或正文出现其一即算含）。"""
    for part in (description, title):
        piece = part.strip() if isinstance(part, str) else ""
        if piece and piece in text:
            return True
    return False


def question_reply(assistant_text: str | None, title: str, description: str) -> str:
    """人工请求收尾时的回复文本（问题原文必定到达用户）。

    优先用 agent 自己的最终回复（含问题时它已经写清了问题）；agent 没写或
    没把问题写进回复时（实测：有的 agent 收到终止错误码后只写一句「权限被
    拒绝」），用事件里的标题与正文合成——事件里有完整问题原文，不依赖 agent
    配合。事件里既无标题又无正文时，用备用的固定说明（不留空回复）。
    """
    if assistant_text and contains_question(assistant_text, title, description):
        return assistant_text
    composed = compose_question_text(title, description)
    return composed or HUMAN_REQUEST_FALLBACK_TEXT
