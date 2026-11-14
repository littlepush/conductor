"""kimi 补充通道采集器：磁盘发现 skills（用户级双目录 + 启用插件）。

kimi 的 skills 没有 ACP 来源（ACP 协议无此概念，主通道结构性恒空），只存在
于磁盘（官方文档 Agent Skills / Plugins），扫描源与顺序（先到者优先，同名
去重）：

    1. $KIMI_CODE_HOME/skills/   （kimi 专属；环境变量未设或为空串时用
                                  ~/.kimi-code/skills/，与 auth_probe=kimi
                                  登录探测判据一致）
    2. ~/.agents/skills/         （跨工具共享目录；官方明确不随 KIMI_CODE_HOME
                                  转移，固定真实系统主目录，构造可注入）
    3. 启用插件的技能             （<home>/plugins/installed.json 声明顺序逐个解析）

用户级两个目录同一套收录规则，目录形态与扁平形态都认（include_flat=True）：
目录形态 frontmatter 的 name / description 必填（官方规定缺任一即解析失败），
缺则跳过；扁平形态 name 回退文件名去 .md，description 回退正文首个非空行
（先归一再截 240 字符）；type 字段存在且取值不在 {prompt, inline, flow} 内
跳过（官方「其他值跳过」）；id = name = frontmatter name（裸名）。

插件的收录规则：
    - installed.json 逐条取 id / root / enabled，仅 enabled: true 的插件参与；
      root 字段原样交给路径处理，不做相对路径解析（本机 2026-11-05 三插件
      实测 root 恒为绝对路径，将来出现其他形态按实测记录复核，不自造规则）；
    - manifest 读 <root>/kimi.plugin.json，备选 <root>/.kimi-plugin/plugin.json；
      两者都无 → 该插件无技能（正常情况，不告警）；
    - manifest 的 skills 字段：字符串 / 数组逐路径，统一规则是「<root>/<路径>
      直接含 SKILL.md 即技能目录，否则当技能父目录逐直接子目录收录」（本机
      实测的字符串与数组两种形态被同一条规则覆盖）；省略 → 插件根的 SKILL.md
      是唯一技能根（官方明文）；插件内不处理扁平 .md 形态（官方插件示例均为
      目录形态）；
    - 插件技能的 id / name = <插件id>:<frontmatter name>（kimi 会话内以限定名
      列出与调用，验收基准是会话内清单，裸名对不上）；description 不加前缀；
      带前缀后插件技能与用户级裸名技能天然不冲突；同一插件内同名先到者优先。

warning 策略（失败降级但保可见性，D6）：installed.json 缺失或损坏 → 该来源
按空处理并记一条 warning；插件 skills 路径无效（目录不存在，或目录内既无
SKILL.md 也无含 SKILL.md 的子目录，即产出零技能）→ 记一条 warning 指明
插件 id 与路径。插件侧异常若静默，会重蹈「清单偏少且无感」的隐蔽性。

kimi-fs 只产出 skills，models / agents / commands / thought_levels 恒空：
kimi 的斜杠命令经 ACP 主通道的 available_commands_update 通知上报（providers.md
已有实测），zcode 的 $ 前缀投影是 zcode 上游事实，职责不重叠（D5）。

敏感红线：SKILL.md 正文（frontmatter 之外的内容）不进输出；扁平形态的正文
首行只作 description 回退素材，归一截断后进 description 字段。
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path

from baton.metadata.model import ChannelResult, SkillEntry, normalize_text
from baton.metadata.skill_md import (
    FLAT_DESCRIPTION_MAX_CHARS,
    SkillCandidate,
    parse_frontmatter,
    scan_skill_dir,
)

CHANNEL_KIMI_FS = "kimi-fs"

# frontmatter type 字段的合法取值（官方：缺省 prompt，其他值跳过）
_ALLOWED_TYPES = frozenset({"prompt", "inline", "flow"})


class KimiFsCollector:
    """kimi 补充通道：用户级双目录 + 启用插件的 skills 磁盘发现。"""

    channel = CHANNEL_KIMI_FS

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
        """采集 kimi 用户级技能（cwd 不使用：本期不做项目级，计划 D7）。"""
        home = Path(self._home_resolver())
        warnings: list[str] = []
        seen: set[str] = set()
        skills: list[SkillEntry] = []

        scan_skill_dir(
            home / "skills", include_flat=True, seen=seen, results=skills, accept=_user_accept
        )
        scan_skill_dir(
            self._shared_agents_dir,
            include_flat=True,
            seen=seen,
            results=skills,
            accept=_user_accept,
        )
        _collect_plugin_skills(home, skills, warnings)

        return ChannelResult(channel=self.channel, skills=skills, warnings=warnings)


def _default_home() -> str:
    """kimi 数据根目录：KIMI_CODE_HOME 优先（空字符串按未设置），缺省 ~/.kimi-code。"""
    return os.environ.get("KIMI_CODE_HOME") or str(Path.home() / ".kimi-code")


def _read_json(path: Path) -> object:
    """读一个 JSON 文件；不存在 / 解析失败 / 编码错误返回 None（尽力而为）。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _type_allowed(frontmatter: dict[str, str]) -> bool:
    """type 字段缺省视为 prompt；存在且取值不在允许集合内 → 不收录（官方「其他值跳过」）。"""
    return frontmatter.get("type", "prompt").strip() in _ALLOWED_TYPES


def _user_accept(candidate: SkillCandidate) -> SkillEntry | None:
    """用户级目录（专属 + 共享）的收录判定：type 过滤 + 形态各自的必填/回退规则。"""
    if not _type_allowed(candidate.frontmatter):
        return None
    description = normalize_text(candidate.frontmatter.get("description", ""))
    if candidate.flat:
        # 扁平形态：name 回退文件名去 .md（SkillCandidate.name 已实现）；
        # description 缺失（含空值）回退正文首个非空行，先归一再截 240 字符
        if not description:
            description = normalize_text(candidate.body_first_line)[:FLAT_DESCRIPTION_MAX_CHARS]
    else:
        # 目录形态：官方规定 name / description 必填，缺任一即解析失败 → 跳过
        if not candidate.frontmatter.get("name", "").strip() or not description:
            return None
    if not description:
        return None  # 扁平形态正文也为空时无描述不对外（对齐两通道既有策略）
    name = candidate.name
    return SkillEntry(id=name, name=name, description=description)


def _collect_plugin_skills(home: Path, skills: list[SkillEntry], warnings: list[str]) -> None:
    """第 3 层：启用插件的技能。installed.json 声明顺序逐个插件解析。"""
    installed_path = home / "plugins" / "installed.json"
    installed = _read_json(installed_path)
    plugins = installed.get("plugins") if isinstance(installed, dict) else None
    if not isinstance(plugins, list):
        # 文件缺失或损坏都走这里：该来源按空处理并记一条 warning（便于排查）
        warnings.append(
            f"kimi plugin list missing or broken, plugin skills not collected: {installed_path}"
        )
        return
    for item in plugins:
        if not isinstance(item, dict):
            continue
        plugin_id = item.get("id")
        root_value = item.get("root")
        if not isinstance(plugin_id, str) or not plugin_id:
            continue
        if not isinstance(root_value, str) or not root_value:
            continue
        if item.get("enabled") is not True:
            continue  # 仅启用的插件参与扫描
        # root 原样交给路径处理，不做相对路径解析（实测恒为绝对路径）
        _collect_one_plugin(plugin_id, Path(root_value), skills, warnings)


def _collect_one_plugin(
    plugin_id: str,
    root: Path,
    skills: list[SkillEntry],
    warnings: list[str],
) -> None:
    """一个启用插件：读 manifest → 解析 skills 字段 → 逐技能目录收录（带前缀）。"""
    manifest = _read_manifest(root)
    if manifest is None:
        return  # 两处 manifest 都没有 → 该插件无技能（正常情况，不告警）
    accept = _make_plugin_accept(plugin_id)
    # 同一插件内同名技能先到者优先；不同插件因前缀不同天然不冲突，
    # 所以去重集合每插件独立（不与用户级裸名 seen 混用）
    seen: set[str] = set()
    for skill_dir in _plugin_skill_dirs(plugin_id, root, manifest, warnings):
        skill_md = skill_dir / "SKILL.md"
        frontmatter = parse_frontmatter(skill_md)
        if frontmatter is None:
            continue  # 读不了或无 frontmatter 的目录形态不收录
        candidate = SkillCandidate(
            path=skill_md, frontmatter=frontmatter, fallback_name=skill_dir.name
        )
        if candidate.name in seen:
            continue
        entry = accept(candidate)
        if entry is None:
            continue
        seen.add(candidate.name)
        skills.append(entry)


def _read_manifest(root: Path) -> dict | None:
    """读插件 manifest：kimi.plugin.json 优先，.kimi-plugin/plugin.json 备选。"""
    for candidate in (root / "kimi.plugin.json", root / ".kimi-plugin" / "plugin.json"):
        data = _read_json(candidate)
        if isinstance(data, dict):
            return data
    return None


def _plugin_skill_dirs(
    plugin_id: str,
    root: Path,
    manifest: dict,
    warnings: list[str],
) -> list[Path]:
    """manifest 的 skills 字段 → 技能目录列表（三种形态，见模块说明）。"""
    paths_field = manifest.get("skills")
    if paths_field is None:
        # 省略：插件根的 SKILL.md 是唯一技能根（官方明文，不递归子目录）
        if (root / "SKILL.md").is_file():
            return [root]
        warnings.append(
            f"kimi plugin {plugin_id} has no skill root ({root}/SKILL.md does not exist)"
        )
        return []
    if isinstance(paths_field, str):
        rel_paths = [paths_field]
    elif isinstance(paths_field, list):
        rel_paths = [item for item in paths_field if isinstance(item, str)]
    else:
        warnings.append(
            f"kimi plugin {plugin_id} has an unexpected skills field type, "
            f"not collected: {type(paths_field).__name__}"
        )
        return []
    return _resolve_skill_dirs(plugin_id, root, rel_paths, warnings)


def _resolve_skill_dirs(
    plugin_id: str,
    root: Path,
    rel_paths: list[str],
    warnings: list[str],
) -> list[Path]:
    """统一路径规则：<root>/<路径> 直接含 SKILL.md 即技能目录，否则当技能父目录逐子目录。

    路径无效（目录不存在，或产出零技能）记 warning 指明插件 id 与路径。
    """
    skill_dirs: list[Path] = []
    for rel in rel_paths:
        base = root / rel
        if not base.is_dir():
            warnings.append(
                f"kimi plugin {plugin_id} skills path is invalid (directory does not exist): {base}"
            )
            continue
        if (base / "SKILL.md").is_file():
            skill_dirs.append(base)
            continue
        children = _skill_children(base)
        if not children:
            warnings.append(
                f"kimi plugin {plugin_id} skills path has no skills (no SKILL.md): {base}"
            )
            continue
        skill_dirs.extend(children)
    return skill_dirs


def _skill_children(base: Path) -> list[Path]:
    """技能父目录下含 SKILL.md 的直接子目录（排序保证确定性）。"""
    try:
        entries = sorted(base.iterdir())
    except OSError:
        return []
    return [item for item in entries if item.is_dir() and (item / "SKILL.md").is_file()]


def _make_plugin_accept(plugin_id: str) -> Callable[[SkillCandidate], SkillEntry | None]:
    """插件技能的收录判定：type 过滤 + name / description 必填 + id 带前缀。"""

    def accept(candidate: SkillCandidate) -> SkillEntry | None:
        if not _type_allowed(candidate.frontmatter):
            return None
        name = candidate.frontmatter.get("name", "").strip()
        description = normalize_text(candidate.frontmatter.get("description", ""))
        if not name or not description:
            return None  # 插件内只认目录形态，name / description 必填
        qualified = f"{plugin_id}:{name}"
        return SkillEntry(id=qualified, name=qualified, description=description)

    return accept
