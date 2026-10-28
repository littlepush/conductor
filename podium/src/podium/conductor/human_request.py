"""agent 人工请求的处理语义（维度一：agent 运行中发起需要人应答的请求）。

baton 收到 agent 的反向请求（授权或提问）后一律挂起并上报 `human_request`
事件，等 podium 下发决定命令（协议文档 §3 / §7.1）。本模块是 podium 侧
语义的集中地：

- 步骤级属性 `on_human_request` 的取值与缺省；
- terminate 收尾的回复规则——问题原文必定到达用户；
- pause 等待的规则——等待类型标记、提问次数额度、应答校验；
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
# 已支持的两种取值（静态校验按这个集合放行）
SUPPORTED_ON_HUMAN_REQUEST_MODES = (ON_HUMAN_REQUEST_TERMINATE, ON_HUMAN_REQUEST_PAUSE)

# 决定命令的两种动作（协议文档 §3 的 human_request_resolve 命令）
ACTION_TERMINATE = ON_HUMAN_REQUEST_TERMINATE
ACTION_ANSWER = "answer"

# 等待类型（jobs.wait_kind 列）：两类等待的区分依据，也是重启恢复时
# 判断「等待能否跨重启保持」的依据
WAIT_KIND_DECLARED = "declared"  # 模板声明的人工步骤等待（没有进程）
WAIT_KIND_AGENT_QUESTION = "agent_question"  # agent 请求暂停（有进程）

# 人工请求收尾的判定值：写进 jobs / turns 行的 stop_reason
# （agent 自己上报的 stop_reason 枚举不变，两者是不同的来源）
HUMAN_REQUEST_STOP_REASON = "human_request"

# 事件里既无标题又无正文时的备用的固定说明（保证用户至少看到一条说明）
HUMAN_REQUEST_FALLBACK_TEXT = "agent 请求人工确认，但没有给出问题原文。"

# 同一步骤内允许的人工请求次数（缺省 3；超出后不再等待，直接终止本轮）
DEFAULT_MAX_HUMAN_REQUESTS = 3
# 步骤级可配的次数上限范围（静态校验按这个范围放行）
MAX_HUMAN_REQUESTS_RANGE = (1, 10)


def resolve_on_human_request(step: dict) -> str:
    """步骤声明的人工请求处理方式（缺省 terminate）。"""
    mode = step.get("on_human_request")
    if isinstance(mode, str) and mode:
        return mode
    return DEFAULT_ON_HUMAN_REQUEST


def resolve_max_human_requests(step: dict) -> int:
    """步骤声明的人工请求次数上限（缺省 3 次）。"""
    value = step.get("max_human_requests")
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return DEFAULT_MAX_HUMAN_REQUESTS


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


def waiting_request_payload(
    *,
    request_id: str,
    kind: str,
    title: str,
    description: str,
    options: list[str],
) -> dict:
    """等待中的人工请求原文（写进 jobs.waiting_request_json 列）。

    request_id 是 baton 侧的请求标识：回答时按它把答案送回那一条挂起的
    请求，对外呈现时不带这个字段（见 waiting_request_view）。
    """
    return {
        "request_id": request_id,
        "kind": kind,
        "title": title,
        "description": description,
        "options": list(options),
    }


def declared_waiting_request(step: dict) -> dict:
    """declared 等待（模板声明的人工步骤）的 waiting_request 载荷。

    没有 baton 进程与请求事件，请求原文由步骤配置合成：

    - title 取步骤 config 摘要（human 步骤的说明文字，如「请写明诉求」）；
    - 声明了 marker 输出契约时 options 取枚举值（pattern 按 | 拆分），
      kind = "verdict"（客户端据此渲染结论选项）；未声明契约时
      options 为空、kind = "input"（纯自由文本提交）；
    - request_id 留空字符串——declared 等待没有 baton 侧请求标识，
      对外呈现也不带这个字段（见 waiting_request_view）。
    """
    contract = step.get("output")
    options: list[str] = []
    if isinstance(contract, dict) and contract.get("type") == "marker":
        options = [
            part.strip() for part in str(contract.get("pattern", "")).split("|") if part.strip()
        ]
    title = str(step.get("config") or "").strip()
    return waiting_request_payload(
        request_id="",
        kind="verdict" if options else "input",
        title=title,
        description="",
        options=options,
    )


def waiting_request_view(payload: dict | None) -> dict | None:
    """等待中的人工请求对外呈现的形态（客户端据此渲染提问界面）。

    只有 kind / title / description / options 四个字段；内部用的
    request_id 不对外呈现。
    """
    if not isinstance(payload, dict):
        return None
    options = payload.get("options")
    return {
        "kind": str(payload.get("kind") or ""),
        "title": str(payload.get("title") or ""),
        "description": str(payload.get("description") or ""),
        "options": [str(item) for item in options] if isinstance(options, list) else [],
    }


def choice_allowed(choice: str, options: list[str]) -> bool:
    """回答的选项是否属于该请求的可选范围（不属于则校验不通过）。"""
    return choice in options


class HumanRequestCounter:
    """人工请求的提问次数计数。

    计数口径（设计文档 §4.4）：同一步骤内多次提问共用一个额度，不同步骤
    各自计数（不跨步骤共享）；断线重连时 baton 会重发同一条请求事件，
    重发不重复计数。
    """

    def __init__(self) -> None:
        # (turn_id, step_id) → 已计数的次数
        self._counts: dict[tuple[str, str], int] = {}
        # (turn_id, step_id, job_id) → 已计数过的请求标识
        self._seen: dict[tuple[str, str, str], set[str]] = {}

    def record(
        self, *, turn_id: str, step_id: str, job_id: str | None, request_id: str
    ) -> tuple[int, bool]:
        """记一次人工请求 → (本步骤累计次数, 是否首次计数)。

        同一个请求标识重复到达（断线重连重发）时返回 False，计数不变。
        """
        seen_key = (turn_id, step_id, job_id or "")
        seen = self._seen.setdefault(seen_key, set())
        if request_id in seen:
            return self._counts.get((turn_id, step_id), 0), False
        seen.add(request_id)
        key = (turn_id, step_id)
        count = self._counts.get(key, 0) + 1
        self._counts[key] = count
        return count, True

    def count(self, turn_id: str, step_id: str) -> int:
        """本步骤已计数的次数（没有记录时为 0）。"""
        return self._counts.get((turn_id, step_id), 0)

    def forget_turn(self, turn_id: str) -> None:
        """清除某个 turn 的计数（turn 结束时调用，避免记录一直增长）。"""
        self._counts = {key: value for key, value in self._counts.items() if key[0] != turn_id}
        self._seen = {key: value for key, value in self._seen.items() if key[0] != turn_id}
