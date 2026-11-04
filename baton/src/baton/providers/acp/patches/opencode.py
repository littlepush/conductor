"""opencode 兼容补丁（v2.0.18 实测，详见 baton/docs/providers.md）。

实测差异与翻译：
- ToolCall.name 恒为 null，工具名在 title 里（read / write / edit / subagent），
  bash 类工具的 title 是命令串（"ls -la"）或 "shell"——行为判定以 rawInput.command
  嗅探为准（sed -i → edit_file，sed -n → read_file）；
- subagent 工具（rawInput {agent, description, prompt}）→ spawn_subagent
  （通用映射表没有 "subagent" 这个名字，且 ACP kind 是 think 会误判）；
- 子代理更新携带 _meta {"opencode/child-session": {id, parentID, depth, title}} →
  envelope.subagent = title（缺省用 id）；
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
    """针对 opencode ACP 实现差异的兼容补丁。"""

    name = "opencode"
    applies_to = AgentMatcher(agent_name="opencode")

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
        """
        if not isinstance(raw_input, dict):
            return None
        command = raw_input.get("command")
        if isinstance(command, str) and command.strip():
            return analyze_command(command)
        tool = (name or "").strip().lower()
        if tool == "subagent":
            return ACTION_SPAWN_SUBAGENT, []
        if acp_kind == "execute":
            # bash 类工具的 pending 帧：命令尚未随流式 rawInput 到达，
            # 暂判 other 不瞎猜（§2.6.1），待命令到达后升级为精确行为
            return ACTION_OTHER, []
        return None

    def interpret_meta(self, meta: dict) -> str | None:
        """opencode/child-session → 子代理标识（title 优先，id 兜底）。"""
        child = meta.get("opencode/child-session")
        if isinstance(child, dict):
            label = child.get("title") or child.get("id")
            if label:
                return str(label)
        return None

    def child_session_of(self, meta: dict) -> tuple[str, str] | None:
        """opencode/child-session → (子代理 session id, 名称)。

        名称口径与 interpret_meta 一致（title 优先，id 兜底）；id 是登记键
        ——人工请求的 toolCallId 前缀就是它。载荷不是该形态返回 None。
        """
        child = meta.get("opencode/child-session")
        if isinstance(child, dict):
            session_id = child.get("id")
            label = child.get("title") or session_id
            if isinstance(session_id, str) and session_id and label:
                return session_id, str(label)
        return None

    def interpret_background(self, update: dict, tool_memory: dict) -> bool | None:
        """bash 的 rawInput.background = true → 后台任务标注。"""
        raw_input = update.get("rawInput")
        if isinstance(raw_input, dict) and raw_input.get("background") is True:
            return True
        return None
