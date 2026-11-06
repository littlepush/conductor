"""kimi 本地会话标题读回（catalog 声明 title_read="kimi-state" 的实现）。

为什么需要读回（2026-11-06 真机调研结论，详见 baton/docs/providers.md）：

1. kimi 的 ACP 适配层有 session_info_update 推送（metadata 的 title 变化即推，
   无能力门控），但标题「生成」的触发点全部在它自己的 UI 层——TUI 的
   handleTurnEnded 与桌面端会话视图的 firstTurn 收尾；无头 ACP 模式（baton
   走的 `kimi acp`）里没有任何东西生成标题，titleKind 停在 replaceable
   （原始 prompt 占位）。
2. kimi 的会话锁是独占的（本机探针实测：会话被在途实例持有时 session/resume
   报 "in use by another Kimi Code CLI instance"）——baton 活着的窗口内别的
   kimi 实例改不了标题，生成标题的 session_info_update 推送在本链路上等价于
   收不到（建会话时的 replaceable 占位推送仍会到达，由 acp/normalizer 按本
   模块复核过滤，不走这里）。
3. 所以标题只能在两次 turn 之间被别的 kimi 实例（TUI / 桌面端）生成，落进
   本地 state.json；baton 在下一次 resume 建连时从这里读回、经既有
   session_title 事件补报（app.py establish 的兜底通道，与 zcode 的
   session/read 兜底同形）。

读回规则：只认有信息量的来源——titleKind=="generated" 或 isCustomTitle==true
（自定义标题）；replaceable（prompt 占位）与缺文件 / 损坏一律 None，占位标题
与 server 自己的截断派生重复，上报只会制造噪音。

路径定位与 KIMI_CODE_HOME 解析复用 providers/kimi_telemetry.py 的既有逻辑
（kimi-wire 遥测同款），两处对同一目录布局的认知保持一份。
"""

from __future__ import annotations

import json
from pathlib import Path

from baton.providers.kimi_telemetry import _find_session_dir, _resolve_kimi_home


def read_initial_title(
    agent_session_id: str, *, kimi_home: str | Path | None = None
) -> dict | None:
    """读 kimi 本地 state.json 的会话标题（{"title", "source"}），无可上报时 None。

    kimi_home 含义与 kimi_telemetry 相同：显式参数（测试注入）优先，其次
    环境变量 KIMI_CODE_HOME，缺省 ~/.kimi-code。读不到 / 不该上报都返回
    None，绝不抛（标题是旁路信息，失败静默即可）。
    """
    if not agent_session_id:
        return None
    session_dir = _find_session_dir(_resolve_kimi_home(kimi_home), agent_session_id)
    if session_dir is None:
        return None
    state_path = session_dir / "state.json"
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict):
        return None
    title = state.get("title")
    if not isinstance(title, str) or not title.strip():
        return None
    title_kind = state.get("titleKind")
    if state.get("isCustomTitle") is True:
        return {"title": title, "source": "custom"}
    if title_kind == "generated":
        return {"title": title, "source": "generated"}
    # replaceable / 未知 kind：占位标题，不报
    return None
