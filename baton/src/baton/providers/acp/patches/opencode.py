"""opencode 兼容补丁（v2.0.18 实测，详见 baton/docs/providers.md）。

实测差异与翻译：
- ToolCall.name 恒为 null，工具名在 title 里（read / write / edit / subagent），
  bash 类工具的 title 是命令串（"ls -la"）或 "shell"——行为判定以 rawInput.command
  嗅探为准（sed -i → edit_file，sed -n → read_file）；
- subagent 工具（rawInput {agent, description, prompt}）→ spawn_subagent
  （通用映射表没有 "subagent" 这个名字，且 ACP kind 是 think 会误判）；
- 子代理更新携带 _meta {"opencode/child-session": {id, parentID, depth, title}} →
  envelope.subagent = title（缺省用 id）；
- 复用子会话（subagent 工具 rawInput 带 sessionID）时，agent 上报的
  child-session title 停留在首次创建的标题，后续调用的子代理事件会全部
  并进首个子代理分组（2026-11-05 排查：hugo/clara 交叉复用时 tool_call
  追加到历史分组）——补丁在识别 subagent 工具时登记 sessionID → 本次
  description，事件标签与人工请求回退优先用登记的本次标签；
- 子代理的反向请求（elicitation/create）不带该 _meta，只带子代理 session
  前缀的 toolCallId（"ses_xxx:call_yyy"，v2.1.2 实测）——child_session_of
  把更新里的登记信号交给会话层建「session id → 名称」表，人工请求据此回退；
- bash 的 rawInput.background = true → background 标注（决策 21；
  opencode 的后台命令是「启动器 tool_call 即时完成」，进程留在后台）。
"""

from __future__ import annotations

from baton.events import ACTION_OTHER, ACTION_SPAWN_SUBAGENT
from baton.providers.acp.patches import AgentMatcher
from baton.providers.acp.toolmap import analyze_command


class OpenCodePatch:
    """针对 opencode ACP 实现差异的兼容补丁。

    实例随会话创建（match_patch 在 open_session 匹配一次），跨 turn 存活；
    复用登记表的生命周期与之相同。
    """

    name = "opencode"
    applies_to = AgentMatcher(agent_name="opencode")

    def __init__(self) -> None:
        # 复用登记表（子会话 id → 本次调用的 description）：主 agent 复用子会话时
        # agent 上报的 child-session title 停留在创建时标题，事件标签按本表改写。
        # 同一子会话多次复用时后登记覆盖先登记（名称以最新一次调用为准）。
        self._reuse_labels: dict[str, str] = {}

    def rewrite_initialize_result(self, raw: dict) -> dict | None:
        """实测无需改写（能力广播与真实行为一致）。"""
        return None

    def rewrite_session_update(self, raw: dict) -> dict | list[dict] | None:
        """实测无需改写（update 结构符合 ACP 基线，差异走专用钩子）。"""
        return None

    def rewrite_prompt_blocks(self, blocks: list[dict]) -> list[dict] | None:
        """实测无需改写（text 块直达）。"""
        return None

    def resolve_tool_action(
        self, name: str, raw_input: object, acp_kind: str | None
    ) -> tuple[str, list[str]] | None:
        """bash 命令嗅探（含 sed -i vs -n 区分）与 subagent 工具识别。

        其余工具（read / write / edit / glob / grep 等）title 即工具名，
        交回内置通用映射表处理（返回 None）。
        targets 返回相对路径，由 normalizer 统一按 workdir 绝对化。

        subagent 工具顺带登记复用信号：rawInput 带 sessionID + description
        即视为复用子会话，description 登记为该子会话本次调用的标签（覆盖式，
        见 _reuse_labels）。normalizer 只在首见 / 带新输入的帧调本钩子，
        复用调用的 rawInput 到达一定先于子会话后续帧（同一条 stdio 连接
        按序到达），登记先于改写生效。
        """
        if not isinstance(raw_input, dict):
            return None
        command = raw_input.get("command")
        if isinstance(command, str) and command.strip():
            return analyze_command(command)
        tool = (name or "").strip().lower()
        if tool == "subagent":
            self._remember_reuse(raw_input)
            return ACTION_SPAWN_SUBAGENT, []
        if acp_kind == "execute":
            # bash 类工具的 pending 帧：命令尚未随流式 rawInput 到达，
            # 暂判 other 不瞎猜（§2.6.1），待命令到达后升级为精确行为
            return ACTION_OTHER, []
        return None

    def interpret_meta(self, meta: dict) -> str | None:
        """opencode/child-session → 子代理标识（title 优先，id 兜底）。

        该子会话登记过复用标签时优先用登记的本次调用 description——
        复用时 agent 上报的 title 停留在首次创建的标题。
        """
        child = meta.get("opencode/child-session")
        if isinstance(child, dict):
            label = child.get("title") or child.get("id")
            session_id = child.get("id")
            if isinstance(session_id, str):
                label = self._reuse_labels.get(session_id, label)
            if label:
                return str(label)
        return None

    def child_session_of(self, meta: dict) -> tuple[str, str] | None:
        """opencode/child-session → (子代理 session id, 名称)。

        名称口径与 interpret_meta 一致（title 优先，id 兜底，复用登记
        优先于 title）；id 是登记键——人工请求的 toolCallId 前缀就是它。
        载荷不是该形态返回 None。
        """
        child = meta.get("opencode/child-session")
        if isinstance(child, dict):
            session_id = child.get("id")
            label = child.get("title") or session_id
            if isinstance(session_id, str) and session_id and label:
                return session_id, str(self._reuse_labels.get(session_id, label))
        return None

    def _remember_reuse(self, raw_input: dict) -> None:
        """subagent 工具入参携带 sessionID + description → 登记复用标签。

        首次调用（无 sessionID）不登记：agent 会把本次 description 写成
        child-session 的 title，无需改写。sessionID 有而 description 缺
        （调用方没给描述）时无从改写，如实沿用 agent 的 title。
        """
        session_id = raw_input.get("sessionID")
        description = raw_input.get("description")
        if (
            isinstance(session_id, str)
            and session_id
            and isinstance(description, str)
            and description
        ):
            self._reuse_labels[session_id] = description

    def interpret_background(self, update: dict, tool_memory: dict) -> bool | None:
        """bash 的 rawInput.background = true → 后台任务标注。"""
        raw_input = update.get("rawInput")
        if isinstance(raw_input, dict) and raw_input.get("background") is True:
            return True
        return None
