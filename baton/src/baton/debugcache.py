"""probe 模式的本地 debug 缓存。

位置：~/.conductor/baton/debug/<session>.json，内容为 provider → agent_session_id
的映射。probe 启动时读缓存：命中则 resume / load，未命中则 new 并写回——与正式模式
的 binding 交换逻辑同构，只是存储位置从 server 换成本地文件（设计文档 §3.4）。

边界声明：debug 缓存是调试便利设施——格式私有、可随时删除、不参与正式协议。
「baton 零存储」指正式模式（run）不落任何本地状态；这是明确标注的调试例外。

环境变量 BATON_HOME 可把根目录从 ~/.conductor 挪走（多环境与测试隔离用）。
"""

from __future__ import annotations

import json
import os
from pathlib import Path


def default_root() -> Path:
    """baton 本地数据根目录（决策 20：归 ~/.conductor/baton/）。"""
    home = os.environ.get("BATON_HOME")
    base = Path(home) if home else Path.home() / ".conductor"
    return base / "baton"


class DebugCache:
    """按 chat session 存 provider → agent_session_id 映射的本地文件缓存。"""

    def __init__(self, root: Path | None = None) -> None:
        self._dir = (root or default_root()) / "debug"

    def _path(self, session_id: str) -> Path:
        return self._dir / f"{session_id}.json"

    def load(self, session_id: str) -> dict[str, str]:
        """读取一个 chat session 的全部 binding；文件缺失或损坏按空处理。"""
        path = self._path(session_id)
        if not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(raw, dict):
            return {}
        return {str(k): str(v) for k, v in raw.items()}

    def store(self, session_id: str, provider: str, agent_session_id: str) -> None:
        """写回一条 binding（等价于正式模式的 binding PUT）。"""
        data = self.load(session_id)
        data[provider] = agent_session_id
        self._dir.mkdir(parents=True, exist_ok=True)
        self._path(session_id).write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def clear(self, session_id: str) -> None:
        """清除一个 chat session 的缓存（--fresh 用）。文件不存在视为已清除。"""
        self._path(session_id).unlink(missing_ok=True)
