"""prompt 文本的技能分词翻译层（设计方案 v2《输入框行内技能标签》§4.4）。

musical 输入框允许在消息的任意分词位置使用 `/技能名`，文本原样经 podium
存储与下发（队列、事件、数据库里都是原文）。baton 在调用 agent 前，对
首个 text 块内**所有**命中技能清单的 `/分词` 做翻译，与前端渲染面对齐
（所见即所得）：

    1. 成员校验：对照该 provider 的真实技能清单。清单来自 metadata 的
       磁盘扫描通道（channel 名以 "-fs" 结尾，zcode / kimi 是几次目录
       读取的成本）；仅当块内出现形如 `/名字` 的分词时才执行一次，
       采集失败视为不命中，不中断 turn。
    2. 按 provider 翻译：zcode 的会话内技能语法是 `$` 前缀（上游事实，
       见 metadata/zcode_fs.py 模块头），`/name` 改写为 `$name`，逐个
       改写；其余 provider 暂无确认的等价语法，原样透传，映射表留待
       按 provider 扩充。

分词定义：以空白分隔的连续字符。整词精确命中清单才翻译——`/etc/hosts`
这类不命中透传，`/name,`（紧邻标点）同样整词不命中透传，与前端行内
渲染的判定完全一致。翻译只影响发给 agent 的调用内容，不回写事件与
存储（时间线 user_input 始终显示用户原文）。
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable

from baton.catalog import ProviderEntry, StartupCheckError
from baton.metadata.collector import MetadataCollectError, build_metadata_collectors

_LOGGER = logging.getLogger("baton.skill_token")

# 分词 = 以空白分隔的连续字符；技能分词形如 `/名字`（对单个分词整词匹配）
_SKILL_TOKEN_PATTERN = re.compile(r"^/(\S+)$")
# 切分文本为「分词 + 空白」序列，保留空白以便逐段还原
_TOKEN_SPLIT = re.compile(r"(\s+)")


async def translate_prompt_blocks(
    entry: ProviderEntry,
    provider_name: str,
    workdir: str,
    blocks: list[dict],
    *,
    name_resolver: Callable[[ProviderEntry, str], Awaitable[set[str]]] | None = None,
) -> list[dict]:
    """按 provider 落实 prompt 首个 text 块内所有 `/技能名` 分词。

    返回新的块列表（不改传入对象）；无候选分词 / 无翻译目标 / 校验后
    集合为空 / 采集失败四种情况一律原样返回。name_resolver 供测试注入
    技能清单来源，缺省用磁盘扫描通道采集。
    """
    rewrite = TRANSLATIONS.get(provider_name)
    if rewrite is None:
        # 该 provider 尚无确认的会话内技能语法：透传（不采清单，省一次扫描）
        return blocks
    text = _first_text(blocks)
    if text is None or not has_skill_shaped_token(text):
        return blocks
    resolver = name_resolver if name_resolver is not None else _collect_fs_skill_names
    try:
        names = await resolver(entry, workdir)
    except Exception:  # 采集层自身已收窄，此处是最后防线：失败按不命中透传
        _LOGGER.warning(
            "the skill list collection failed; treating it as no match and passing blocks through",
            exc_info=True,
        )
        return blocks
    if not names:
        return blocks
    return _rewrite_first_text_block(blocks, lambda part: rewrite(part, names))


def has_skill_shaped_token(text: str) -> bool:
    """判断文本里是否存在形如 `/名字` 的分词（决定是否值得采集清单）。"""
    return any(
        _SKILL_TOKEN_PATTERN.match(token) is not None
        for token in _TOKEN_SPLIT.split(text)
        if not token.isspace()
    )


def translate_text_tokens(text: str, names: set[str], prefix: str) -> str:
    """把文本中所有命中清单的 `/名字` 分词改写为 prefix 形态，其余字符不动。"""
    rewritten: list[str] = []
    for part in _TOKEN_SPLIT.split(text):
        match = None if part.isspace() else _SKILL_TOKEN_PATTERN.match(part)
        rewritten.append(prefix + match.group(1) if match and match.group(1) in names else part)
    return "".join(rewritten)


def _first_text(blocks: list[dict]) -> str | None:
    """取首个 text 块的文本；没有 text 块时返回 None。"""
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            return str(block.get("text", ""))
    return None


def _rewrite_first_text_block(blocks: list[dict], rewrite: Callable[[str], str]) -> list[dict]:
    """对首个 text 块应用改写，返回新列表；其余块原对象原样保留。"""
    rewritten: list[dict] = []
    done = False
    for block in blocks:
        if not done and isinstance(block, dict) and block.get("type") == "text":
            block = {**block, "text": rewrite(str(block.get("text", "")))}
            done = True
        rewritten.append(block)
    return rewritten


async def _collect_fs_skill_names(entry: ProviderEntry, cwd: str) -> set[str]:
    """磁盘扫描通道（channel 名以 "-fs" 结尾）采集技能名并集；失败降级为空集。

    只构建并调用 "-fs" 通道（zcode-fs / kimi-fs，纯磁盘读取）；主通道
    （acp / zcode-rpc）与 opencode-server 通道要 spawn 进程 / 临时服务，
    不在本层成本范围内。构建与采集两处失败都按不命中处理。
    """
    try:
        collectors = build_metadata_collectors(entry)
    except StartupCheckError:
        return set()
    names: set[str] = set()
    for collector in collectors:
        if not collector.channel.endswith("-fs"):
            continue
        try:
            result = await collector.collect(cwd)
        except (MetadataCollectError, OSError) as exc:
            _LOGGER.warning(
                "the skill scan channel %s failed; skipping it: %s", collector.channel, exc
            )
            continue
        names.update(skill.name for skill in result.skills)
    return names


def _rewrite_zcode(text: str, names: set[str]) -> str:
    """zcode 翻译：所有命中的 `/name` → `$name`（其余文本不动）。"""
    return translate_text_tokens(text, names, prefix="$")


# provider 名 → 翻译函数（入参：块文本 + 命中清单）。zcode 的 `$` 前缀是
# 上游既有语法（metadata/zcode_fs.py 模块头）；新 provider 确认语法后在此
# 登记，podium 与前端无需再动。
TRANSLATIONS: dict[str, Callable[[str, set[str]], str]] = {
    "zcode": _rewrite_zcode,
}
