"""cursor print 模式 stream-json 事件 → ACP 形态 update 字典的翻译层。

设计（对齐 providers/zcode/events.py 的先例）：只做「翻译」——把
`cursor-agent -p --output-format stream-json` 的逐行 stdout 事件转换成 ACP
形态的 update 字典，交给 acp/normalizer.Normalizer 归一化（消息分段、
block_index、工具行为判定、targets 绝对化全部复用既有实现），自己不发明
任何归一化规则。真机事件形态（2026.11.05-86047df，providers.md「cursor
provider」实测记录）：

    system/init    session_id / model / permissionMode
    user           回显用户消息全文
    thinking/delta + thinking/completed   流式思考增量
    assistant      带 timestamp_ms 且无 model_call_id = 逐段增量帧；
                   带 model_call_id = 完整消息帧（一条消息的闭合边界）
    tool_call      subtype=started / completed，载荷按工具类型分键
                   （editToolCall / shellToolCall / readToolCall / taskToolCall…）
    result         subtype=success / error …，带最终回复与 usage 五分类

翻译要点：
- assistant 增量帧 → agent_message_chunk（无 messageId，由 normalizer 合成）；
  完整帧不再重复出 chunk——增量帧已把内容流出去，完整帧只用来标记消息闭合
  （对 normalizer 而言就是「下一 chunk 换消息」的时机，见 handle() 的处理）；
- thinking/delta → agent_thought_chunk；
- 工具类型分键 → 统一 tool_call / tool_call_update 帧：
  - shellToolCall：rawInput = {command, workingDirectory}（toolmap 的 shell
    命令嗅探认 command 键）；
  - editToolCall：rawInput = {path}（completed 帧的 diffString 进 content）；
  - readToolCall：rawInput = {path}；
  - taskToolCall：rawInput = {prompt, description}，description 进 title——
    normalizer 的补丁层不接（无 ACP 补丁链），spawn_subagent 判定由本层
    直接给出 action 提示：kind 用 "other" + title "Task: <描述>"，工具行为
    归一化的四层映射会按 title / rawInput 命中内置映射；未识别的类型键
    整体进 rawInput 的 _toolBody 保留（前向兼容，不崩溃）；
- toolCallId 原样保留（cursor 的 id 内含换行符，是不透明标识，不改写）；
- result/success → turn 终态（end_turn + usage）；result 其他 subtype →
  error 终态（错误文本在 result 字段）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

# print 模式的 turn 超时（秒）：单 turn 的 stream-json 事件流最长等待。
# print 进程跑完自动退出，这个值只防 agent 卡死（不发事件也不退出）。
TURN_TIMEOUT_SECONDS = 3600.0

# --agent（cursor 的 mode 词表）→ --mode 参数映射；agent 是缺省模式不传参
_MODE_VALUES = {"agent": None, "plan": "plan", "ask": "ask"}

# 工具类型键 → (rawInput 的浓缩形态构造, ACP kind)。
# rawInput 的键名选 toolmap 通用层已认的键（command / path），
# 让 action / targets 判定直接走内置映射，不需要 cursor 专属补丁。
_TOOL_KEYS: tuple[str, ...] = (
    "editToolCall",
    "shellToolCall",
    "readToolCall",
    "taskToolCall",
    "getMcpToolsToolCall",
)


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
    """一条 stream-json 事件的翻译结果。"""

    updates: list[dict] = field(default_factory=list)
    turn: TurnOutcome | None = None
    # assistant 完整帧到达：提示会话层结束当前消息（消息闭合边界）
    message_closed: bool = False


def _chunk(update_kind: str, text: str) -> dict:
    """构造一条 ACP 形态的消息 chunk update。"""
    return {
        "sessionUpdate": update_kind,
        "content": {"type": "text", "text": text},
    }


def _text_content(text: str) -> list[dict]:
    """把一段文本包成 ACP tool_call 的 content 形态。"""
    return [{"type": "content", "content": {"type": "text", "text": text}}]


def _tool_kind(type_key: str) -> str:
    """工具类型键 → ACP ToolKind（粗分类；精细 action 判定由 toolmap 做）。"""
    if type_key in ("editToolCall",):
        return "edit"
    if type_key in ("shellToolCall",):
        return "execute"
    if type_key in ("readToolCall",):
        return "read"
    return "other"


def _tool_title(type_key: str, body: dict) -> str:
    """工具帧的展示标题：Task 带描述、shell 用反引号包命令（对齐原生呈现）。"""
    args = body.get("args") if isinstance(body.get("args"), dict) else {}
    if type_key == "taskToolCall":
        description = str(args.get("description") or "")
        return f"Task: {description}" if description else "Task"
    if type_key == "shellToolCall":
        command = str(args.get("command") or "")
        return f"`{command}`" if command else "shell"
    if type_key == "editToolCall":
        path = str(args.get("path") or "")
        return f"Edit `{path}`" if path else "Edit File"
    if type_key == "readToolCall":
        path = str(args.get("path") or "")
        return f"Read `{path}`" if path else "Read File"
    return type_key.removesuffix("ToolCall") or "tool"


def _tool_raw_input(type_key: str, body: dict) -> dict:
    """工具帧载荷 → rawInput（键名对齐 toolmap 通用层：command / path）。

    未识别的类型键（cursor 升级新增）整体进 `_toolBody` 保留：action 判定
    走 other，但原始形态不丢（时间线 raw 字段可见，排障可用）。
    """
    args = body.get("args") if isinstance(body.get("args"), dict) else {}
    raw_input: dict = dict(args)
    if type_key == "taskToolCall":
        # prompt / description 保持原键；行为判定靠 title 的 "Task:" 前缀
        # （toolmap 内置映射认 Task → spawn_subagent）
        return raw_input
    return raw_input if raw_input else {"_toolBody": body}


def _tool_content(type_key: str, body: dict) -> list[dict] | None:
    """completed 帧的结果 → ACP content 内容块。

    editToolCall 的 diffString → diff 块（ACP 标准 content 形态，展示端原生
    渲染）；taskToolCall 的子代理回复 → 文本块；其余类型不出 content
    （结果全文在 rawOutput，raw 字段可见）。
    """
    result = body.get("result") if isinstance(body.get("result"), dict) else None
    if result is None:
        return None
    success = result.get("success") if isinstance(result.get("success"), dict) else None
    if type_key == "editToolCall":
        if success is not None and isinstance(success.get("diffString"), str):
            path = str((body.get("args") or {}).get("path") or "")
            return [
                {
                    "type": "diff",
                    "path": path,
                    "oldText": "",
                    "newText": success["diffString"],
                }
            ]
        return None
    if type_key == "taskToolCall" and success is not None:
        # 子代理回复全文（conversationSteps[].assistantMessage.text）
        steps = success.get("conversationSteps")
        if isinstance(steps, list):
            texts = [
                str(step.get("assistantMessage", {}).get("text", ""))
                for step in steps
                if isinstance(step, dict) and isinstance(step.get("assistantMessage"), dict)
            ]
            joined = "\n".join(text for text in texts if text)
            if joined:
                return _text_content(joined)
    return None


class CursorEventTranslator:
    """stream-json 事件 → ACP update 翻译器（一个实例服务一个 turn）。"""

    def __init__(self) -> None:
        # 最近一次翻译出的 turn 终态（None = 还没有）；会话层据此判退
        self.last_outcome: TurnOutcome | None = None

    def handle(self, event: dict) -> TranslationOutcome:
        """翻译一条 stream-json 事件；形态未知的安静忽略（前向兼容）。"""
        outcome = TranslationOutcome()
        etype = str(event.get("type") or "")

        if etype == "thinking" and event.get("subtype") == "delta":
            text = event.get("text")
            if isinstance(text, str) and text:
                outcome.updates.append(_chunk("agent_thought_chunk", text))
            return outcome

        if etype == "assistant":
            message = event.get("message") if isinstance(event.get("message"), dict) else {}
            contents = message.get("content") if isinstance(message.get("content"), list) else []
            text = "".join(
                str(item.get("text", ""))
                for item in contents
                if isinstance(item, dict) and item.get("type") == "text"
            )
            if not text:
                return outcome
            # 帧形态判定（官方 headless 文档的区分法，真机 2026-11-11 复核）：
            # 增量帧 = 有 timestamp_ms 且无 model_call_id；完整帧有三种到达
            # 形态——带 model_call_id、两者都无（实测：结尾段落先以增量帧发出、
            # 随后同一内容以无标记的完整帧再到达一次，按增量处理会把结尾
            # 渲染两遍）。完整帧只标记闭合，不重复出 chunk。
            is_delta = "timestamp_ms" in event and "model_call_id" not in event
            if not is_delta:
                outcome.message_closed = True
                return outcome
            outcome.updates.append(_chunk("agent_message_chunk", text))
            return outcome

        if etype == "tool_call":
            self._handle_tool_call(event, outcome)
            return outcome

        if etype == "result":
            self._handle_result(event, outcome)
            return outcome

        # system/init（会话层消费 session_id）、user（回显，无归一价值）、
        # thinking/completed（聚合边界，thinking 增量已流出）安静忽略
        return outcome

    # ---- 内部 ----

    def _handle_tool_call(self, event: dict, outcome: TranslationOutcome) -> None:
        tool_call = event.get("tool_call") if isinstance(event.get("tool_call"), dict) else {}
        call_id = tool_call.get("toolCallId")
        if not isinstance(call_id, str) or not call_id:
            return
        type_key = next((key for key in _TOOL_KEYS if isinstance(tool_call.get(key), dict)), "")
        base: dict = {"toolCallId": call_id}
        if not type_key:
            # 未识别形态：开一张 other 卡把原始载荷保留进 raw（不崩溃、不丢数据）
            body = {k: v for k, v in tool_call.items() if k != "toolCallId"}
            update = {
                **base,
                "sessionUpdate": "tool_call",
                "title": "tool",
                "kind": "other",
                "status": "in_progress",
                "rawInput": {"_toolBody": body},
            }
            outcome.updates.append(update)
            if str(event.get("subtype")) == "completed":
                outcome.updates.append(
                    {**base, "sessionUpdate": "tool_call_update", "status": "completed"}
                )
            return

        body = tool_call[type_key]
        title = _tool_title(type_key, body)
        kind = _tool_kind(type_key)
        if str(event.get("subtype")) == "started":
            outcome.updates.append(
                {
                    **base,
                    "sessionUpdate": "tool_call",
                    "title": title,
                    "kind": kind,
                    "status": "in_progress",
                    "rawInput": _tool_raw_input(type_key, body),
                }
            )
            return
        # completed：rawOutput 放结果全文（raw 字段可见）；edit 的 diff 与
        # task 的子代理回复另出 content 内容块
        completed: dict = {
            **base,
            "sessionUpdate": "tool_call_update",
            "status": "completed",
            "rawOutput": body.get("result"),
        }
        content = _tool_content(type_key, body)
        if content is not None:
            completed["content"] = content
        outcome.updates.append(completed)

    def _handle_result(self, event: dict, outcome: TranslationOutcome) -> None:
        subtype = str(event.get("subtype") or "")
        if subtype == "success":
            outcome.turn = TurnOutcome(
                done=True,
                stop_reason="end_turn",
                usage=event.get("usage") if isinstance(event.get("usage"), dict) else None,
            )
        else:
            # error_during_execution / max_turns 等其他 subtype：如实按 error 终态
            outcome.turn = TurnOutcome(
                done=True,
                stop_reason="error",
                failed=True,
                error_message=str(
                    event.get("result")
                    or f"the cursor turn ended with {subtype or 'unknown status'}"
                ),
            )
        self.last_outcome = outcome.turn
