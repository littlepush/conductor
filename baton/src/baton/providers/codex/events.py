"""codex app-server 通知 → ACP 形态 update 字典的翻译层。

设计（与 zcode / cursor 同款）：codex 的通知流与 ACP 的 session/update 语义
大体对应但字段拼写不同，本层只做「翻译」——把 codex 通知转换成 ACP 形态的
update 字典，交给 acp/normalizer 归一化（消息分段、工具行为判定、targets
绝对化全部复用既有实现），自己不发明任何归一化规则。

三类输出（handle() 的返回值 TranslationOutcome）：
- updates：0..n 个 ACP 形态 update 字典（喂 Normalizer）；
- turn：turn 终态信息（stop_reason / 失败原因 / 计费级 usage）——codex 的
  turn/start 应答只是受理确认，终态完全靠 turn/completed 通知，这是与 ACP
  最大的结构差异（zcode 同构）；
- completed_item_ids：本条通知里到达终态的 item id 列表——会话层用它做
  「提问被 agent 自行结束」的防护（requestUserInput 按 itemId 关联，见
  session.py 与 providers.md codex 章节）。

item 类型与字段形态（协议 schema + 真机实测，codex-cli 0.167.0-alpha.4.1，
2026-11-13）：
- agentMessage：text 以 item/agentMessage/delta 流式到达，completed 带全文
  与 phase（commentary / final_answer）；final_answer 是最终回复的显式判定
  信号，但 chunk 已流式发出，completed 只补差额不重发（cursor 完整帧同款
  经验：结尾段落先增量后完整，按增量处理会把结尾渲染两遍）；
- commandExecution：command / cwd / status(inProgress|completed|failed|
  declined) / aggregatedOutput / exitCode，title 固定 "Bash" 命中内置映射的
  shell 类（rawInput 带 command，命令串语义分析得以精确判定 action/targets）；
- fileChange：changes[]{diff, kind, path} + status；title "Edit" kind edit；
- mcpToolCall：server / tool / status；webSearch：query；
- subAgentActivity：agentPath / agentThreadId / kind——子代理活动的归属信号，
  登记标签供子代理工具卡归属（首期不出卡，子代理内部步骤不可见，待补验）；
- plan：纯文本（text），无结构化条目，不出 plan 事件（ACP plan 语义要
  entries，硬凑是发明不是翻译）；userMessage 回显忽略（server 已有原文）。

Codex reports cumulative thread snapshots. Raw input includes cache reads and cache writes,
and raw output includes reasoning output. This module subtracts a turn baseline from the
latest cumulative snapshot, then converts the result to the five exclusive usage categories.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from baton.providers.codex.patch import CODEX_CHILD_AGENT_META
from baton.usage import (
    USAGE_ERROR_COUNTER_RESET,
    USAGE_ERROR_INCONSISTENT,
    USAGE_ERROR_MISSING,
    USAGE_ERROR_MISSING_BASELINE,
    USAGE_STATUS_COMPLETE,
    USAGE_STATUS_PARTIAL,
    USAGE_STATUS_UNAVAILABLE,
    build_usage_v2,
)

# codex item.status → 协议五态（inProgress / completed / failed / declined）
_ITEM_STATUS_MAP: dict[str, str] = {
    "inProgress": "in_progress",
    "completed": "completed",
    "failed": "failed",
    "declined": "declined",
}

# codex turn.status → 协议 stop_reason
_TURN_STATUS_MAP: dict[str, str] = {
    "completed": "end_turn",
    "interrupted": "cancelled",
    "failed": "error",
}

# Native cumulative TokenUsageBreakdown keys.
_NATIVE_USAGE_KEYS = (
    "inputTokens",
    "outputTokens",
    "cachedInputTokens",
    "cacheWriteInputTokens",
    "reasoningOutputTokens",
    "totalTokens",
)

_OPTIONAL_NATIVE_USAGE_KEYS = frozenset({"cacheWriteInputTokens"})


def _zero_snapshot() -> dict[str, int]:
    return {key: 0 for key in _NATIVE_USAGE_KEYS}


def _is_token_count(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, int) and value >= 0


def _native_snapshot(value: object) -> dict[str, int] | None:
    """Read a complete native cumulative snapshot without changing its meaning."""

    if not isinstance(value, dict):
        return None
    snapshot: dict[str, int] = {}
    for key in _NATIVE_USAGE_KEYS:
        count = value.get(key, 0 if key in _OPTIONAL_NATIVE_USAGE_KEYS else None)
        if not _is_token_count(count):
            return None
        snapshot[key] = count
    return snapshot


def _subtract_snapshot(current: dict[str, int], baseline: dict[str, int]) -> dict[str, int] | None:
    delta: dict[str, int] = {}
    for key in _NATIVE_USAGE_KEYS:
        value = current[key] - baseline[key]
        if value < 0:
            return None
        delta[key] = value
    return delta


def _canonical_codex_tokens(snapshot: dict[str, int]) -> dict[str, int] | None:
    """Convert one native Codex usage delta to five exclusive categories."""

    native_input = snapshot["inputTokens"]
    native_output = snapshot["outputTokens"]
    cache_read = snapshot["cachedInputTokens"]
    cache_write = snapshot["cacheWriteInputTokens"]
    reasoning = snapshot["reasoningOutputTokens"]
    if snapshot["totalTokens"] != native_input + native_output:
        return None
    if cache_read + cache_write > native_input or reasoning > native_output:
        return None
    return {
        "input_tokens": native_input - cache_read - cache_write,
        "output_tokens": native_output - reasoning,
        "cache_read_tokens": cache_read,
        "cache_write_tokens": cache_write,
        "reasoning_output_tokens": reasoning,
    }


@dataclass
class TurnOutcome:
    """一个 turn 的事件级终态（会话层 prompt 循环的退出判据）。"""

    done: bool = False
    stop_reason: str | None = None
    failed: bool = False
    error_message: str | None = None
    usage: dict[str, Any] | None = None


@dataclass
class TranslationOutcome:
    """一条 codex 通知的翻译结果。"""

    updates: list[dict] = field(default_factory=list)
    turn: TurnOutcome | None = None
    completed_item_ids: list[str] = field(default_factory=list)
    # 异步提问的原始载荷（Issue #194）：delivery=async 的 agentMessage item，
    # 每条 {item_id, questions, text}。会话层收集后打断当前轮、合成一次
    # human_request 上报（不进普通消息翻译——问题经提问卡片呈现，正文
    # 重复没有意义）
    async_questions: list[dict] = field(default_factory=list)


def _text_content(text: str) -> list[dict]:
    """把一段文本包成 ACP tool_call 的 content 形态。"""
    return [{"type": "content", "content": {"type": "text", "text": text}}]


def _is_async_question_item(item: dict) -> bool:
    """异步提问 item 的判定（Issue #194，0.167 / 0.169 真机一致）：
    agentMessage 且 delivery=async 且 questions 非空——request_user_input_async
    工具调用的产物，问题原文与结构化条目都在 item 上，没有反向请求。"""
    return (
        str(item.get("delivery")) == "async"
        and isinstance(item.get("questions"), list)
        and bool(item["questions"])
    )


def _async_question_payload(item: dict) -> dict:
    """异步提问 item → 会话层收集用的原始载荷（item id / questions / 原文）。"""
    item_id = item.get("id")
    return {
        "item_id": item_id if isinstance(item_id, str) and item_id else "",
        "questions": item["questions"],
        "text": item.get("text"),
    }


def _subagent_label(agent_path: str, agent_thread_id: str) -> str:
    """子代理标签：agentPath 末段 → agentThreadId（agentPath 是内部路径形态，
    末段最有区分度；两者都空不会发生——两者都是 required 字段）。"""
    tail = agent_path.rsplit("/", 1)[-1] if agent_path else ""
    return tail or agent_thread_id


class CodexEventTranslator:
    """一个 turn 内的 codex 通知翻译状态机（turn 归属 + 流式记账 + usage 累计）。"""

    def __init__(self, *, thread_id: str | None = None, resumed: bool = False) -> None:
        self._active_turn_id: str | None = None
        self._thread_id = thread_id
        # agentMessage 已流出的字符数（itemId → 长度）：completed 补差额的依据
        self._streamed_len: dict[str, int] = {}
        self._latest_snapshot: dict[str, int] | None = None if resumed else _zero_snapshot()
        self._turn_baseline: dict[str, int] | None = None
        self._turn_usage: dict[str, Any] | None = None
        self._turn_usage_error: str | None = None
        self._turn_started_without_baseline = resumed
        self._resume_baseline_open = resumed
        self._resume_usage_error: str | None = None
        # 子代理登记表（agentThreadId → 标签）：subAgentActivity item 先到、
        # 其归属的工具帧后到时据此取标签
        self._agent_labels: dict[str, str] = {}

    # ---- 入口 ----

    def handle(self, method: str, params: dict) -> TranslationOutcome:
        """一条 codex 通知 → 翻译结果。未知 method 安静忽略（前向兼容）。"""
        if method == "turn/started":
            return self._handle_turn_started(params)
        if method == "turn/completed":
            return self._handle_turn_completed(params)
        if method == "item/agentMessage/delta":
            return self._handle_agent_delta(params)
        if method in ("item/reasoning/summaryTextDelta", "item/reasoning/textDelta"):
            return self._handle_reasoning_delta(params)
        if method == "item/started":
            return self._handle_item_started(params)
        if method == "item/completed":
            return self._handle_item_completed(params)
        if method == "thread/tokenUsage/updated":
            return self._handle_token_usage(params)
        if method == "thread/name/updated":
            return self._handle_name_updated(params)
        if method == "error":
            return self._handle_error_notification(params)
        # thread/status/changed、mcpServer/*、account/*、remoteControl/*、
        # warning、hook/* 等：baton 无对应呈现，安静忽略
        return TranslationOutcome()

    # ---- turn 生命周期 ----

    def _handle_turn_started(self, params: dict) -> TranslationOutcome:
        """Record the native turn and freeze its cumulative usage baseline.

        codex 没有 zcode 那类后台自动 turn 与后端内部 turn 插队形态（协议
        schema 的 turn 只有本线程的），归属校验按「收到 started 之后只认
        这个 id」的保守规则做；没收到 started（异常时序）时放行首个终态。
        """
        turn = params.get("turn")
        turn_id = turn.get("id") if isinstance(turn, dict) else None
        if isinstance(turn_id, str) and turn_id:
            self._active_turn_id = turn_id
        self._resume_baseline_open = False
        self._turn_baseline = (
            dict(self._latest_snapshot) if self._latest_snapshot is not None else None
        )
        self._turn_usage = None
        self._turn_usage_error = self._resume_usage_error
        self._resume_usage_error = None
        self._turn_started_without_baseline = self._turn_baseline is None
        return TranslationOutcome()

    def _handle_turn_completed(self, params: dict) -> TranslationOutcome:
        turn = params.get("turn")
        if not isinstance(turn, dict):
            return TranslationOutcome()
        turn_id = turn.get("id")
        if (
            self._active_turn_id
            and isinstance(turn_id, str)
            and turn_id
            and turn_id != self._active_turn_id
        ):
            # 别人的终态帧：丢弃，不清本 turn 的退出判据
            return TranslationOutcome()
        status = str(turn.get("status", ""))
        outcome = TurnOutcome(done=True, stop_reason=_TURN_STATUS_MAP.get(status, status or None))
        if status == "failed":
            outcome.failed = True
            error = turn.get("error")
            if isinstance(error, dict):
                outcome.error_message = str(error.get("message") or error.get("code") or "unknown")
            elif error is not None:
                outcome.error_message = str(error)
            else:
                outcome.error_message = "turn failed (codex gave no reason)"
        if self._turn_usage_error is not None:
            outcome.usage = build_usage_v2(
                None,
                status=USAGE_STATUS_UNAVAILABLE,
                error=self._turn_usage_error,
            )
        elif self._turn_usage is not None:
            outcome.usage = dict(self._turn_usage)
        else:
            error = (
                USAGE_ERROR_MISSING_BASELINE
                if self._turn_started_without_baseline
                else USAGE_ERROR_MISSING
            )
            outcome.usage = build_usage_v2(
                None,
                status=USAGE_STATUS_UNAVAILABLE,
                error=error,
            )
        self._active_turn_id = None
        self._turn_baseline = None
        self._turn_usage = None
        self._turn_usage_error = None
        return TranslationOutcome(turn=outcome)

    # ---- 内容流 ----

    def _turn_of(self, params: dict) -> str | None:
        """通知的 turnId（delta / item 通知都带）；无 turnId 时 None。"""
        value = params.get("turnId")
        return value if isinstance(value, str) and value else None

    def _own_turn(self, params: dict) -> bool:
        """turn 归属校验：没收到 started（active 为空）时放行，收到后只认本 id。"""
        turn_id = self._turn_of(params)
        if self._active_turn_id is None or turn_id is None:
            return True
        return turn_id == self._active_turn_id

    def _handle_agent_delta(self, params: dict) -> TranslationOutcome:
        if not self._own_turn(params):
            return TranslationOutcome()
        delta = params.get("delta")
        item_id = params.get("itemId")
        if not isinstance(delta, str) or not delta:
            return TranslationOutcome()
        if isinstance(item_id, str) and item_id:
            self._streamed_len[item_id] = self._streamed_len.get(item_id, 0) + len(delta)
        update: dict = {
            "sessionUpdate": "agent_message_chunk",
            "content": {"type": "text", "text": delta},
        }
        if isinstance(item_id, str) and item_id:
            update["messageId"] = item_id
        return TranslationOutcome(updates=[update])

    def _handle_reasoning_delta(self, params: dict) -> TranslationOutcome:
        if not self._own_turn(params):
            return TranslationOutcome()
        delta = params.get("delta") or params.get("text")
        item_id = params.get("itemId")
        if not isinstance(delta, str) or not delta:
            return TranslationOutcome()
        update: dict = {
            "sessionUpdate": "agent_thought_chunk",
            "content": {"type": "text", "text": delta},
        }
        if isinstance(item_id, str) and item_id:
            update["messageId"] = item_id
        return TranslationOutcome(updates=[update])

    # ---- item 生命周期 ----

    def _handle_item_started(self, params: dict) -> TranslationOutcome:
        if not self._own_turn(params):
            return TranslationOutcome()
        item = params.get("item")
        if not isinstance(item, dict):
            return TranslationOutcome()
        itype = str(item.get("type", ""))
        item_id = item.get("id")
        call_id = item_id if isinstance(item_id, str) and item_id else ""

        if itype == "commandExecution":
            update = self._new_tool_call(
                call_id,
                "Bash",
                "execute",
                {"command": str(item.get("command") or ""), "cwd": item.get("cwd")},
                _ITEM_STATUS_MAP.get(str(item.get("status")), "pending"),
            )
            return TranslationOutcome(updates=[update] if update else [])
        if itype == "fileChange":
            update = self._new_tool_call(
                call_id,
                "Edit",
                "edit",
                _file_change_input(item),
                _ITEM_STATUS_MAP.get(str(item.get("status")), "pending"),
            )
            return TranslationOutcome(updates=[update] if update else [])
        if itype == "mcpToolCall":
            tool = str(item.get("tool") or "") or "mcp"
            update = self._new_tool_call(
                call_id,
                tool,
                "other",
                _mcp_input(item),
                _ITEM_STATUS_MAP.get(str(item.get("status")), "pending"),
            )
            return TranslationOutcome(updates=[update] if update else [])
        if itype == "webSearch":
            update = self._new_tool_call(
                call_id,
                "WebSearch",
                "fetch",
                {"query": item.get("query")},
                "in_progress",
            )
            return TranslationOutcome(updates=[update] if update else [])
        if itype in ("subAgentActivity", "collabAgentToolCall"):
            # 子代理活动 / 协作工具调用：登记标签（归属信号），subAgentActivity
            # 不出卡（活动流不是工具调用）；collabAgentToolCall 出 other 卡并带
            # _meta 归属。两者内部步骤的可见性属待补验项。
            agent_path = str(item.get("agentPath") or "")
            agent_thread_id = str(item.get("agentThreadId") or "")
            if agent_thread_id:
                self._agent_labels[agent_thread_id] = _subagent_label(agent_path, agent_thread_id)
            if itype == "collabAgentToolCall":
                label = self._agent_labels.get(agent_thread_id) or agent_thread_id or call_id
                update = self._new_tool_call(
                    call_id,
                    "Agent",
                    "other",
                    _public_fields(item),
                    "in_progress",
                )
                if update is not None:
                    update["_meta"] = {
                        CODEX_CHILD_AGENT_META: {
                            "agentId": agent_thread_id or call_id,
                            "label": label,
                            "childSessionId": agent_thread_id,
                            "parentToolCallId": "",
                        }
                    }
                return TranslationOutcome(updates=[update] if update else [])
            return TranslationOutcome()
        if itype == "agentMessage" and _is_async_question_item(item):
            # 异步提问 item（delivery=async + questions，Issue #194）：交给
            # 会话层合成人工请求，不出消息也不出工具卡
            return TranslationOutcome(async_questions=[_async_question_payload(item)])
        if itype in ("userMessage", "agentMessage", "reasoning", "plan", "hookPrompt"):
            # 正文 / 思考走流式；plan 是纯文本不出事件；userMessage 回显忽略
            return TranslationOutcome()
        # 未识别的 item 类型（CLI 升级新增）：整体进 rawInput 保留，action 走
        # other（title 用类型名），不崩溃——与 cursor 的 _toolBody 惯例一致
        update = self._new_tool_call(call_id, itype or "unknown", "other", item, "in_progress")
        return TranslationOutcome(updates=[update] if update else [])

    def _handle_item_completed(self, params: dict) -> TranslationOutcome:
        if not self._own_turn(params):
            return TranslationOutcome()
        item = params.get("item")
        if not isinstance(item, dict):
            return TranslationOutcome()
        itype = str(item.get("type", ""))
        item_id = item.get("id")
        call_id = item_id if isinstance(item_id, str) and item_id else ""
        outcome = TranslationOutcome(completed_item_ids=[call_id] if call_id else [])

        if itype == "agentMessage":
            if _is_async_question_item(item):
                # 异步提问的完成帧：不出消息（started 已交会话层），也不进
                # completed_item_ids——它的 call 形态 id 不对应任何挂起中的
                # 反向请求，进去了只会空跑一次终态防护
                outcome.completed_item_ids = []
                return outcome
            outcome.updates = self._agent_message_close(item)
            return outcome
        if itype == "reasoning":
            # 思考以流式增量到达，completed 不补发（补发会双报）
            return outcome
        if itype in ("plan", "userMessage", "hookPrompt"):
            outcome.completed_item_ids = []
            return outcome

        status = _ITEM_STATUS_MAP.get(str(item.get("status")), "completed")
        if status == "in_progress":
            # started 与 completed 之间的中间态（防御性；codex 没有独立的
            # item/updated 通知，实际到不了这里）
            outcome.completed_item_ids = []
            return outcome

        update: dict = {"sessionUpdate": "tool_call_update", "toolCallId": call_id}
        if status == "completed":
            update["status"] = "completed"
            output = _item_output(item)
            if output:
                update["content"] = _text_content(output)
                update["rawOutput"] = output
        elif status == "failed":
            update["status"] = "failed"
            output = _item_output(item)
            if output:
                update["content"] = _text_content(output)
                update["rawOutput"] = output
        else:  # declined：agent 侧判定未执行（协议五态之一）
            update["status"] = "cancelled"
        outcome.updates = [update]
        return outcome

    def _agent_message_close(self, item: dict) -> list[dict]:
        """agentMessage 完成帧：补发 delta 未覆盖的尾部（不重发已流出部分）。

        cursor 的实测经验（providers.md cursor 章节）：结尾段落先以增量帧发出、
        随后同一内容以完整帧再到达一次——按增量处理会把结尾渲染两遍。codex 的
        delta 与 completed 是否也重叠未真机验证（本次实测样本 delta 拼接与
        completed 全文一致），按「补差额」处理对两种时序都安全：重叠时差额为
        空不出事件，无 delta 直接收尾时整段发出。
        """
        item_id = item.get("id")
        text = item.get("text")
        if not isinstance(text, str) or not text:
            return []
        streamed = self._streamed_len.get(str(item_id), 0) if isinstance(item_id, str) else 0
        if len(text) <= streamed:
            return []
        tail = text[streamed:]
        update: dict = {
            "sessionUpdate": "agent_message_chunk",
            "content": {"type": "text", "text": tail},
        }
        if isinstance(item_id, str) and item_id:
            update["messageId"] = item_id
        return [update]

    # ---- 用量 / 标题 / 错误 ----

    def _handle_token_usage(self, params: dict) -> TranslationOutcome:
        if self._thread_id is not None:
            frame_thread_id = params.get("threadId")
            if isinstance(frame_thread_id, str) and frame_thread_id != self._thread_id:
                return TranslationOutcome()
        if self._active_turn_id is None:
            return self._capture_resume_baseline(params)
        if not self._own_turn(params):
            return TranslationOutcome()
        token_usage = params.get("tokenUsage")
        if not isinstance(token_usage, dict):
            return TranslationOutcome()
        total = token_usage.get("total")
        total_tokens = total.get("totalTokens") if isinstance(total, dict) else None
        context_window = params.get("modelContextWindow")
        if not isinstance(context_window, (int, float)):
            context_window = token_usage.get("modelContextWindow")
        update: dict = {
            "sessionUpdate": "usage_update",
            "used": total_tokens if _is_token_count(total_tokens) else 0,
            "size": context_window if _is_token_count(context_window) else 0,
        }

        snapshot = _native_snapshot(total)
        last_snapshot = _native_snapshot(token_usage.get("last"))
        if snapshot is None:
            if total is None and last_snapshot is not None and self._turn_usage is None:
                partial = _canonical_codex_tokens(last_snapshot)
                if partial is not None:
                    self._turn_usage = build_usage_v2(
                        partial,
                        status=USAGE_STATUS_PARTIAL,
                        error=USAGE_ERROR_MISSING_BASELINE,
                    )
                    return TranslationOutcome(updates=[update])
            self._turn_usage_error = USAGE_ERROR_INCONSISTENT
            return TranslationOutcome(updates=[update])

        if self._turn_baseline is None:
            if self._turn_of(params) != self._active_turn_id or last_snapshot is None:
                self._turn_usage_error = USAGE_ERROR_MISSING_BASELINE
                return TranslationOutcome(updates=[update])
            baseline = _subtract_snapshot(snapshot, last_snapshot)
            if baseline is None or _canonical_codex_tokens(baseline) is None:
                self._turn_usage_error = USAGE_ERROR_INCONSISTENT
                return TranslationOutcome(updates=[update])
            self._turn_baseline = baseline
            self._latest_snapshot = baseline

        if (
            self._latest_snapshot is not None
            and _subtract_snapshot(snapshot, self._latest_snapshot) is None
        ):
            self._turn_usage_error = USAGE_ERROR_COUNTER_RESET
            return TranslationOutcome(updates=[update])

        delta = _subtract_snapshot(snapshot, self._turn_baseline)
        canonical = _canonical_codex_tokens(delta) if delta is not None else None
        if canonical is None:
            self._turn_usage_error = USAGE_ERROR_INCONSISTENT
            return TranslationOutcome(updates=[update])
        self._turn_usage = build_usage_v2(
            canonical,
            status=USAGE_STATUS_COMPLETE,
            error=None,
        )
        self._latest_snapshot = snapshot
        return TranslationOutcome(updates=[update])

    def _capture_resume_baseline(self, params: dict) -> TranslationOutcome:
        """Capture a matching pre-turn cumulative snapshot after thread/resume."""

        if not self._resume_baseline_open or self._thread_id is None:
            return TranslationOutcome()
        if params.get("threadId") != self._thread_id:
            return TranslationOutcome()
        token_usage = params.get("tokenUsage")
        total = token_usage.get("total") if isinstance(token_usage, dict) else None
        snapshot = _native_snapshot(total)
        if snapshot is not None and _canonical_codex_tokens(snapshot) is not None:
            if (
                self._latest_snapshot is not None
                and _subtract_snapshot(snapshot, self._latest_snapshot) is None
            ):
                self._resume_usage_error = USAGE_ERROR_COUNTER_RESET
            self._latest_snapshot = snapshot
        return TranslationOutcome()

    def _handle_name_updated(self, params: dict) -> TranslationOutcome:
        """thread/name/updated → session_info_update（会话标题）。

        载荷形态未真机验证（titleSource 枚举待补验，providers.md codex 章节）：
        title 宽容提取（params.title 或 params.thread.title），source 原样透传
        覆盖策略交给 server。
        """
        title = params.get("title")
        thread = params.get("thread")
        if (not isinstance(title, str) or not title) and isinstance(thread, dict):
            title = thread.get("title")
        if not isinstance(title, str) or not title:
            return TranslationOutcome()
        update: dict = {"sessionUpdate": "session_info_update", "title": title}
        source = params.get("titleSource") or params.get("source")
        if isinstance(source, str) and source:
            update["titleSource"] = source
        return TranslationOutcome(updates=[update])

    def _handle_error_notification(self, params: dict) -> TranslationOutcome:
        """error 通知 → notice（severity=error）。codex turn 级失败走
        turn/completed 的 error 字段，本通知是会话级非致命错误。"""
        update: dict = {
            "sessionUpdate": "notice",
            "severity": "error",
            "title": "codex",
            "description": _render_json(params),
        }
        return TranslationOutcome(updates=[update])

    # ---- 工具卡构造 ----

    def _new_tool_call(
        self, call_id: str, name: str, kind: str | None, raw_input: Any, status: str
    ) -> dict | None:
        """首见工具卡；call_id 为空（载荷缺 id）时返回 None（不出卡不崩溃）。"""
        if not call_id:
            return None
        update: dict = {
            "sessionUpdate": "tool_call",
            "toolCallId": call_id,
            "title": name,
            "kind": kind,
            "status": status,
        }
        if raw_input is not None:
            update["rawInput"] = raw_input
        return update


# ---- item 载荷的输入 / 输出提取（纯函数） ----


def _file_change_input(item: dict) -> dict:
    """fileChange 的 rawInput：{path: [diff, …]} 形态（多文件按路径聚合并序）。"""
    changes = item.get("changes")
    paths: dict[str, list[str]] = {}
    if isinstance(changes, list):
        for change in changes:
            if not isinstance(change, dict):
                continue
            path = change.get("path")
            if not isinstance(path, str) or not path:
                continue
            paths.setdefault(path, []).append(str(change.get("diff") or ""))
    return {"paths": dict(paths)}


def _mcp_input(item: dict) -> dict:
    """mcpToolCall 的 rawInput：server / tool / arguments 原样保留。"""
    payload: dict[str, Any] = {"server": item.get("server"), "tool": item.get("tool")}
    arguments = item.get("arguments")
    if arguments is not None:
        payload["arguments"] = arguments
    return payload


def _public_fields(item: dict) -> dict:
    """未识别 item 的 rawInput：剔除内部时序字段，保留全部业务字段。"""
    skipped = {"threadId", "turnId", "startedAtMs", "completedAtMs"}
    return {key: value for key, value in item.items() if key not in skipped}


def _item_output(item: dict) -> str:
    """item 的结果文本：commandExecution 取 aggregatedOutput，fileChange 取
    changes 的 diff 拼接，webSearch 取 query 回显，其余取 result / error。"""
    itype = str(item.get("type", ""))
    if itype == "commandExecution":
        output = item.get("aggregatedOutput")
        return output if isinstance(output, str) else ""
    if itype == "fileChange":
        changes = item.get("changes")
        parts: list[str] = []
        if isinstance(changes, list):
            for change in changes:
                if isinstance(change, dict) and isinstance(change.get("diff"), str):
                    parts.append(change["diff"])
        return "\n\n".join(part for part in parts if part)
    if itype == "webSearch":
        return str(item.get("query") or "")
    for key in ("result", "output", "text"):
        value = item.get(key)
        if isinstance(value, str) and value:
            return value
    error = item.get("error")
    if error is not None:
        return _render_json(error)
    return ""


def _render_json(raw: Any) -> str:
    """任意 JSON 值渲染成文本（字符串原样；序列化失败回退 repr）。"""
    if isinstance(raw, str):
        return raw
    try:
        return json.dumps(raw, ensure_ascii=False)
    except TypeError:
        return str(raw)
