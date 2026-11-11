"""cursor 补充通道采集器：磁盘发现 skills（CLI 内置技能目录）。

cursor 的 skills 无 ACP 来源（available_commands_update 是命令投影，不是
技能清单），磁盘来源是 `~/.cursor/skills-cursor/<技能名>/SKILL.md`
（CLI 随版本分发的内置技能，本机 2026-11-11 实测 10+ 个，随 CLI 自动更新，
目录内带 .sync-manifest.json 同步标记）。跨工具共享目录 `~/.agents/skills/`
的技能**不被 cursor 识别**（真机核实：三个共享技能名均未出现在会话命令
清单），不扫。目录不存在（CLI 未装或版本差异）按空处理并记 warning。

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
    """cursor 补充通道：CLI 内置技能目录的 skills 磁盘发现。"""

    channel = CHANNEL_CURSOR_FS

    def __init__(
        self,
        entry: object,
        home_resolver: Callable[[], str] | None = None,
    ) -> None:
        # entry 不使用（补充通道不 spawn）；保留签名与其他收集器一致
        self._home_resolver = home_resolver if home_resolver is not None else _default_home

    async def collect(self, cwd: str) -> ChannelResult:
        """采集 cursor 内置技能（cwd 不使用：CLI 技能目录与项目无关）。"""
        skills_dir = Path(self._home_resolver()) / "skills-cursor"
        warnings: list[str] = []
        if not skills_dir.is_dir():
            warnings.append(f"cursor 技能目录不存在，skills 未采集：{skills_dir}")
            return ChannelResult(channel=self.channel, skills=[], warnings=warnings)
        seen: set[str] = set()
        skills: list[SkillEntry] = []
        scan_skill_dir(skills_dir, include_flat=False, seen=seen, results=skills, accept=_accept)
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
