"""zcode provider 的 mode 词汇表与默认值（对齐 zcode-acp 上游事实）。

zcode 的执行模式（session 的 mode 字段）是一个固定词表：plan / build / edit /
guarded / yolo。协议的 settings.mode 只报当前值、不报可用列表，词表由本模块
持有（与 zcode-acp 的 buildModes 相同的五个值）：

- plan   规划模式，只读不改文件；
- build  常规开发模式；
- edit   编辑模式；
- guarded 3.15.1 新增：yolo 语义 + 对识别出的危险 shell 命令做一次性确认；
- yolo   全放行（full access 语义，默认用它——免去每次工具调用都要等人工答复）。

`auto` 在上游属于内部取值，不对外提供。
"""

from __future__ import annotations

# 会话创建时的默认 mode：yolo = 全放行，工具调用不产生人工请求（与 opencode
# 条目语义对齐）。
DEFAULT_MODE = "yolo"

# mode 词表（顺序即展示顺序）；display 是人类可读名（首字母大写，与上游一致）。
MODE_VOCABULARY: tuple[str, ...] = ("plan", "build", "edit", "guarded", "yolo")

_MODE_DISPLAY = {
    "plan": "Plan",
    "build": "Build",
    "edit": "Edit",
    "guarded": "Guarded",
    "yolo": "Yolo",
}


def mode_display(mode: str) -> str:
    """mode 的展示名；词表外的取值原样返回（上游可能新增，不瞎猜）。"""
    return _MODE_DISPLAY.get(mode, mode)
