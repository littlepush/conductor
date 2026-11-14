"""SKILL.md frontmatter 解析与技能目录扫描的公共实现（kimi-fs 与 zcode-fs 共用）。

两件职责收进一份代码，避免两个通道各写一套后行为漂移——同一份 SKILL.md 在
两个通道解析结果不一致本身就是缺陷（pen-design 实证：块标量 description 在
zcode 通道输出为 ">"，在正确解析下是完整文本）。

frontmatter 解析（parse_frontmatter）：
    逐行「键: 值」的简易解析（单行值、引号剥离），外加 YAML 块标量支持。
    块标量只做「认出标记、收对行、去掉标记」，不实现精确的 YAML 折叠语义
    （`>` 折行 / `|` 保行的差别）：展示文本在采集层统一过 normalize_text
    （换行与连续空白折叠为单个空格），两种块标量归一后结果相同，精确折叠
    对输出零增益，手写收行即可，不引入 PyYAML。

    块标量的认定是**整值匹配**：值去除首尾空白后仅由 `|` 或 `>` 开头、后至
    多跟一个 `-` 或 `+`（即匹配 `^[|>][+-]?$`）才认定为块标量。以 `>` 等
    字符开头的普通单行值（如 `description: >参见正文`）不会误判吞行。

技能目录扫描（scan_skill_dir）：
    目录形态（<目录>/<技能名>/SKILL.md）是两个通道都认的形态；扁平形态
    （目录下直接放的单个 .md 文件，仅顶层）按 include_flat 参数开启——
    kimi-fs 传 True，zcode-fs 传 False（zcode 是否有扁平形态未经实测，
    不擅自扩大 zcode 的扫描范围）。

    同一目录内**两遍扫描、顺序固定**：第一遍只处理目录形态，第二遍才处理
    扁平 .md 文件，且以「同名目录形态已收录则跳过扁平文件」为显式判定。
    官方规则「同名时目录形态优先」必须由扫描顺序保证，不依赖文件名字典序：
    若单遍按 sorted(iterdir()) 逐条处理，扁平文件 a.md 可能先于「frontmatter
    name 为 a 的目录」被处理而抢占去重集合，目录形态反被跳过。

收录判定交给调用方的 accept 回调（返回 SkillEntry 收录、返回 None 跳过）：
disabled 剔除、user-invocable=false 跳过是 zcode 专属规则，type 过滤、
必填校验是 kimi 规则，公共模块不掺和。去重集合 seen 由调用方注入并持有，
跨目录的「同名先到者优先」由此保证。

敏感红线：SKILL.md 正文（frontmatter 之外的内容）不进输出；扁平形态的
正文首行只作 description 回退素材，是否使用由调用方决定。
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from baton.metadata.model import SkillEntry

# 扁平形态 description 回退的截断上限（240 字符）。这是 kimi 官方对扁平形态
# description 字段的数据规则上限，与渲染层 DISPLAY_MAX_CHARS 的显示截断是
# 两回事：先过 normalize_text 归一、再截断（仓库既有分层顺序：截断在归一之后）。
FLAT_DESCRIPTION_MAX_CHARS = 240

# 块标量标记的整值匹配：仅 | 或 > 开头、后至多跟一个 - 或 +。
_BLOCK_MARKER = re.compile(r"[|>][+-]?")


def read_skill_text(path: Path) -> str | None:
    """读一个 SKILL.md / 扁平 .md 文件全文；读不了或解码失败返回 None（尽力而为）。

    ValueError 覆盖非 UTF-8 编码的解码失败（UnicodeDecodeError 是它的子类），
    坏编码文件不让异常穿透解析与扫描，只按「读不了」处理。
    """
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None


def parse_frontmatter_text(content: str) -> dict[str, str] | None:
    """解析 SKILL.md 文本头部 frontmatter 的键值对；无 frontmatter 返回 None。

    支持单行值（引号剥离）与块标量（| / > 及其 -、+ 变体）：块标量的值为
    后续所有缩进更深的行拼接的多行文本，缩进回落（顶格的下一个键）即块结束，
    块内文本行绝不再当独立键值对解析（修复块内「词: 词」行被误析的问题）。
    """
    if not content.startswith("---"):
        return None
    end = content.find("\n---", 3)
    if end < 0:
        return None
    block = content[3:end]
    fields: dict[str, str] = {}
    lines = block.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        colon = line.find(":")
        if colon <= 0:
            continue
        key = line[:colon].strip()
        if not key:
            continue
        raw_value = line[colon + 1 :].strip()
        if _BLOCK_MARKER.fullmatch(raw_value):
            block_lines = _collect_block_lines(lines, index)
            fields[key] = "\n".join(block_lines)
            # 快进到块结束：空行与缩进行都归了该键，外层循环从缩进回落的行继续
            index += len(block_lines)
        else:
            fields[key] = raw_value.strip('"').strip("'")
    return fields


def _collect_block_lines(lines: list[str], start: int) -> list[str]:
    """从 start 行起收集块标量的内容行：有前导空白的行与空行都算块内容。

    空行不终止收集（YAML 块内允许空行；终止与否看其后第一个非空行的缩进）。
    首个顶格（缩进回落）的非空行结束收集。收集的行去除首尾空白即可：
    归一层 normalize_text 会把换行与连续空白折叠为单个空格。
    """
    collected: list[str] = []
    for line in lines[start:]:
        if not line.strip():
            collected.append("")
            continue
        if not line[:1].isspace():
            break
        collected.append(line.strip())
    return collected


def parse_frontmatter(path: Path) -> dict[str, str] | None:
    """解析一个 SKILL.md 文件的 frontmatter；文件读不了或无 frontmatter 返回 None。"""
    content = read_skill_text(path)
    if content is None:
        return None
    return parse_frontmatter_text(content)


def body_first_line(content: str) -> str:
    """正文（frontmatter 之外的内容）的首个非空行，原始文本未归一。

    扁平形态的 description 回退素材：调用方取用前需自行过 normalize_text
    归一并截 FLAT_DESCRIPTION_MAX_CHARS。
    """
    lines: list[str]
    if content.startswith("---"):
        end = content.find("\n---", 3)
        if end < 0:
            return ""
        lines = content[end:].splitlines()
        # 跳过 frontmatter 结束标记行（end 指向其前的换行，切出来首行是 --- 行）
        for position, line in enumerate(lines):
            if line.startswith("---"):
                lines = lines[position + 1 :]
                break
        else:
            return ""
    else:
        lines = content.splitlines()
    for line in lines:
        if line.strip():
            return line
    return ""


@dataclass
class SkillCandidate:
    """扫描中发现的一个候选技能（目录形态或扁平形态）。

    name 是收录名：frontmatter 的 name 优先，缺失时回退（目录形态回退目录名，
    扁平形态回退文件名去 .md）。去重集合按它判定。
    """

    path: Path
    """Path of the SKILL.md (directory form) or flat .md file, for path rules in the caller."""

    frontmatter: dict[str, str]
    """Parsed key-value pairs (single-line values and block scalar text); an empty dict when the flat form has no frontmatter."""

    fallback_name: str
    """Fallback for name: the directory name in directory form, the file name without .md in flat form."""

    flat: bool = False
    """Whether this is the flat form (a single .md file placed directly in the directory)."""

    body_first_line: str = ""
    """First non-empty body line (flat form only, raw text; used as description fallback material)."""

    @property
    def name(self) -> str:
        """收录名：frontmatter name 优先，缺失回退（目录名 / 文件名去 .md）。"""
        name = self.frontmatter.get("name", "").strip()
        return name or self.fallback_name


def scan_skill_dir(
    directory: Path,
    *,
    include_flat: bool,
    seen: set[str],
    results: list[SkillEntry],
    accept: Callable[[SkillCandidate], SkillEntry | None],
) -> None:
    """扫一个技能目录：第一遍目录形态、第二遍（可选）扁平形态，同名先到者优先。

    directory 不存在或读不了时安静返回（磁盘尽力而为发现）。收录与否由
    accept 回调决定（返回 SkillEntry 收录、返回 None 跳过）；收录的名字进
    seen（跨目录同名先到者优先由调用方共用同一个 seen 保证）。扁平文件在
    同名目录形态已收录时跳过（官方规则「同名时目录形态优先」由两遍扫描
    顺序保证，不依赖文件名字典序）。
    """
    if not directory.is_dir():
        return
    try:
        entries = sorted(directory.iterdir())
    except OSError:
        return

    # 第一遍：目录形态（<目录>/<技能名>/SKILL.md）
    for skill_dir in entries:
        if not skill_dir.is_dir():
            continue
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.is_file():
            continue
        frontmatter = parse_frontmatter(skill_md)
        if frontmatter is None:
            continue  # 文件读不了或无 frontmatter 的目录形态不收录
        candidate = SkillCandidate(
            path=skill_md, frontmatter=frontmatter, fallback_name=skill_dir.name
        )
        if candidate.name in seen:
            continue
        entry = accept(candidate)
        if entry is None:
            continue
        seen.add(candidate.name)
        results.append(entry)

    # 第二遍：扁平形态（目录下直接放的单个 .md 文件，仅顶层）。
    # frontmatter 对扁平形态可选：解析不出时按空表继续，字段全走回退。
    if not include_flat:
        return
    for md_file in entries:
        if not md_file.is_file() or md_file.suffix != ".md":
            continue
        if md_file.name == "SKILL.md":
            continue  # SKILL.md 是目录形态的标记文件，顶层散置时不当扁平候选
        content = read_skill_text(md_file)
        if content is None:
            continue
        frontmatter = parse_frontmatter_text(content) or {}
        candidate = SkillCandidate(
            path=md_file,
            frontmatter=frontmatter,
            fallback_name=md_file.stem,
            flat=True,
            body_first_line=body_first_line(content),
        )
        if candidate.name in seen:
            continue
        entry = accept(candidate)
        if entry is None:
            continue
        seen.add(candidate.name)
        results.append(entry)
