"""zcode 补充通道采集器：磁盘发现 skills / commands，并集补齐 models。

zcode 的 skills 与斜杠命令没有 RPC 来源，只存在于磁盘（对齐 zcode-acp 的
skill-discovery 扫描顺序与规则）：

    1. <zcode-home>/skills/*/SKILL.md          （用户级）
    2. ~/.agents/skills/*/SKILL.md             （跨工具共享目录）
    3. 启用的插件：<home>/cli/plugins/cache/<marketplace>/<plugin>/<最新版本>/skills/
       （插件开关读 <home>/cli/config.json 的 plugins.enabledPlugins，键形如
        "插件名@marketplace"；版本目录取最新）
    4. <cwd>/.agents/skills/*/SKILL.md         （项目级）

每个 SKILL.md 解析 frontmatter 的 name / description（解析与目录扫描走公共层
skill_md.py，本通道传 include_flat=False，不认扁平形态）；无 description 或
user-invocable=false 的跳过；<home>/cli/config.json 的 skills 表（键为
SKILL.md 绝对路径、enable=false）剔除；同名先到者优先。

zcode 的斜杠命令就是 skills 的投影（命令名带 $ 前缀，上游事实），
commands 与 skills 同步产出。models 从两份磁盘配置并集补齐（语义都是用户
自己配置的第三方 provider，供合并层补主通道的缺口）：v2/config.json 的
provider.<pid>.models 键集 + v2/provider_config.json 的 modelConfigRules
启用项；内置静态套餐目录（builtinProviderModelRules）是所有可能套餐的超集，
不代表用户可用，不进清单（Issue #38）——模型清单的权威来源是主通道账号
快照推送后的 create 应答。

敏感红线：两份配置里的 apiKey / baseURL / options 等字段一律不读不进输出；
SKILL.md 正文（frontmatter 之外的内容）不进输出。
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path

from baton.metadata.model import ChannelResult, CommandEntry, SkillEntry, normalize_text
from baton.metadata.skill_md import SkillCandidate, scan_skill_dir
from baton.providers.zcode.disk_models import latest_version_dir

CHANNEL_ZCODE_FS = "zcode-fs"


class ZcodeFsCollector:
    """zcode 补充通道：磁盘发现 skills / commands + 配置文件补 models。"""

    channel = CHANNEL_ZCODE_FS

    def __init__(
        self,
        entry: object,
        home_resolver: Callable[[], str] | None = None,
        shared_agents_dir: Path | None = None,
    ) -> None:
        # entry 不使用（补充通道不 spawn）；保留签名与其他收集器一致
        self._home_resolver = home_resolver if home_resolver is not None else _default_home
        # 跨工具共享目录（~/.agents/skills）：可注入以便测试与真实目录隔离
        self._shared_agents_dir = (
            shared_agents_dir
            if shared_agents_dir is not None
            else Path.home() / ".agents" / "skills"
        )

    async def collect(self, cwd: str) -> ChannelResult:
        """采集一个视角目录下的能力（cwd 决定项目级 skills 视图）。"""
        home = Path(self._home_resolver())
        cli_config = _read_json(home / "cli" / "config.json")
        disabled = _disabled_skill_paths(cli_config)
        enabled_plugins = _enabled_plugins(cli_config)

        seen: set[str] = set()
        skills: list[SkillEntry] = []

        def accept(candidate: SkillCandidate) -> SkillEntry | None:
            """zcode 专属的收录判定：disabled 剔除、有描述、user-invocable。"""
            if str(candidate.path.resolve()) in disabled:
                return None
            description = normalize_text(candidate.frontmatter.get("description", ""))
            if not description:
                return None  # 无描述的技能不对外（对齐上游）
            if candidate.frontmatter.get("user-invocable", "").lower() == "false":
                return None
            name = candidate.name
            return SkillEntry(id=name, name=name, description=description)

        scan_skill_dir(
            home / "skills", include_flat=False, seen=seen, results=skills, accept=accept
        )
        scan_skill_dir(
            self._shared_agents_dir, include_flat=False, seen=seen, results=skills, accept=accept
        )
        for marketplace, plugin in enabled_plugins:
            plugin_dir = home / "cli" / "plugins" / "cache" / marketplace / plugin
            latest = latest_version_dir(plugin_dir)
            if latest is not None:
                scan_skill_dir(
                    latest / "skills", include_flat=False, seen=seen, results=skills, accept=accept
                )
        scan_skill_dir(
            Path(cwd) / ".agents" / "skills",
            include_flat=False,
            seen=seen,
            results=skills,
            accept=accept,
        )

        commands = [
            CommandEntry(name=f"${skill.name}", description=skill.description) for skill in skills
        ]
        from baton.providers.zcode.disk_models import disk_models

        models, thought_levels = disk_models(home)
        return ChannelResult(
            channel=self.channel,
            models=models,
            skills=skills,
            commands=commands,
            thought_levels=thought_levels,
        )


def _default_home() -> str:
    """zcode 数据根目录：ZCODE_HOME 优先，缺省 ~/.zcode。"""
    return os.environ.get("ZCODE_HOME") or str(Path.home() / ".zcode")


def _read_json(path: Path) -> object:
    """读一个 JSON 配置文件；不存在 / 解析失败返回 None（尽力而为的发现）。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _disabled_skill_paths(cli_config: object) -> set[str]:
    """cli/config.json 里被显式关闭的 SKILL.md 绝对路径集合。"""
    disabled: set[str] = set()
    if not isinstance(cli_config, dict):
        return disabled
    skills = cli_config.get("skills")
    if not isinstance(skills, dict):
        return disabled
    for skill_path, cfg in skills.items():
        if isinstance(cfg, dict) and cfg.get("enable") is False and isinstance(skill_path, str):
            disabled.add(skill_path)
    return disabled


def _enabled_plugins(cli_config: object) -> list[tuple[str, str]]:
    """启用的插件列表：(marketplace, 插件名)，保持配置顺序。"""
    if not isinstance(cli_config, dict):
        return []
    plugins = cli_config.get("plugins")
    if not isinstance(plugins, dict):
        return []
    enabled = plugins.get("enabledPlugins")
    if not isinstance(enabled, dict):
        return []
    result: list[tuple[str, str]] = []
    for plugin_key, enabled_flag in enabled.items():
        if enabled_flag is not True or not isinstance(plugin_key, str):
            continue
        at_index = plugin_key.find("@")
        if at_index <= 0:
            continue
        result.append((plugin_key[at_index + 1 :], plugin_key[:at_index]))
    return result
