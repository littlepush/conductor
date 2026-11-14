"""cursor 补充通道采集器：磁盘发现 skills（CLI 技能源全目录）。

cursor 的 skills 无 ACP 技能源（available_commands_update 是命令投影，不是
技能清单），磁盘来源按 CLI 技能源定义扫描（2026.11.11-b912975 版 index.js
的技能源列表，顺序照抄；Issue #173：2026-11-13 真机核实 cursor 已识别
跨工具共享目录）：

    1. <cursor根>/skills/          （cursor 用户个人技能）
    2. ~/.claude/skills/           （claude code 用户技能目录）
    3. ~/.codex/skills/
    4. ~/.grok/skills/
    5. ~/.agents/skills/           （跨工具共享目录；固定真实系统主目录，
                                    不随 CURSOR_CONFIG_DIR 转移）
    6. <cursor根>/skills-cursor/   （CLI 随版本分发的内置技能，随 CLI 自动
                                    更新，目录内带 .sync-manifest.json）

同名技能先到者优先（共用去重集合；扫描顺序与 cursor 自身的技能源列表
一致，扫描结果与 cursor 会话内的技能清单对齐）。

cursor 根目录缺省 ~/.cursor，可被 CURSOR_CONFIG_DIR 转移（与登录探测、
CLI 数据同根）；第 2–5 层的目录在真实系统主目录下，不受 CURSOR_CONFIG_DIR
影响（构造参数可注入以便测试与真实目录隔离）。目录不存在按空处理（各机器
的目录存在性本就有差异）；全部源目录都不存在（CLI 未装）记一条 warning，
保持采集结果为零时的可见性。

收录规则（复用 skill_md.py 公共实现，目录形态）：frontmatter 的
name / description 必填（缺任一跳过），id = name = frontmatter name。

cursor-fs 只产出 skills；models / agents / commands / thought_levels 恒空：
models 与 agents（执行模式）来自 ACP 主通道的 configOptions，commands 来自
available_commands_update 通知（providers.md「cursor provider」实测记录），
职责不重叠。

敏感红线：SKILL.md 正文（frontmatter 之外的内容）不进输出。
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from baton.metadata.model import ChannelResult, SkillEntry, normalize_text
from baton.metadata.skill_md import SkillCandidate, scan_skill_dir

CHANNEL_CURSOR_FS = "cursor-fs"


class CursorFsCollector:
    """cursor 补充通道：CLI 技能源全目录的 skills 磁盘发现。"""

    channel = CHANNEL_CURSOR_FS

    def __init__(
        self,
        entry: object,
        home_resolver: Callable[[], str] | None = None,
        external_home_resolver: Callable[[], Path] | None = None,
    ) -> None:
        # entry 不使用（补充通道不 spawn）；保留签名与其他收集器一致
        self._home_resolver = home_resolver if home_resolver is not None else _default_home
        # 外部工具目录（.claude / .codex / .grok / .agents）的基目录：固定真实
        # 系统主目录，不随 CURSOR_CONFIG_DIR 转移（同 kimi-fs 的共享目录约定）
        self._external_home_resolver = (
            external_home_resolver if external_home_resolver is not None else Path.home
        )

    async def collect(self, cwd: str) -> ChannelResult:
        """采集 cursor 技能源全目录技能（cwd 不使用：技能目录与项目无关）。"""
        cursor_root = Path(self._home_resolver())
        external_home = self._external_home_resolver()
        warnings: list[str] = []
        # 扫描源与顺序照抄 cursor CLI 的技能源列表（2026.11.11-b912975），
        # 先到者优先：同名技能按 cursor 自身的合并顺序取第一个来源
        sources = [
            cursor_root / "skills",
            external_home / ".claude" / "skills",
            external_home / ".codex" / "skills",
            external_home / ".grok" / "skills",
            external_home / ".agents" / "skills",
            cursor_root / "skills-cursor",
        ]
        existing = [path for path in sources if path.is_dir()]
        if not existing:
            warnings.append(
                f"none of the cursor skill source directories exist, skills not "
                f"collected: {', '.join(str(p) for p in sources)}"
            )
            return ChannelResult(channel=self.channel, skills=[], warnings=warnings)
        seen: set[str] = set()
        skills: list[SkillEntry] = []
        for source in existing:
            scan_skill_dir(source, include_flat=False, seen=seen, results=skills, accept=_accept)
        return ChannelResult(channel=self.channel, skills=skills, warnings=warnings)


def _default_home() -> str:
    """cursor 配置根目录（与登录探测、CLI 数据同根）：缺省 ~/.cursor。"""
    return os.environ.get("CURSOR_CONFIG_DIR") or str(Path.home() / ".cursor")


def _accept(candidate: SkillCandidate) -> SkillEntry | None:
    """收录判定（目录形态）：name / description 必填，缺任一跳过。"""
    if candidate.flat:
        return None  # cursor 技能只有目录形态（SKILL.md 在技能目录内）
    name = candidate.frontmatter.get("name", "").strip()
    description = normalize_text(candidate.frontmatter.get("description", ""))
    if not name or not description:
        return None
    return SkillEntry(id=name, name=name, description=description)
