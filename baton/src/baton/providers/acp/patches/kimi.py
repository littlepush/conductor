"""kimi code 兼容补丁（kimi 2.1.1 实测，详见 baton/docs/providers.md）。

实测差异与翻译（规则只覆盖已观测形态，只翻译、不发明）：
- 流式片段帧：pending 帧后约 9~10 帧 tool_call_update（in_progress），无 rawInput，
  content（嵌套文本）是入参 JSON 的全量累积快照（每帧重复至今为止的全部文本），
  不是增量 → 整帧丢弃；完整入参随后随带 rawInput 的帧到达，信息不丢；
- 工具帧 content 是嵌套结构：kimi 把 MCP 内容块多包了一层
  {"type": "content", "content": {...}}（ACP 规范要求 content 直接是内容块
  列表；opencode 是扁平的）→ 把内层内容块提出来拼回标准扁平形态；
- Bash 类工具：title 被 "Running: <命令>" 覆盖，内置映射失去工具名基准，
  行为判定以 rawInput.command 嗅探为准（sed -n → read_file 这类区分由此保住）；
  pending 帧暂无 command 时暂判 other 不瞎猜（待命令到达后升级，与 opencode
  补丁同思路）。
"""

from __future__ import annotations

import shlex

from baton.events import ACTION_OTHER
from baton.providers.acp.patches import AgentMatcher
from baton.providers.acp.toolmap import command_path_tokens, sniff_shell_command

# 嗅探结果属于「文件类行为」的集合：只有这些命令才做无扩展名文件名的兜底提取
_FILE_ACTIONS = {
    "read_file",
    "write_file",
    "edit_file",
    "delete_file",
    "move_file",
    "search",
}


def _command_targets(command: str, action: str) -> list[str]:
    """从命令串提取目标路径（相对路径，绝对化由 normalizer 处理）。

    优先走通用启发式 command_path_tokens（识别含 / 或带扩展名的 token）；
    对判成文件类行为的命令，通用启发式可能漏掉无扩展名的短文件名
    （如 sed -n '1p' f 的 f），此时按参数位置兜底：去掉选项与脚本表达式 /
    pattern 后剩下的 token 即目标。执行类命令（git push 等）不做兜底，
    避免把普通参数误标成文件。
    """
    targets = command_path_tokens(command)
    if targets or action not in _FILE_ACTIONS:
        return targets
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    if not tokens:
        return []
    head, rest = tokens[0], tokens[1:]
    kept = [t for t in rest if t and not t.startswith("-")]
    # sed / awk / grep / rg / find 的第一个非选项 token 是表达式或 pattern，不是路径
    if head in {"sed", "awk", "grep", "egrep", "rg", "find"} and kept:
        kept = kept[1:]
    return kept


def _is_nested_text_content(content: object) -> bool:
    """判定 content 是否全部是嵌套文本项（丢帧条件，D4：只丢已观测的累积快照形态）。

    非空列表且每项形如 {"type": "content", "content": {"type": "text", …}}
    才算；嵌套非文本项（未知形态）不算，宁可保留也不误丢。
    """
    if not isinstance(content, list) or not content:
        return False
    for item in content:
        if not isinstance(item, dict) or item.get("type") != "content":
            return False
        inner = item.get("content")
        if not isinstance(inner, dict) or inner.get("type") != "text":
            return False
    return True


def _unnest_content(content: object) -> object | None:
    """把 kimi 的嵌套内容块列表解回标准扁平形态。

    嵌套形态：列表项形如 {"type": "content", "content": {...}}（实测发现 2）。
    全部项都是嵌套形态时提出来层内容块拼回列表并返回；有任何一项不是该形态
    （或 content 本身不是列表）返回 None 表示无需改写、原样保留。
    """
    if not isinstance(content, list) or not content:
        return None
    inner_blocks: list[dict] = []
    for item in content:
        if not isinstance(item, dict) or item.get("type") != "content":
            return None
        inner = item.get("content")
        if not isinstance(inner, dict):
            return None
        inner_blocks.append(inner)
    return inner_blocks


class KimiPatch:
    """针对 kimi code CLI ACP 实现差异的兼容补丁。"""

    name = "kimi"
    applies_to = AgentMatcher(agent_name="Kimi Code CLI")

    def rewrite_initialize_result(self, raw: dict) -> dict | None:
        """实测无需改写（能力广播与真实行为一致）。"""
        return None

    def rewrite_session_update(self, raw: dict) -> dict | list[dict] | None:
        """两个翻译：丢弃流式片段帧 / content 解嵌套。

        - 丢弃：tool_call_update + in_progress + 无 rawInput + content 非空
          且全部是嵌套文本项（实测发现 2/3 的累积快照形态）→ 返回空列表
          整帧吞掉。完整入参随后随带 rawInput 的帧到达，信息不丢；
        - 解嵌套：保留的 tool 帧若 content 是嵌套形态 → 把内层内容块提出来
          拼回标准扁平列表（completed 帧的真实输出因此以标准 {"type":"text"}
          到达事件流）；无此形态则原样（返回 None）。
        """
        if raw.get("sessionUpdate") not in ("tool_call", "tool_call_update"):
            return None
        content = raw.get("content")
        is_fragment = (
            raw.get("sessionUpdate") == "tool_call_update"
            and raw.get("status") == "in_progress"
            and "rawInput" not in raw
            and _is_nested_text_content(content)
        )
        if is_fragment:
            return []
        flattened = _unnest_content(content)
        if flattened is None:
            return None
        return {**raw, "content": flattened}

    def rewrite_prompt_blocks(self, blocks: list[dict]) -> list[dict] | None:
        """实测无需改写（text 块直达）。"""
        return None

    def resolve_tool_action(
        self, name: str, raw_input: object, acp_kind: str | None
    ) -> tuple[str, list[str]] | None:
        """按命令串判断工具行为（title 已被 "Running: …" 覆盖，无工具名基准）。

        - rawInput 含非空 command → 命令串嗅探（sed -n → read_file 等）；
        - kind=execute 且暂无 command（pending 帧）→ 暂判 other 不瞎猜，
          待命令到达后升级（normalizer 的 action 非 other 即固定，提前按
          title="Bash" 判 execute 会锁死精确行为）；
        - 其余 → None 交回内置通用映射表。
        targets 返回相对路径，由 normalizer 统一按 workdir 绝对化。
        """
        if isinstance(raw_input, dict):
            command = raw_input.get("command")
            if isinstance(command, str) and command.strip():
                action = sniff_shell_command(command)
                return action, _command_targets(command, action)
        if acp_kind == "execute":
            return ACTION_OTHER, []
        return None

    def interpret_meta(self, meta: dict) -> str | None:
        """私有信号未实测，不翻译。"""
        return None

    def interpret_background(self, update: dict, tool_memory: dict) -> bool | None:
        """私有信号未实测，不翻译。"""
        return None
