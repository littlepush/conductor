"""zcode `session/event` → ACP 形态 update 字典的翻译层。

设计：zcode 的事件流与 ACP 的 session/update 语义几乎一一对应，但字段拼写
不同。本层只做「翻译」——把 zcode 事件转换成 ACP 形态的 update 字典，交给
acp/normalizer.Normalizer 归一化（消息分段、工具行为判定、targets 绝对化
全部复用既有实现），自己不发明任何归一化规则。

三类输出（handle() 的返回值 TranslationOutcome）：
- updates：0..n 个 ACP 形态 update 字典（喂 Normalizer）；
- usage：session.updated 携带的上下文占用（used = inputTokens，
  size = contextWindow），以 usage_update 形态走 updates，不单独出键；
- turn：turn 终态信息（stop_reason / 失败原因 / 计费级 usage），
  由会话层的 prompt 循环消费——zcode 的 session/send 应答只有 accepted，
  turn 结果完全靠事件流，这是与 ACP 最大的结构差异。

状态机（对齐 zcode-acp 的 EventTranslator 实测规则）：
- turn.started 带 inputSource=background_task：后台任务完成触发的自动 turn，
  整个 turn 的事件全部丢弃（后台监听器负责它的呈现；不丢弃会双报结果，
  还会把用户的真实 turn 提前判终）；
- turn.started 换了 turnId（后端内部 turn，如 compact）：丢弃该 turn 的
  事件直到它结束，防止别人的 turn.completed 把用户的 turn 判终；
- turn.completed / turn.failed 按 turnId 归属校验后才算本 turn 终态；
- model.streaming 的 tool_call 帧只缓存 toolName / input：zcode 先流式声明
  工具入参，随后 tool.updated scheduled 帧的 input 可能省略，用缓存补齐。

子代理归属（zcode.cjs 实测，2026-11-05）：子代理的工具调用被后端转发到父
会话事件流（tool.updated 载荷带 source="subagent" / agentId / agentType /
childSessionId / description），生命周期帧（spawned / stopped）映射成通用的
session.updated（载荷带 agentId + childSessionId + description）。翻译层把
归属归并进 update 的 _meta（键 zcode/child-agent，ZcodePatch 读出标签），
子代理的工具卡由此带上 envelope.subagent；子代理的文本流不转发（仅工具与
授权），无需处理。

子代理调用的终态结算：zcode 的批量收尾帧（tool.updated kind=batch）只在
主会话事件流出现，不转发子代理调用（zcode.cjs 的转发白名单只有
scheduled / started / progress / result / error）。子代理并行发出多个调用
时，zcode 可能只执行其中一部分，未执行的调用停在 scheduled 后再无后续帧，
显示端会出现永远的"进行中"。因此收到子代理 stopped 生命周期帧时，把该
agent 名下仍无终态的调用补发 cancelled（协议五态之一：宣布过但未执行完）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from baton.events import TOOL_STATUS_CANCELLED
from baton.providers.zcode.patch import ZCODE_CHILD_AGENT_META

# zcode toolName → ACP ToolKind（粗分类提示；精细的 action 判定由 toolmap 按名字做）
_TOOL_KIND_MAP: dict[str, str] = {
    "Read": "read",
    "Glob": "search",
    "Grep": "search",
    "Write": "edit",
    "Edit": "edit",
    "NotebookEdit": "edit",
    "Bash": "execute",
    "BashOutput": "execute",
    "KillShell": "execute",
    "WebFetch": "fetch",
    "WebSearch": "fetch",
    "Task": "other",
    "Agent": "other",
    "TodoWrite": "other",
}


@dataclass
class TurnOutcome:
    """一个 turn 的事件级终态（会话层 prompt 循环的退出判据）。"""

    done: bool = False
    stop_reason: str | None = None
    failed: bool = False
    error_message: str | None = None
    usage: dict | None = None


@dataclass
class TranslationOutcome:
    """一个 zcode 事件的翻译结果。"""

    updates: list[dict] = field(default_factory=list)
    turn: TurnOutcome | None = None


def _text_content(text: str) -> list[dict]:
    """把一段文本包成 ACP tool_call 的 content 形态。"""
    return [{"type": "content", "content": {"type": "text", "text": text}}]


def _render_payload_text(raw: Any) -> str:
    """把工具结果 / 错误的 payload 渲染成文本（字符串原样，对象转 JSON）。"""
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    try:
        return json.dumps(raw, ensure_ascii=False)
    except TypeError:
        return str(raw)


class BackgroundTaskTracker:
    """后台任务（session.updated 带 taskId）→ 长生命周期工具卡。

    两种形态（对齐 zcode-acp 的 BackgroundTaskListener）：
    - 复用：payload 带 toolCallId 且该卡存在、入参声明 run_in_background=true
      （后台 Bash）——生命周期归到启动卡上，不另开新卡；
    - 新开：其余情形（后台 Agent 子代理）——按 taskId 开一张 bg 前缀的新卡。
    """

    def __init__(self, seen_background_calls: set[str]) -> None:
        # 与翻译器共享的「入参声明了后台执行」的 call_id 集合
        self._background_calls = seen_background_calls
        self._known_calls: set[str] = set()
        self._cards: dict[str, str] = {}
        self._seq = 0

    def note_seen_call(self, call_id: str) -> None:
        """记录已见过启动帧的 call_id（复用判定的前提）。"""
        self._known_calls.add(call_id)

    def handle(self, payload: dict) -> list[dict]:
        """一条带 taskId 的 session.updated → 0..n 个 update 字典。"""
        task_id = str(payload.get("taskId", ""))
        status = str(payload.get("status", ""))
        if not task_id or status not in ("running", "completed", "failed"):
            return []

        output_tail = payload.get("outputTail")
        call_id = self._resolve_call_id(task_id, payload)
        updates: list[dict] = []
        base: dict = {"toolCallId": call_id, "title": payload.get("description") or task_id}
        if status == "running":
            base.update({"sessionUpdate": "tool_call", "kind": "other", "status": "in_progress"})
            updates.append(base)
        else:
            terminal_status = "completed" if status == "completed" else "failed"
            base.update(
                {
                    "sessionUpdate": "tool_call_update",
                    "status": terminal_status,
                    "rawOutput": output_tail,
                }
            )
            if output_tail:
                base["content"] = _text_content(str(output_tail))
            updates.append(base)
        return updates

    def _resolve_call_id(self, task_id: str, payload: dict) -> str:
        """复用启动卡（后台 Bash）或按 taskId 开新卡（后台 Agent）。"""
        tool_call_id = payload.get("toolCallId")
        if (
            isinstance(tool_call_id, str)
            and tool_call_id in self._known_calls
            and tool_call_id in self._background_calls
        ):
            self._cards.setdefault(task_id, tool_call_id)
            return tool_call_id
        call_id = self._cards.get(task_id)
        if call_id is None:
            self._seq += 1
            call_id = f"bg_{task_id}_{self._seq:03d}"
            self._cards[task_id] = call_id
        return call_id


class ZcodeEventTranslator:
    """一个会话内的 zcode 事件翻译状态机（turn 归属 + 工具入参缓存 + 后台任务）。"""

    def __init__(self) -> None:
        self._skipping_background_turn = False
        self._skipping_foreign_turn = False
        self._active_turn_id: str | None = None
        self._turn_started = False
        self._seen_tool_calls: set[str] = set()
        self._final_tool_calls: set[str] = set()
        self._tool_names: dict[str, str] = {}
        self._tool_inputs: dict[str, Any] = {}
        self._background_calls: set[str] = set()
        # 子代理登记表（agentId → 标签）：生命周期帧（session.updated）先到、
        # 转发的工具帧后到（同一事件流按序），工具帧据此取标签
        self._agent_labels: dict[str, str] = {}
        # 子代理名下见过的工具调用（agentId → toolCallId 有序集合）：stopped
        # 生命周期帧据此结算该 agent 仍无终态的调用（见模块 docstring）
        self._agent_calls: dict[str, dict[str, None]] = {}
        self.background = BackgroundTaskTracker(self._background_calls)

    def handle(self, event: dict) -> TranslationOutcome:
        """一条 session/event 通知（params 整体）→ 翻译结果。"""
        etype = str(event.get("type", ""))
        payload = event.get("payload")
        if not isinstance(payload, dict):
            payload = {}
        envelope_turn_id = event.get("turnId")
        if not isinstance(envelope_turn_id, str):
            envelope_turn_id = (
                payload.get("turnId") if isinstance(payload.get("turnId"), str) else None
            )

        if etype == "turn.started":
            return self._handle_turn_started(payload, envelope_turn_id)
        if etype == "session.titleUpdated":
            # 会话级事件：标题不属于任何 turn，不受后台 / 外来 turn 丢弃守卫影响
            return self._handle_title_updated(payload)
        if self._skipping_background_turn:
            # 后台 turn 的一切事件都丢弃，除了归属明确的本 turn 终态帧——
            # 后台通知 turn 可能在用户 turn 结束前插入，若把用户自己的
            # turn.completed 一并丢弃，prompt 循环将永远等不到退出判据
            is_own_terminal = (
                etype in ("turn.completed", "turn.failed")
                and envelope_turn_id is not None
                and envelope_turn_id == self._active_turn_id
            )
            if not is_own_terminal:
                return TranslationOutcome()
        if etype in ("turn.completed", "turn.failed"):
            # 终态帧在外来 turn 丢弃守卫「之前」处理：外来 turn 的终态帧正是
            # 清除丢弃标志、恢复本 turn 事件流的唯一机会
            return self._handle_turn_terminal(etype, payload, envelope_turn_id)
        if self._skipping_foreign_turn:
            return TranslationOutcome()
        if etype == "model.streaming":
            return TranslationOutcome(updates=self._handle_streaming(payload))
        if etype == "tool.updated":
            return TranslationOutcome(updates=self._handle_tool_updated(payload))
        if etype == "session.updated":
            # 子代理生命周期帧（spawned / stopped 映射成的通用类型）先登记标签；
            # 非该形态的载荷（usage / taskId）不匹配登记条件，静默跳过。
            # 标签先读后覆盖：stopped 帧不带 description，晚一步读登记表
            # 会被它覆盖成 agentType 降级标签
            settle_meta = self._stopped_agent_meta(payload)
            self._remember_subagent(payload)
            settle_updates = self._settle_stopped_agent_calls(payload, settle_meta)
            if settle_updates:
                return TranslationOutcome(updates=settle_updates)
            if "taskId" in payload:
                return TranslationOutcome(updates=self.background.handle(payload))
            usage = payload.get("usage")
            context_window = payload.get("contextWindow")
            if isinstance(usage, dict) and isinstance(usage.get("inputTokens"), (int, float)):
                used = int(usage["inputTokens"])
                size = int(context_window) if isinstance(context_window, (int, float)) else 0
                update: dict = {"sessionUpdate": "usage_update", "used": used, "size": size}
                return TranslationOutcome(updates=[update])
        # state.updated / turn.steer* / turn.terminal：
        # baton 无对应呈现，安静忽略（前向兼容）
        return TranslationOutcome()

    # ---- 会话级事件 ----

    def _handle_title_updated(self, payload: dict) -> TranslationOutcome:
        """session.titleUpdated → session_info_update。

        载荷（真机核实 zcode 3.15.3）：{title, previousTitle,
        source: default|first_input|generated|custom, messageID?}。
        source / previousTitle 原样透传，覆盖策略交给 server。
        """
        title = str(payload.get("title") or "")
        if not title:
            return TranslationOutcome()
        update: dict = {"sessionUpdate": "session_info_update", "title": title}
        source = payload.get("source")
        if isinstance(source, str) and source:
            update["titleSource"] = source
        previous = payload.get("previousTitle")
        if isinstance(previous, str):
            update["previousTitle"] = previous
        return TranslationOutcome(updates=[update])

    # ---- turn 生命周期 ----

    def _handle_turn_started(self, payload: dict, turn_id: str | None) -> TranslationOutcome:
        if payload.get("inputSource") == "background_task":
            # 后台任务完成触发的自动 turn：整体丢弃，直至下一个用户 turn 开始
            self._skipping_background_turn = True
            return TranslationOutcome()
        self._skipping_background_turn = False
        if not self._turn_started:
            self._active_turn_id = turn_id
            self._skipping_foreign_turn = False
        elif turn_id and self._active_turn_id and turn_id != self._active_turn_id:
            # 后端内部 turn（compact / goal 等）插进来了：丢弃它的事件
            self._skipping_foreign_turn = True
            return TranslationOutcome()
        self._turn_started = True
        return TranslationOutcome()

    def _handle_turn_terminal(
        self, etype: str, payload: dict, turn_id: str | None
    ) -> TranslationOutcome:
        if self._skipping_foreign_turn:
            self._skipping_foreign_turn = False
            if not (turn_id and self._active_turn_id and turn_id == self._active_turn_id):
                return TranslationOutcome()
        if turn_id and self._active_turn_id and turn_id != self._active_turn_id:
            return TranslationOutcome()

        outcome = TurnOutcome(done=True)
        if etype == "turn.completed":
            result_type = str(payload.get("resultType", "success"))
            outcome.stop_reason = "end_turn" if result_type == "success" else result_type
            usage = payload.get("usage")
            outcome.usage = usage if isinstance(usage, dict) else None
        else:
            outcome.failed = True
            outcome.stop_reason = "error"
            error = payload.get("error")
            if isinstance(error, dict):
                outcome.error_message = str(error.get("message", error.get("code", "unknown")))
            elif error is not None:
                outcome.error_message = str(error)
            else:
                outcome.error_message = "turn failed (zcode gave no reason)"
        return TranslationOutcome(turn=outcome)

    # ---- 内容流 ----

    def _handle_streaming(self, payload: dict) -> list[dict]:
        kind = str(payload.get("kind", ""))
        delta = payload.get("delta")
        message_id = payload.get("assistantMessageId")
        if kind == "text_delta":
            if not isinstance(delta, str) or not delta:
                return []
            update: dict = {
                "sessionUpdate": "agent_message_chunk",
                "content": {"type": "text", "text": delta},
            }
            if isinstance(message_id, str) and message_id:
                update["messageId"] = message_id
            return [update]
        if kind == "reasoning_delta":
            if not isinstance(delta, str) or not delta:
                return []
            update = {
                "sessionUpdate": "agent_thought_chunk",
                "content": {"type": "text", "text": delta},
            }
            if isinstance(message_id, str) and message_id:
                update["messageId"] = message_id
            return [update]
        if kind == "tool_call":
            # 流式工具声明：只缓存 toolName / input，等 tool.updated 帧出卡
            call_id = payload.get("toolCallId")
            if isinstance(call_id, str) and call_id:
                if payload.get("toolName"):
                    self._tool_names[call_id] = str(payload["toolName"])
                if "input" in payload:
                    self._tool_inputs[call_id] = payload["input"]
        return []

    # ---- 工具卡 ----

    def _handle_tool_updated(self, payload: dict) -> list[dict]:
        """tool.updated → updates；子代理转发的帧给每个 update 挂 _meta 归属。"""
        updates = self._tool_updates(payload)
        meta = self._subagent_meta(payload)
        if meta is not None:
            # 登记调用归属（agentId → call ids）：stopped 帧据此结算该 agent
            # 仍无终态的调用；dict 当有序集合用，保持首次上报顺序
            agent_id = meta[ZCODE_CHILD_AGENT_META].get("agentId")
            if isinstance(agent_id, str) and agent_id:
                bucket = self._agent_calls.setdefault(agent_id, {})
                for update in updates:
                    call_id = update.get("toolCallId")
                    if isinstance(call_id, str) and call_id:
                        bucket.setdefault(call_id, None)
            for update in updates:
                update["_meta"] = meta
        return updates

    def _tool_updates(self, payload: dict) -> list[dict]:
        tkind = str(payload.get("kind", ""))
        call_id = payload.get("toolCallId")
        if not isinstance(call_id, str) or not call_id:
            return []
        tool_name = str(payload.get("toolName", "")) or self._tool_names.get(call_id, "")

        if tkind == "scheduled":
            update = self._new_tool_call(call_id, tool_name, payload.get("input"), "pending")
            return [update] if update else []
        if tkind == "started":
            update = self._new_tool_call(call_id, tool_name, payload.get("input"), "in_progress")
            if update:
                return [update]
            return [
                {
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": call_id,
                    "status": "in_progress",
                }
            ]
        if tkind == "progress":
            updates: list[dict] = []
            update = self._new_tool_call(call_id, tool_name, payload.get("input"), "in_progress")
            if update:
                updates.append(update)
            output = payload.get("stdoutTail") or payload.get("stderrTail") or ""
            if output:
                updates.append(
                    {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": call_id,
                        "status": "in_progress",
                        "content": _text_content(str(output)),
                        "rawOutput": str(output),
                    }
                )
            return updates
        if tkind == "result":
            updates = []
            update = self._new_tool_call(call_id, tool_name, payload.get("input"), "in_progress")
            if update:
                updates.append(update)
            result_text = _render_payload_text(payload.get("result"))
            updates.append(
                {
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": call_id,
                    "status": "completed",
                    "content": _text_content(result_text) if result_text else None,
                    "rawOutput": result_text or None,
                }
            )
            self._final_tool_calls.add(call_id)
            return [item for item in updates if item is not None]
        if tkind == "error":
            updates = []
            update = self._new_tool_call(call_id, tool_name, payload.get("input"), "in_progress")
            if update:
                updates.append(update)
            error_text = _render_payload_text(payload.get("error"))
            updates.append(
                {
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": call_id,
                    "status": "failed",
                    "content": _text_content(error_text) if error_text else None,
                    "rawOutput": error_text or None,
                }
            )
            self._final_tool_calls.add(call_id)
            return [item for item in updates if item is not None]
        if tkind == "batch":
            # 多工具批量收尾：只补「见过卡但还没终态」的 id，避免覆盖已有结果
            batch_ids = payload.get("toolCallIds")
            error_count = payload.get("errorCount", 0)
            status = (
                "failed"
                if isinstance(error_count, (int, float)) and error_count > 0
                else "completed"
            )
            updates = []
            if isinstance(batch_ids, list):
                for batch_id in batch_ids:
                    if (
                        isinstance(batch_id, str)
                        and batch_id in self._seen_tool_calls
                        and batch_id not in self._final_tool_calls
                    ):
                        updates.append(
                            {
                                "sessionUpdate": "tool_call_update",
                                "toolCallId": batch_id,
                                "status": status,
                            }
                        )
                        self._final_tool_calls.add(batch_id)
            return updates
        return []

    def _new_tool_call(
        self, call_id: str, tool_name: str, event_input: Any, status: str
    ) -> dict | None:
        """首见工具卡（scheduled 缺席时以 started/progress/result 补建）。"""
        if call_id in self._seen_tool_calls:
            return None
        self._seen_tool_calls.add(call_id)

        resolved_name = tool_name or self._tool_names.get(call_id) or "unknown"
        self._tool_names[call_id] = resolved_name
        tool_input = event_input if event_input is not None else self._tool_inputs.get(call_id)
        if isinstance(tool_input, dict) and tool_input.get("run_in_background") is True:
            self._background_calls.add(call_id)
        self.background.note_seen_call(call_id)

        update: dict = {
            "sessionUpdate": "tool_call",
            "toolCallId": call_id,
            "title": resolved_name,
            "kind": _TOOL_KIND_MAP.get(resolved_name),
            "status": status,
        }
        if tool_input is not None:
            update["rawInput"] = tool_input
        return update

    # ---- 子代理归属 ----

    def _stopped_agent_meta(self, payload: dict) -> dict | None:
        """stopped 生命周期帧 → 该 agent 的 _meta；非该形态返回 None。

        在 _remember_subagent 覆盖登记表之前调用，标签优先取登记表
        （spawned 帧 / 工具帧先登记的 description 是最准的标签）。
        """
        if not self._is_agent_stopped(payload):
            return None
        agent_id = str(payload.get("agentId"))
        label = self._agent_labels.get(agent_id) or _subagent_label(
            agent_id,
            str(payload.get("agentType") or ""),
            str(payload.get("description") or ""),
        )
        return {
            ZCODE_CHILD_AGENT_META: {
                "agentId": agent_id,
                "label": label,
                "childSessionId": str(payload.get("childSessionId") or ""),
                "parentToolCallId": str(payload.get("parentToolCallId") or ""),
            }
        }

    def _is_agent_stopped(self, payload: dict) -> bool:
        """session.updated 载荷是否为子代理 stopped 生命周期帧。

        识别依据（zcode.cjs 实测）：子代理生命周期帧带 agentId + childSessionId、
        不带 taskId（后台任务帧相反）；phase="stopped" 是 stopped 的直接标记，
        老版本载荷没有 phase 时按 status 终值（completed / failed）识别。
        spawned 帧不带 status，不会命中。
        """
        if "taskId" in payload:
            return False
        agent_id = payload.get("agentId")
        child_session_id = payload.get("childSessionId")
        if not (isinstance(agent_id, str) and agent_id):
            return False
        if not (isinstance(child_session_id, str) and child_session_id):
            return False
        if payload.get("phase") == "stopped":
            return True
        return payload.get("status") in ("completed", "failed")

    def _settle_stopped_agent_calls(self, payload: dict, meta: dict | None) -> list[dict]:
        """子代理 stopped 帧 → 该 agent 名下仍无终态调用的 cancelled 结算。

        调用宣布过（已出卡）但没有等来 result / error，也不在批量收尾白名单
        （zcode 不转发子代理的批量收尾帧）：按"未执行完"补 cancelled。
        """
        if meta is None:
            return []
        agent_id = meta[ZCODE_CHILD_AGENT_META]["agentId"]
        updates: list[dict] = []
        for call_id in self._agent_calls.get(agent_id, {}):
            if call_id in self._final_tool_calls or call_id not in self._seen_tool_calls:
                continue
            updates.append(
                {
                    "sessionUpdate": "tool_call_update",
                    "toolCallId": call_id,
                    "status": TOOL_STATUS_CANCELLED,
                    "_meta": meta,
                }
            )
            self._final_tool_calls.add(call_id)
        return updates

    def _remember_subagent(self, payload: dict) -> None:
        """session.updated 载荷若是子代理生命周期帧，登记 agentId → 标签。

        判定条件：agentId 与 childSessionId 都是非空字符串（usage 帧没有这两
        个键，taskId 帧也没有；SubagentMessage 帧不带 childSessionId，不会
        误登记）。标签取 description → agentType → agentId 前缀：description
        是每次派生的任务描述，天然区分并行的同类型子代理。
        """
        agent_id = payload.get("agentId")
        child_session_id = payload.get("childSessionId")
        if not (isinstance(agent_id, str) and agent_id):
            return
        if not (isinstance(child_session_id, str) and child_session_id):
            return
        label = _subagent_label(
            agent_id,
            str(payload.get("agentType") or ""),
            str(payload.get("description") or ""),
        )
        # 覆盖式登记：同一 agent 的 stopped 帧带 status 也走这里，标签以最新为准
        self._agent_labels[agent_id] = label

    def _subagent_meta(self, payload: dict) -> dict | None:
        """tool.updated 载荷的子代理信号 → _meta；非子代理帧返回 None。

        标签优先取登记表（生命周期帧先到）；登记缺席时按载荷自身字段现算
        （source="subagent" 的帧自带 description / agentType，兜得住乱序）。
        """
        if payload.get("source") != "subagent":
            return None
        agent_id = payload.get("agentId")
        if not (isinstance(agent_id, str) and agent_id):
            return None
        label = self._agent_labels.get(agent_id) or _subagent_label(
            agent_id,
            str(payload.get("agentType") or ""),
            str(payload.get("description") or ""),
        )
        return {
            ZCODE_CHILD_AGENT_META: {
                "agentId": agent_id,
                "label": label,
                "childSessionId": str(payload.get("childSessionId") or ""),
                "parentToolCallId": str(payload.get("parentToolCallId") or ""),
            }
        }


def _subagent_label(agent_id: str, agent_type: str, description: str) -> str:
    """子代理标签：description → agentType → agentId 前缀（都不会空手而归）。"""
    if description:
        return description
    if agent_type:
        return agent_type
    return agent_id[:12]
