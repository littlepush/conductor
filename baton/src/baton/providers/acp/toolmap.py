"""工具行为归一化：通用映射表 + 参数嗅探（action / targets）。

映射优先级（设计文档 §2.6.1）：
1. provider 兼容补丁的显式映射（最准，补丁层在 resolve 之前自行处理）；
2. 本文件的内置通用映射表（跨 agent 常见工具名 + shell 命令启发式）；
3. agent 自带的 ACP kind 粗映射；
4. 兜底 other，raw 保留原始输入。

原则：尽力而为的翻译——判定不了就标 other，绝不瞎猜、绝不因映射失败丢事件。
"""

from __future__ import annotations

import os
import shlex

from baton.events import (
    ACTION_DELETE_FILE,
    ACTION_EDIT_FILE,
    ACTION_EXECUTE,
    ACTION_FETCH,
    ACTION_MOVE_FILE,
    ACTION_OTHER,
    ACTION_READ_FILE,
    ACTION_SEARCH,
    ACTION_SPAWN_SUBAGENT,
    ACTION_SWITCH_MODE,
    ACTION_THINK,
    ACTION_WRITE_FILE,
)

# ---- 第 2 层：内置通用工具名映射（小写匹配）----

NAME_ACTIONS: dict[str, str] = {
    # 读
    "read": ACTION_READ_FILE,
    "readfile": ACTION_READ_FILE,
    "cat": ACTION_READ_FILE,
    "head": ACTION_READ_FILE,
    "tail": ACTION_READ_FILE,
    "bat": ACTION_READ_FILE,
    "less": ACTION_READ_FILE,
    "view": ACTION_READ_FILE,
    # 写 / 改
    "write": ACTION_WRITE_FILE,
    "writefile": ACTION_WRITE_FILE,
    "tee": ACTION_WRITE_FILE,
    "edit": ACTION_EDIT_FILE,
    "editfile": ACTION_EDIT_FILE,
    "multiedit": ACTION_EDIT_FILE,
    "patch": ACTION_EDIT_FILE,
    "apply_patch": ACTION_EDIT_FILE,
    # 删 / 移
    "rm": ACTION_DELETE_FILE,
    "remove": ACTION_DELETE_FILE,
    "delete": ACTION_DELETE_FILE,
    "unlink": ACTION_DELETE_FILE,
    "mv": ACTION_MOVE_FILE,
    "move": ACTION_MOVE_FILE,
    "rename": ACTION_MOVE_FILE,
    # 搜
    "grep": ACTION_SEARCH,
    "rg": ACTION_SEARCH,
    "ripgrep": ACTION_SEARCH,
    "glob": ACTION_SEARCH,
    "find": ACTION_SEARCH,
    "search": ACTION_SEARCH,
    "ls": ACTION_SEARCH,
    # 执行
    "bash": ACTION_EXECUTE,
    "sh": ACTION_EXECUTE,
    "shell": ACTION_EXECUTE,
    "zsh": ACTION_EXECUTE,
    "execute": ACTION_EXECUTE,
    "exec": ACTION_EXECUTE,
    "run": ACTION_EXECUTE,
    "cmd": ACTION_EXECUTE,
    "powershell": ACTION_EXECUTE,
    # 想
    "think": ACTION_THINK,
    "plan": ACTION_THINK,
    "todowrite": ACTION_THINK,
    "todoread": ACTION_THINK,
    # 取
    "fetch": ACTION_FETCH,
    "webfetch": ACTION_FETCH,
    "curl": ACTION_FETCH,
    "wget": ACTION_FETCH,
    "http": ACTION_FETCH,
    # 派生 / 模式
    "task": ACTION_SPAWN_SUBAGENT,
    "agent": ACTION_SPAWN_SUBAGENT,
    "delegate": ACTION_SPAWN_SUBAGENT,
    "spawn": ACTION_SPAWN_SUBAGENT,
    "switch_mode": ACTION_SWITCH_MODE,
    "setmode": ACTION_SWITCH_MODE,
}

# ---- 第 3 层：ACP kind 粗映射（kind 与 action 同名集合的直接对应）----

KIND_ACTIONS: dict[str, str] = {
    "read": ACTION_READ_FILE,
    "edit": ACTION_EDIT_FILE,
    "delete": ACTION_DELETE_FILE,
    "move": ACTION_MOVE_FILE,
    "search": ACTION_SEARCH,
    "execute": ACTION_EXECUTE,
    "think": ACTION_THINK,
    "fetch": ACTION_FETCH,
    "switch_mode": ACTION_SWITCH_MODE,
    "other": ACTION_OTHER,
}

# ---- shell 命令嗅探：首 token → 行为 ----

_SNIFF_FIRST_TOKEN: dict[str, str] = {
    "cat": ACTION_READ_FILE,
    "head": ACTION_READ_FILE,
    "tail": ACTION_READ_FILE,
    "less": ACTION_READ_FILE,
    "bat": ACTION_READ_FILE,
    "nl": ACTION_READ_FILE,
    "wc": ACTION_READ_FILE,
    "tee": ACTION_WRITE_FILE,
    "cp": ACTION_WRITE_FILE,
    "dd": ACTION_WRITE_FILE,
    "rm": ACTION_DELETE_FILE,
    "rmdir": ACTION_DELETE_FILE,
    "mv": ACTION_MOVE_FILE,
    "rename": ACTION_MOVE_FILE,
    "grep": ACTION_SEARCH,
    "rg": ACTION_SEARCH,
    "find": ACTION_SEARCH,
    "fd": ACTION_SEARCH,
    "ls": ACTION_SEARCH,
    "curl": ACTION_FETCH,
    "wget": ACTION_FETCH,
    "git": ACTION_EXECUTE,
    "make": ACTION_EXECUTE,
    "uv": ACTION_EXECUTE,
    "npm": ACTION_EXECUTE,
    "pnpm": ACTION_EXECUTE,
    "python": ACTION_EXECUTE,
    "python3": ACTION_EXECUTE,
}

# 常见非路径首词的白名单：嗅探 targets 时跳过明显的命令词
_COMMAND_WORDS = {
    "sudo",
    "env",
    "nohup",
    "xargs",
    "timeout",
    "nice",
    "time",
    *_SNIFF_FIRST_TOKEN.keys(),
}


def resolve(
    name: str | None, raw_input: object, acp_kind: str | None, workdir: str
) -> tuple[str, list[str]]:
    """按优先级映射一个工具调用 → (action, targets)。

    name      工具的程序名（ACP ToolCall.name，缺则用 title）
    raw_input 工具原始入参（任意 JSON 值，通常是 dict）
    acp_kind  agent 自报的 ACP kind（可能为 None）
    workdir   相对路径的解析基准（--workdir）
    """
    action = ACTION_OTHER
    lowered = (name or "").strip().lower()

    # 第 2 层：通用工具名映射（shell 类工具再嗅探参数）
    if lowered in _SHELL_LIKE:
        command = _find_command_string(raw_input)
        if command:
            action = sniff_shell_command(command)
        elif lowered in NAME_ACTIONS:
            action = NAME_ACTIONS[lowered]
    elif lowered in NAME_ACTIONS:
        action = NAME_ACTIONS[lowered]

    # 第 3 层：ACP kind 粗映射（映射仍为 other 时才看）
    if action == ACTION_OTHER and acp_kind:
        action = KIND_ACTIONS.get(acp_kind, ACTION_OTHER)

    # 第 4 层：兜底 other（由初始值承担）
    return action, extract_targets(raw_input, workdir)


_SHELL_LIKE = {"bash", "sh", "shell", "zsh", "execute", "exec", "run", "cmd", "powershell"}


def sniff_shell_command(command: str) -> str:
    """对 shell 命令串嗅探行为（sed -i vs sed -n 等），供补丁与内置映射共用。"""
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    if not tokens:
        return ACTION_OTHER
    head = tokens[0]
    # 重定向写文件：cmd ... > file（无引号简化判断）
    if ">" in command and "grep" not in head and "rg" not in head:
        return ACTION_WRITE_FILE
    # sed 的两种面孔
    if head == "sed":
        flags = [t for t in tokens[1:] if t.startswith("-")]
        if any(f.startswith(("-i", "--in-place")) for f in flags):
            return ACTION_EDIT_FILE
        return ACTION_READ_FILE
    # awk 原地改
    if head == "awk" and any(t.startswith(("-i", "--include")) for t in tokens[1:]):
        return ACTION_EDIT_FILE
    if head in _SNIFF_FIRST_TOKEN:
        return _SNIFF_FIRST_TOKEN[head]
    return ACTION_EXECUTE


def command_path_tokens(command: str) -> list[str]:
    """从命令串挑出像路径的 token（相对路径，绝对化由调用方按 workdir 处理）。"""
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    return _tokens_to_paths(tokens) if tokens else []


def to_absolute(path: str, workdir: str) -> str:
    """相对路径按 workdir 解析为绝对路径；已是绝对路径原样规范化。"""
    if os.path.isabs(path):
        return os.path.normpath(path)
    return os.path.normpath(os.path.join(workdir, path))


def _find_command_string(raw_input: object) -> str | None:
    """从工具入参里找命令串（常见键名，尽量不猜）。"""
    if not isinstance(raw_input, dict):
        return None
    for key in ("command", "cmd", "script", "shell"):
        value = raw_input.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return None


def clean_targets(targets: list[str], workdir: str) -> list[str]:
    """过滤掉不能当"改动文件"上报的 targets：工作目录本身与目录路径。

    背景（GitLab Issue #40）：opencode 的 shell 工具会把当前目录上报为 location，
    合并进 targets 后展示端把它当"改动文件"列出，点击按文件读取必然 404。
    目录本身（os.path.isdir 命中）同样不是文件，一并过滤。
    """
    workdir_abs = os.path.abspath(workdir)
    cleaned: list[str] = []
    for path in targets:
        abs_path = os.path.abspath(path)
        if abs_path == workdir_abs:
            continue
        if os.path.isdir(abs_path):
            continue
        if path not in cleaned:
            cleaned.append(path)
    return cleaned


def extract_targets(raw_input: object, workdir: str) -> list[str]:
    """尽力从工具入参提取目标文件路径，统一解析为绝对路径，去重保序。"""
    paths: list[str] = []

    def push(value: object) -> None:
        if isinstance(value, str) and value.strip():
            paths.append(to_absolute(value.strip(), workdir))

    if isinstance(raw_input, dict):
        for key in ("file_path", "path", "target_file", "filepath", "file", "notebook_path"):
            value = raw_input.get(key)
            if isinstance(value, str):
                push(value)
            elif isinstance(value, list):
                for item in value:
                    push(item)
        # shell 命令串里的路径状 token
        command = _find_command_string(raw_input)
        if command:
            for token in _path_like_tokens(command):
                push(token)
    elif isinstance(raw_input, list):
        for item in raw_input:
            push(item)
    elif isinstance(raw_input, str):
        for token in _path_like_tokens(raw_input):
            push(token)

    # 去重保序
    seen: set[str] = set()
    unique = [to_absolute(p, workdir) for p in paths if not (p in seen or seen.add(p))]
    return unique


def _path_like_tokens(command: str) -> list[str]:
    """从命令串里挑出像路径的 token：含 / 或带常见后缀，且不是命令词、不是纯选项。"""
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    if not tokens:
        return []
    return _tokens_to_paths(tokens)


def _tokens_to_paths(tokens: list[str]) -> list[str]:
    head = tokens[0]
    # sed / awk 的脚本表达式、grep / rg 的 pattern 不是路径，嗅探时跳过
    if head in {"sed", "awk", "grep", "egrep", "rg", "find"}:
        tokens = _drop_pattern_token(tokens)

    result: list[str] = []
    for token in tokens:
        starts_with_dash = token.startswith("-")
        looks_like_flag = "=" in token and not token.startswith(("/", "./", "../"))
        if starts_with_dash or looks_like_flag:
            continue
        lowered = token.lower()
        if lowered in _COMMAND_WORDS:
            continue
        if "/" in token or "." in os.path.basename(token):
            result.append(token)
    return result


def _drop_pattern_token(tokens: list[str]) -> list[str]:
    """丢掉第一个非选项 token（sed/awk 的脚本表达式或 grep/rg 的 pattern）。

    空串 token（如 macOS `sed -i ''` 的备份扩展参数）不算内容，一并跳过。
    """
    for index, token in enumerate(tokens[1:], start=1):
        if token.strip() and not token.startswith("-"):
            return [*tokens[:index], *tokens[index + 1 :]]
    return tokens
